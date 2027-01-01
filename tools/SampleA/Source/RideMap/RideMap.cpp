#include "CoreMinimal.h"
#include "Misc/FileHelper.h"
#include "TextureResource.h"
#include "Modules/ModuleManager.h"
#include "Editor.h"
#include "Landscape.h"
#include "LandscapeInfo.h"
#include "LandscapeEdit.h"
#include "LandscapeComponent.h"
#include "ProceduralMeshComponent.h"
#include "MaterialEditingLibrary.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpressionWorldPosition.h"
#include "Materials/MaterialExpressionVertexColor.h"
#include "Materials/MaterialExpressionCustom.h"
#include "Materials/MaterialExpressionConstant3Vector.h"
#include "Engine/SceneCapture2D.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Engine/TextureRenderTarget2D.h"
#include "ImageUtils.h"
#include "ShaderCompiler.h"
#include "AssetCompilingManager.h"
#include "Containers/Ticker.h"
#include "Engine/StaticMeshActor.h"
#include "Components/StaticMeshComponent.h"
#include "RenderTimer.h"
#include "RHI.h"

namespace Ride {
constexpr int N=1009;
void Require(bool ok, const TCHAR* reason) {
    if(!ok) UE_LOG(LogTemp,Fatal,TEXT("Sample A: %s"), reason);
}
template<typename T> TArray<T> Read(const FString& file, int count) {
    TArray<uint8> bytes;
    Require(FFileHelper::LoadFileToArray(bytes,*file) && bytes.Num()==count*sizeof(T),*file);
    TArray<T> data;
    data.SetNumUninitialized(count);
    FMemory::Memcpy(data.GetData(),bytes.GetData(),bytes.Num());
    return data;
}

// 測試用分層設色與等高線，完全由 Landscape 的實際世界座標著色。
UMaterial* MakeMaterial(bool terrain) {
    FString name=terrain ? TEXT("Relief") : TEXT("Lines");
    UMaterial* mat=NewObject<UMaterial>(CreatePackage(*(TEXT("/Game/TIR_")+name)),FName(*name),RF_Public|RF_Standalone);
    mat->SetShadingModel(MSM_Unlit);
    mat->TwoSided=true;
    UMaterialExpression* color;
    if(terrain) {
        auto pos=UMaterialEditingLibrary::CreateMaterialExpression(mat,UMaterialExpressionWorldPosition::StaticClass());
        auto shader=CastChecked<UMaterialExpressionCustom>(UMaterialEditingLibrary::CreateMaterialExpression(mat,UMaterialExpressionCustom::StaticClass()));
        shader->Inputs.SetNum(1);
        shader->Inputs[0].InputName=TEXT("WorldCm");
        shader->Inputs[0].Input.Connect(0,pos);
        shader->OutputType=CMOT_Float3;
        shader->Code=TEXT(R"(
float3 p=WorldCm*0.01;
float3 n=normalize(cross(ddx(p),ddy(p)));
n*=sign(n.z);
float h=saturate((p.z-124)/51);
float3 c=lerp(float3(.022,.14,.16),float3(.18,.41,.25),smoothstep(.0,.52,h));
c=lerp(c,float3(.83,.73,.37),smoothstep(.43,.95,h));
float light=saturate(dot(normalize(float3(n.xy*4,n.z)),normalize(float3(.6,-.7,.6))));
float contour=abs(frac((p.z+2.5)/5)-.5)*5;
float w=max(fwidth(p.z),.007);
c*=.54+light*.94;
c*=lerp(.55,1,smoothstep(w*.25,w*1.2,contour));
return c;
)");
        color=shader;
    } else {
        color=UMaterialEditingLibrary::CreateMaterialExpression(mat,UMaterialExpressionVertexColor::StaticClass());
    }
    Require(UMaterialEditingLibrary::ConnectMaterialProperty(color,TEXT(""),MP_EmissiveColor),TEXT("material"));
    mat->PostEditChange();
    return mat;
}

UMaterial* MakeBall(){
    auto mat=NewObject<UMaterial>(CreatePackage(TEXT("/Game/TIR_Probe")),TEXT("Probe"),RF_Public|RF_Standalone);
    mat->SetShadingModel(MSM_Unlit);
    auto c=CastChecked<UMaterialExpressionConstant3Vector>(UMaterialEditingLibrary::CreateMaterialExpression(mat,UMaterialExpressionConstant3Vector::StaticClass()));
    c->Constant=FLinearColor(1.f,.05f,.005f);
    UMaterialEditingLibrary::ConnectMaterialProperty(c,TEXT(""),MP_EmissiveColor);
    mat->PostEditChange();
    return mat;
}
struct FPreview {
    FString Dir;
    ALandscape* Tiles[2]={};
    TArray<uint16> Expected[2];
    int Frame=0;
    TArray<FVector> road;
    UProceduralMeshComponent* Deck[2]={};
    AStaticMeshActor* Ball=nullptr;
    ASceneCapture2D* Follow=nullptr;
    int Pass=0,Step=0,Switches=0,LastDeck=-1,Miss=0,Blocked=0;
    double MaxProfile=0,MaxJump=0,LastResidual=0,Endpoint=0,Turn=0,MaxGround=0;
    double LastTime=0;
    FVector PrevCenter,SeamCenter;
    int Obstructions=0;
    void TerrainLOD(int lod,bool protect){
        int fine=0;
        for(auto l:Tiles) for(auto comp:l->LandscapeComponents){
            const auto base=comp->GetSectionBase();
            const auto tr=l->GetActorTransform();
            FBox2D area(FVector2D(tr.TransformPosition(FVector(base.X,base.Y,0))),
                        FVector2D(tr.TransformPosition(FVector(base.X+126,base.Y+126,0))));
            // 保留與路徑相交的元件，外加 20 m 緩衝，兩格共同邊使用相同細節。
            const auto pad=area.ExpandBy(2000.);
            const bool keep=protect && (((Wuhe?area.Min.X:area.Min.Y)<=100000.1 && (Wuhe?area.Max.X:area.Max.Y)>=99999.9) ||
                road.ContainsByPredicate([&](const FVector& p){return pad.IsInside(FVector2D(p));}));
            comp->SetForcedLOD(keep?0:lod);
            comp->MarkRenderStateDirty();
            if(keep) fine++;
        }
        UE_LOG(LogTemp,Display,TEXT("TIR forced_lod=%d protected=%d"),lod,fine);
    }
    FString Stats=TEXT("pass,step,frame_ms,query_batch_ms,gpu_frame_ms,process_ram_mib\n");
    FString Results;
    bool Wuhe=false;
    int Sub=8,End=8056,Border=4024;
    double ImportStart=0;
    AActor* Scenery=nullptr;
    void LoadScene(UWorld* world, UMaterial* material){
        TUniquePtr<FArchive> file(IFileManager::Get().CreateFileReader(*(Dir/TEXT("scene.bin"))));
        Require(file.IsValid(),TEXT("scene data"));
        int32 cells=0, objects=0;
        *file << cells << objects;
        Require(cells==79 && objects==19126,TEXT("scene version"));
        Scenery=world->SpawnActor<AActor>();
        Scenery->SetActorLabel(TEXT("Wuhe 2023 | 0.2.0"));
        int64 triangles=0;
        for(int32 i=0;i<cells;++i){
            int32 count=0, indexCount=0, collision=0;
            *file << count << indexCount << collision;
            Require(count>0 && count<5000000 && indexCount>0 && indexCount<15000000
                && indexCount%3==0,TEXT("scene counts"));
            TArray<float> values;
            values.SetNumUninitialized(count*6);
            file->Serialize(values.GetData(),values.Num()*sizeof(float));
            TArray<int32> indices;
            indices.SetNumUninitialized(indexCount);
            file->Serialize(indices.GetData(),indexCount*sizeof(int32));
            Require(!file->IsError(),TEXT("scene read"));
            TArray<FVector> positions;
            TArray<FLinearColor> colors;
            positions.Reserve(count);
            colors.Reserve(count);
            for(int32 j=0;j<count;++j){
                const float* v=values.GetData()+j*6;
                positions.Emplace(v[0],v[1],v[2]);
                colors.Emplace(v[3],v[4],v[5],1.f);
            }
            for(int32 index:indices) Require(positions.IsValidIndex(index),TEXT("scene index"));
            auto part=NewObject<UProceduralMeshComponent>(Scenery);
            if(i==0) Scenery->SetRootComponent(part);
            else part->SetupAttachment(Scenery->GetRootComponent());
            Scenery->AddInstanceComponent(part);
            part->SetCollisionProfileName(TEXT("BlockAll"));
            part->SetCollisionEnabled(collision?ECollisionEnabled::QueryOnly:ECollisionEnabled::NoCollision);
            part->bUseComplexAsSimpleCollision=true;
            part->RegisterComponent();
            part->CreateMeshSection_LinearColor(0,positions,indices,{},{},colors,{},collision!=0);
            part->SetMaterial(0,material);
            triangles+=indexCount/3;
        }
        Require(file->Tell()==file->TotalSize(),TEXT("scene length"));
        UE_LOG(LogTemp,Display,TEXT("TIR scene objects=%d cells=%d triangles=%lld"),objects,cells,triangles);
    }
    void Create(UWorld* world) {
        ImportStart=FPlatformTime::Seconds();
        Wuhe=FParse::Param(FCommandLine::Get(),TEXT("Wuhe"));
        if(Wuhe){ Sub=4; End=2145*Sub; Border=1027*Sub; }
        auto data=Read<double>(Dir/TEXT("probes.bin"),12*7);
        double error=0;
        for(int i=0;i<12;i++){
            auto a=data.GetData()+7*i;
            FVector origin=Wuhe?FVector(286000,2594000+1000*a[6],0):FVector(250000+1000*a[6],2650000,0);
            FVector enu=FVector(a[0],a[1],a[2])-origin;
            FVector local(enu.Y*100,enu.X*100,enu.Z*100);
            FVector back=origin+FVector(local.Y,local.X,local.Z)/100;
            error=FMath::Max(error,FVector::Distance(back,FVector(a[0],a[1],a[2]))*1000);
            error=FMath::Max(error,FVector::Distance(local,FVector(a[3],a[4],a[5]))*10);
        }
        Require(error<=1,TEXT("coordinate roundtrip"));
        UE_LOG(LogTemp,Display,TEXT("TIR probes=12 max_mm=%.9f"),error);
        auto relief=MakeMaterial(true);
        for(int t=0;t<2;t++) {
            Expected[t]=Read<uint16>(Dir/FString::Printf(TEXT("tile%d.r16"),t),N*N);
            auto l=world->SpawnActor<ALandscape>();
            Tiles[t]=l;
            l->SetActorLabel(t?TEXT("tw121_251_2650"):TEXT("tw121_250_2650"));
            l->SetActorLocation(Wuhe?FVector(t*100000,0,15000):FVector(0,t*100000,15000));
            l->SetActorScale3D(FVector(100000./1008,100000./1008,100));
            l->LandscapeMaterial=relief;
            TMap<FGuid,TArray<uint16>> h;
            h.Add(FGuid(),Expected[t]);
            TMap<FGuid,TArray<FLandscapeImportLayerInfo>> layers;
            layers.Add(FGuid());
            l->Import(FGuid::NewGuid(),0,0,1008,1008,2,63,h,nullptr,layers,ELandscapeImportAlphamapType::Additive,{});
            l->RegisterAllComponents();
            l->PostEditChange();
        }
        AActor* actor=world->SpawnActor<AActor>();
        actor->SetActorLabel(TEXT("Sample A | Road and GLB axes"));
        auto mesh=NewObject<UProceduralMeshComponent>(actor);
        actor->SetRootComponent(mesh);
        actor->AddInstanceComponent(mesh);
        mesh->RegisterComponent();
        TArray<FVector> verts;
        TArray<int32> tris;
        TArray<FLinearColor> colors;
        road=Read<FVector>(Dir/TEXT("road.bin"),End/Sub+1);
        Require(FMath::Abs(road[Border/Sub][Wuhe?0:1]-100000)<0.001,TEXT("boundary index"));
        for(int i=1;i<road.Num()-1;i++){
            auto a=(road[i]-road[i-1]).GetSafeNormal();
            auto b=(road[i+1]-road[i]).GetSafeNormal();
            Turn=FMath::Max(Turn,FMath::RadiansToDegrees(FMath::Acos(a|b)));
        }
        TArray<FVector> sides;
        for(int i=0;i<road.Num();i++)
            sides.Add(FVector::CrossProduct(FVector::UpVector,road[FMath::Min(i+1,road.Num()-1)]-road[FMath::Max(i-1,0)]).GetSafeNormal());
        auto strip=[&](double lo,double hi,double dz,FLinearColor c,bool dashed=false,int first=0,int until=-1) {
            if(until<0) until=End/Sub;
            for(int i=first;i<until;i++){
                if(dashed && i%5>=2) continue;
                int k=verts.Num();
                for(int j : {i,i+1}) for(double off : {lo,hi}) {
                    verts.Add(road[j]+sides[j]*off+FVector(0,0,dz));
                    colors.Add(c);
                }
                tris.Append({k,k+1,k+2,k+1,k+3,k+2});
            }
        };
        // 分離兩格的實體路面，路面比中心線高 1 cm，標線不參與碰撞。
        auto paint=MakeMaterial(false);
        if(FParse::Param(FCommandLine::Get(),TEXT("WuheScene"))) LoadScene(world,paint);
        for(int k=0;k<2;k++){
            strip(-350,350,1,FLinearColor(.024f,.032f,.045f),false,k?Border/Sub:0,k?End/Sub:Border/Sub);
            auto d=NewObject<UProceduralMeshComponent>(actor);
            Deck[k]=d;
            actor->AddInstanceComponent(d);
            d->SetCollisionProfileName(TEXT("BlockAll"));
            d->bUseComplexAsSimpleCollision=true;
            d->bUseAsyncCooking=false;
            d->RegisterComponent();
            d->CreateMeshSection_LinearColor(0,verts,tris,{},{},colors,{},true);
            d->SetMaterial(0,paint);
            verts.Reset(); tris.Reset(); colors.Reset();
        }
        mesh->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        for(double x : {-319.,319.}) strip(x-10,x+10,1.8,FLinearColor(.95f,.92f,.8f));
        strip(-11,11,1.8,FLinearColor(1,.54f,.01f),true);
        if(!Wuhe){
        auto axes=Read<double>(Dir/TEXT("axes.bin"),4*3*36*4);
        // 第一件無旋轉，量測實際解碼的 GLB 軸棒。
        for(int axis=0;axis<3;axis++){
            FBox box(ForceInit);
            for(int j=0;j<36;j++){
                const double* v=axes.GetData()+(axis*36+j)*4;
                box+=FVector(v[0],v[1],v[2]);
            }
            const FVector size=box.GetSize();
            const FVector want[]={FVector(20,300,20),FVector(20,20,200),FVector(500,20,20)};
            Require(size.Equals(want[axis],.1),TEXT("marker dimensions"));
            UE_LOG(LogTemp,Display,TEXT("TIR axis=%d size_cm=%s"),axis,*size.ToString());
        }
        const FLinearColor rgb[]={FLinearColor::Red,FLinearColor::Green,FLinearColor::Blue};
        for(int i=0;i<axes.Num();i+=4) {
            Require(axes[i+3]==0 || axes[i+3]==1 || axes[i+3]==2,TEXT("axis index"));
            tris.Add(verts.Add(FVector(axes[i],axes[i+1],axes[i+2])));
            colors.Add(rgb[int(axes[i+3])]);
        }
        }
        mesh->CreateMeshSection_LinearColor(0,verts,tris,{},{},colors,{},false);
        mesh->SetMaterial(0,paint);
        UE_LOG(LogTemp,Display,TEXT("TIR created road=%d markers=%d"),road.Num(),Wuhe?0:4);
    }

    void Verify() {
        TArray<uint16> previous;
        for(int t=0;t<2;t++){
            auto l=Tiles[t];
            auto tr=l->GetActorTransform();
            Require(tr.TransformPosition(FVector(1008,1008,0)).Equals(Wuhe?FVector((t+1)*100000,100000,15000):FVector(100000,(t+1)*100000,15000),.1),TEXT("corner"));
            TArray<uint16> raw;
            raw.SetNumZeroed(N*N);
            FLandscapeEditDataInterface edit(l->GetLandscapeInfo(),false);
            edit.GetHeightDataFast(0,0,N-1,N-1,raw.GetData(),N);
            int mismatch=0;
            for(int i=0;i<N*N;i++) if(raw[i]!=Expected[t][i]) mismatch++;
            UE_LOG(LogTemp,Display,TEXT("TIR tile=%d components=%d mismatch=%d start=%d expected=%d"),t,l->LandscapeComponents.Num(),mismatch,raw[0],Expected[t][0]);
            Require(mismatch==0 && l->LandscapeComponents.Num()==64,TEXT("readback"));
            if(t) for(int i=0;i<N;i++) Require(previous[Wuhe?i*N+N-1:(N-1)*N+i]==raw[Wuhe?i*N:i],TEXT("seam"));
            previous=MoveTemp(raw);
        }
        UE_LOG(LogTemp,Display,TEXT("TIR seam=1009 equal import_s=%.4f"),FPlatformTime::Seconds()-ImportStart);
    }

    void Shot(UWorld* world,const TCHAR* name,FVector from,FVector target,float fov) {
        auto camera=world->SpawnActor<ASceneCapture2D>();
        camera->SetActorLocationAndRotation(from,(target-from).Rotation());
        auto c=camera->GetCaptureComponent2D();
        c->bCaptureEveryFrame=false;
        c->bCaptureOnMovement=false;
        c->CaptureSource=ESceneCaptureSource::SCS_FinalColorLDR;
        // 俯視路面檢測排除遮擋，騎乘保留場景。
        if(Scenery) c->HiddenActors.Add(Scenery);
        c->FOVAngle=fov;
        c->PostProcessSettings.bOverride_AutoExposureMethod=true;
        c->PostProcessSettings.AutoExposureMethod=AEM_Manual;
        c->PostProcessSettings.bOverride_AutoExposureApplyPhysicalCameraExposure=true;
        c->PostProcessSettings.AutoExposureApplyPhysicalCameraExposure=false;
        c->PostProcessSettings.bOverride_AutoExposureBias=true;
        c->PostProcessSettings.AutoExposureBias=0;
        auto rt=NewObject<UTextureRenderTarget2D>(camera);
        rt->ClearColor=FLinearColor(.012f,.024f,.042f);
        rt->InitCustomFormat(2560,1440,PF_B8G8R8A8,false);
        rt->UpdateResourceImmediate(true);
        c->TextureTarget=rt;
        c->CaptureScene();
        FlushRenderingCommands();
        TArray<FColor> pixels;
        Require(rt->GameThread_GetRenderTargetResource()->ReadPixels(pixels),TEXT("capture"));
        for(auto& p:pixels) p.A=255;
        TArray64<uint8> png;
        FImageUtils::PNGCompressImageArray(2560,1440,pixels,png);
        Require(FFileHelper::SaveArrayToFile(png,*(Dir/name)),TEXT("write"));
        camera->Destroy();
    }
    void Start(UWorld* w){
        Ball=w->SpawnActor<AStaticMeshActor>();
        auto b=Ball->GetStaticMeshComponent();
        b->SetMobility(EComponentMobility::Movable);
        b->SetStaticMesh(LoadObject<UStaticMesh>(nullptr,TEXT("/Engine/BasicShapes/Sphere.Sphere")));
        b->SetMaterial(0,MakeBall());
        b->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Ball->SetActorScale3D(FVector(.6));
        Follow=w->SpawnActor<ASceneCapture2D>();
        auto c=Follow->GetCaptureComponent2D();
        c->CaptureSource=ESceneCaptureSource::SCS_FinalColorLDR;
        c->bCaptureEveryFrame=false;
        c->bCaptureOnMovement=false;
        c->TextureTarget=NewObject<UTextureRenderTarget2D>(Follow);
        c->TextureTarget->InitCustomFormat(1280,720,PF_B8G8R8A8,false);
        c->TextureTarget->UpdateResourceImmediate(true);
        // 另查原地形，避免道路遮住地形缺口。
        FCollisionQueryParams params(SCENE_QUERY_STAT(TIRGround),true);
        params.AddIgnoredActor(Deck[0]->GetOwner());
        for(int i=0;i<=End;i++){
            FVector q=Point(i),up(0,0,200);
            FHitResult h;
            if(!w->LineTraceSingleByChannel(h,q+up,q-up,ECC_Visibility,params)){
                Blocked++;
                continue;
            }
            MaxGround=FMath::Max(MaxGround,FMath::Abs(h.ImpactPoint.Z-q.Z));
        }
        UE_LOG(LogTemp,Display,TEXT("TIR ground_miss=%d max_ground_cm=%.5f turn_deg=%.6f"),Blocked,MaxGround,Turn);
    }
    FVector Point(int i) const {
        if(i==End) return road.Last();
        return FMath::Lerp(road[i/Sub],road[i/Sub+1],double(i%Sub)/Sub);
    }
    void Drive(UWorld* w){
        const bool reverse=Pass%2!=0;
        const double t=FPlatformTime::Seconds();
        const int batch=FMath::Min(End,Step+63);
        FVector q,forward;
        for(;Step<=batch;Step++){
            int i=reverse?End-Step:Step;
            q=Point(i);
            forward=(Point(FMath::Min(i+1,End))-Point(FMath::Max(i-1,0))).GetSafeNormal()*(reverse?-1.:1.);
            FHitResult h;
            FVector up(0,0,160);
            FCollisionQueryParams params(SCENE_QUERY_STAT(TIRBall),true);
            if(!w->SweepSingleByChannel(h,q+up,q-up,FQuat::Identity,ECC_Visibility,FCollisionShape::MakeSphere(30),params)
               || h.bStartPenetrating || (h.GetComponent()!=Deck[0] && h.GetComponent()!=Deck[1])){
                if(Miss<4) UE_LOG(LogTemp,Warning,TEXT("TIR missing i=%d hit=%s"),i,*GetNameSafe(h.GetComponent()));
                Miss++;
                continue;
            }
            const int side=h.GetComponent()==Deck[1];
            if(FMath::Abs(i-Border)>1 && side!=int(i>Border)) Miss++;
            if(LastDeck>=0 && side!=LastDeck) Switches++;
            LastDeck=side;
            // 相鄰接地點間額外做連續水平球掃掠，留 5 mm 數值間隙。
            const FVector gap(0,0,.5);
            if(Step && !Miss && w->SweepTestByChannel(PrevCenter+gap,h.Location+gap,FQuat::Identity,
                ECC_Visibility,FCollisionShape::MakeSphere(30),params)) Obstructions++;
            PrevCenter=h.Location;
            Ball->SetActorLocation(h.Location);
            if(i==Border) SeamCenter=h.Location;
            const double residual=h.Location.Z-30-q.Z;
            if(Step) MaxJump=FMath::Max(MaxJump,FMath::Abs(residual-LastResidual));
            LastResidual=residual;
            MaxProfile=FMath::Max(MaxProfile,FMath::Abs(residual));
            if(i==0 || i==End || i==Border) Endpoint=FMath::Max(Endpoint,FMath::Abs(residual));
        }
        const double after=FPlatformTime::Seconds();
        if(Step>64) Stats+=FString::Printf(TEXT("%d,%d,%.5f,%.5f,%.5f,%.2f\n"),Pass+1,Step,
            (t-LastTime)*1000,(after-t)*1000,FPlatformTime::ToMilliseconds(RHIGetGPUFrameCycles()),
            FPlatformMemory::GetStats().UsedPhysical/1048576.);
        LastTime=t;
        FVector eye=q-forward*700+FVector(0,0,310);
        Follow->SetActorLocationAndRotation(eye,(q+forward*600-eye).Rotation());
        Follow->GetCaptureComponent2D()->CaptureScene();
        if(Step>End){
            FString row=FString::Printf(TEXT("pass=%d reverse=%d samples=%d changes=%d miss=%d max_cm=%.6f jump_cm=%.6f endpoint_cm=%.6f"),Pass+1,int(reverse),Step,Switches,Miss,MaxProfile,MaxJump,Endpoint);
            row+=FString::Printf(TEXT(" obstructions=%d"),Obstructions);
            Results+=row+TEXT("\n");
            UE_LOG(LogTemp,Display,TEXT("TIR %s"),*row);
            if(Miss || Switches!=1 || MaxProfile>2 || MaxJump>2 || Endpoint>2 || Obstructions) Blocked++;
            Obstructions=0;
            Pass++; Step=Switches=Miss=0; LastDeck=-1; MaxProfile=MaxJump=Endpoint=0;
            if(Pass==2) TerrainLOD(2,true);
            if(Pass==4) TerrainLOD(0,true);
        }
    }
    TArray<double> Mileage;
    double Distance=0,Speed=0,Previous=0;
    int RideFrame=0,Mode=0,Changes=0,LastSide=-1;
    TUniquePtr<FArchive> Video;
    FString Telemetry=TEXT("frame,m,speed_kmh,deck,interval_ms,ride_cpu_ms,render_ms,gpu_ms,ram_mib\n");
    FVector Route(double cm) const {
        cm=FMath::Clamp(cm,0.,Mileage.Last());
        int a=0,b=Mileage.Num()-1;
        while(b-a>1){
            int mid=(a+b)/2;
            if(Mileage[mid]<=cm) a=mid; else b=mid;
        }
        return FMath::Lerp(road[a],road[b],(cm-Mileage[a])/(Mileage[b]-Mileage[a]));
    }
    void BuildBike(){
        Mileage.Add(0);
        for(int i=1;i<road.Num();i++) Mileage.Add(Mileage.Last()+FVector::Distance(road[i],road[i-1]));
        Ball->GetStaticMeshComponent()->SetVisibility(false);
        auto c=Follow->GetCaptureComponent2D();
        c->FOVAngle=88;
        auto& pp=c->PostProcessSettings;
        pp.bOverride_AutoExposureMethod=true;
        pp.AutoExposureMethod=AEM_Manual;
        pp.bOverride_AutoExposureApplyPhysicalCameraExposure=true;
        pp.AutoExposureApplyPhysicalCameraExposure=false;
        pp.bOverride_AutoExposureBias=true;
        pp.AutoExposureBias=0;
        auto body=NewObject<UProceduralMeshComponent>(Follow);
        Follow->AddInstanceComponent(body);
        body->SetupAttachment(c);
        body->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        body->RegisterComponent();
        TArray<FVector> v;
        TArray<int32> ids;
        TArray<FLinearColor> col;
        auto quad=[&](FVector a,FVector b,FVector d,FVector e,FLinearColor shade){
            int k=v.Num();
            v.Append({a,b,d,e});
            ids.Append({k,k+1,k+2,k,k+2,k+3});
            for(int j=0;j<4;j++) col.Add(shade);
        };
        // 車首採攝影機局部座標，兩根支架與內嵌儀表。
        FLinearColor dark(.012f,.018f,.027f),steel(.09f,.12f,.15f),cyan(.04f,.88f,.73f);
        for(double s:{-1.,1.}){
            quad({66,s*24,-38},{66,s*35,-13},{66,s*36.6,-13},{66,s*26,-38},dark);
            quad({65,s*25,-37},{65,s*35,-13},{65,s*35.3,-13},{65,s*25.3,-37},steel);
            quad({62,s*12,-35},{62,s*25,-29},{62,s*38,-31},{62,s*43,-38},dark);
            quad({61,s*20,-34},{61,s*26,-29},{61,s*35,-31},{61,s*28,-31},steel);
        }
        auto panel=[&](double x,double y,double z,double width,double height,FLinearColor shade){
            quad({x,y-width,z-height},{x,y-width,z+height},{x,y+width,z+height},{x,y+width,z-height},shade);
        };
        panel(60,0,-32,21,6,steel);
        panel(59,0,-32,20,6,dark);
        panel(58,0,-30,13,3,steel);
        panel(57,0,-30,12,3,dark);
        for(int j=-8;j<=8;j++) panel(56,j*1.12,-27.7,.36,j%4==0?.62:.33,j>5?FLinearColor(1,.26f,.03f):cyan);
        body->CreateMeshSection_LinearColor(0,v,ids,{},{},col,{},false);
        body->SetMaterial(0,Deck[0]->GetMaterial(0));
        // 遠景漸層天幕，先於地平線下方開始。
        v.Reset(); ids.Reset(); col.Reset();
        for(int i=0;i<64;i++){
            double a=i*PI/32,b=(i+1)*PI/32;
            auto sky=[](double r,double h){return FVector(50000+400000*cos(r),100000+400000*sin(r),15000+h);};
            quad(sky(a,-80000),sky(b,-80000),sky(b,350000),sky(a,350000),FLinearColor(.74f,.86f,.96f));
            col.Last()=col.Last(1)=FLinearColor(.06f,.33f,.75f);
        }
        auto dome=NewObject<UProceduralMeshComponent>(Deck[0]->GetOwner());
        dome->RegisterComponent();
        dome->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        dome->CreateMeshSection_LinearColor(0,v,ids,{},{},col,{},false);
        dome->SetMaterial(0,Deck[0]->GetMaterial(0));
    }
    bool Continuous=false;
    bool MeasureOnly=false;
    bool RideTick(UWorld* w){
        double cpuStart=FPlatformTime::Seconds();
        if(!Mileage.Num()){
            BuildBike();
            Continuous=FParse::Param(FCommandLine::Get(),TEXT("TIRContinuous"));
            MeasureOnly=FParse::Param(FCommandLine::Get(),TEXT("TIRMeasureOnly"));
        }
        const double now=FPlatformTime::Seconds();
        // 開放雙格的暫時回轉道，兩端保留五公尺，左右車道以半圓銜接。
        constexpr double Radius=155.0;
        constexpr double Margin=500.0;
        constexpr double TurnSpeed=160.0;
        const double straight=Mileage.Last()-2*Margin;
        const double leg=straight+UE_DOUBLE_PI*Radius;
        const double lap=2*leg;
        const double offset=FMath::Fmod(Distance,leg);
        const double sign=FMath::Fmod(Distance,lap)<leg?1.0:-1.0;
        const double start=sign>0?Margin:Mileage.Last()-Margin;
        const double station=start+sign*FMath::Min(offset,straight);
        auto tangent=[&](double d){return (Route(d+400)-Route(d-400)).GetSafeNormal();};
        double curvature=(tangent(station+sign*2000)-tangent(station+sign*500)).Size()/1500;
        constexpr double CruiseKmh = 50.0;
        constexpr double CruiseCmPerSecond = CruiseKmh * 100000.0 / 3600.0;
        const double curveLimit = sqrt(200.0 / FMath::Max(curvature, 1.e-7));
        const double turnLimit=sqrt(TurnSpeed*TurnSpeed+400.0*FMath::Max(0.0,straight-offset));
        const double target=FMath::Min3(CruiseCmPerSecond,curveLimit,turnLimit);
        if(RideFrame==0) Speed=TurnSpeed;
        Speed+=FMath::Clamp(target-Speed,-8.,5.);
        const FVector forward=tangent(station)*sign;
        const FVector right=FVector::CrossProduct(FVector::UpVector,forward).GetSafeNormal();
        const double angle=FMath::Max(0.0,offset-straight)/Radius;
        const FVector f=forward*cos(angle)-right*sin(angle);
        const FVector pos=Route(station)+Radius*(right*cos(angle)+forward*sin(angle));
        FHitResult hit;
        FVector up(0,0,150);
        Require(w->LineTraceSingleByChannel(hit,pos+up,pos-up,ECC_Visibility,FCollisionQueryParams(SCENE_QUERY_STAT(Ride),true))
            && (hit.GetComponent()==Deck[0] || hit.GetComponent()==Deck[1]),TEXT("ride off road"));
        if(Scenery){
            FHitResult obstacle;
            const FVector center=hit.ImpactPoint+FVector(0,0,100);
            Require(!w->SweepSingleByChannel(obstacle,center,center+f*50,FQuat::Identity,
                ECC_Visibility,FCollisionShape::MakeCapsule(35,90),
                FCollisionQueryParams(SCENE_QUERY_STAT(WuheClearance),true)),TEXT("rider clearance"));
        }
        int side=hit.GetComponent()==Deck[1];
        if(LastSide>=0 && LastSide!=side) Changes++;
        LastSide=side;
        FRotator view=f.Rotation();
        view.Pitch-=9;
        Follow->SetActorLocationAndRotation(hit.ImpactPoint+FVector(0,0,145),view);
        auto c=Follow->GetCaptureComponent2D();
        c->CaptureScene();
        if(Continuous){
            Distance=FMath::Fmod(Distance+Speed/30.0,lap);
            RideFrame=1;
            Changes=0;
            return true;
        }
        if(Mode==1){
            TArray<FColor> pixels;
            Require(c->TextureTarget->GameThread_GetRenderTargetResource()->ReadPixels(pixels) && pixels.Num()==1280*720,TEXT("ride capture"));
            Video->Serialize(pixels.GetData(),pixels.Num()*4);
            Require(!Video->IsError(),TEXT("ride write"));
        }else{
            Telemetry+=FString::Printf(TEXT("%d,%.4f,%.3f,%d,%.4f,%.4f,%.4f,%.4f,%.2f\n"),
                RideFrame,Distance*.01,Speed*.036,side,Previous?(now-Previous)*1000:0.,
                (FPlatformTime::Seconds()-cpuStart)*1000,FPlatformTime::ToMilliseconds(GRenderThreadTime),
                FPlatformTime::ToMilliseconds(RHIGetGPUFrameCycles()),FPlatformMemory::GetStats().UsedPhysical/1048576.);
        }
        Previous=now;
        RideFrame++;
        Distance+=Speed/30.0;
        if(Distance<lap+1000.0) return true;
        Require(Changes==2 && side==0 && Speed>0,TEXT("ride loop"));
        UE_LOG(LogTemp,Display,TEXT("TIR ride mode=%d frames=%d meters=%.2f changes=%d"),Mode,RideFrame,Distance*.01,Changes);
        if(Mode==1){
            Require(Video->Close(),TEXT("ride close"));
            Video.Reset();
            return false;
        }
        Require(FFileHelper::SaveStringToFile(Telemetry,*(Dir/TEXT("ride.csv"))),TEXT("ride telemetry"));
        if(MeasureOnly) return false;
        Video.Reset(IFileManager::Get().CreateFileWriter(*(Dir/TEXT("ride.bgra"))));
        Require(Video.IsValid(),TEXT("ride file"));
        Mode=1; RideFrame=Changes=0; Distance=Speed=0; LastSide=-1;
        return true;
    }

    int Stage=0;
    bool Tick(float) {
        if(!GEditor || !GEditor->GetEditorWorldContext().World()) return true;
        auto world=GEditor->GetEditorWorldContext().World();
        ++Frame;
        if(Frame==12) Create(world);
        if(Frame<55 || GShaderCompilingManager->IsCompiling()) return true;
        if(!Ball){
            FAssetCompilingManager::Get().FinishAllCompilation();
            Verify(); TerrainLOD(0,true); Start(world);
            return true;
        }
        if(Pass<6){ Drive(world); return true; }
        Stage++;
        if(Stage==1){
            FFileHelper::SaveStringToFile(Stats,*(Dir/TEXT("frames.csv")));
            FFileHelper::SaveStringToFile(Results,*(Dir/TEXT("passes.txt")));
        }
        if(Stage==1) TerrainLOD(0,true);
        if(Stage==31) TerrainLOD(2,false);
        if(Stage==61) TerrainLOD(2,true);
        if(Stage==91) TerrainLOD(0,true);
        FVector p=road[Border/Sub];
        if(Stage<=120 && Stage%10==0){
            const bool far=Stage>30 && Stage<=90;
            const TCHAR* filename=Stage%30 ? TEXT("warmup.png") :
                (far?(Stage==60?TEXT("control.png"):TEXT("far.png")):(Stage==30?TEXT("near.png"):TEXT("return.png")));
            Shot(world,filename,
                p+(Wuhe?(far?FVector(0,8500,12000):FVector(0,1250,2000)):far?FVector(-20000,0,33000):FVector(-1250,0,2000)),p,65);
        }
        if(Stage<121) return true;
        if(Stage==121){ Ball->SetActorLocation(SeamCenter);
        for(int s : {1,-1}){
            FVector f=(road[Border/Sub+1]-road[Border/Sub-1]).GetSafeNormal()*double(s);
            Shot(world,Wuhe?(s==1?TEXT("north.png"):TEXT("south.png")):s==1?TEXT("east.png"):TEXT("west.png"),SeamCenter-f*670+FVector(0,0,275),SeamCenter+f*410,70);
        }
        }
        if(FParse::Param(FCommandLine::Get(),TEXT("TIRRide")) && RideTick(world)) return true;
        UE_LOG(LogTemp,Display,TEXT("TIR failures=%d"),Blocked+int(Turn>1 || MaxGround>2));
        UE_LOG(LogTemp,Display,TEXT("TIR capture complete"));
        if(!FParse::Param(FCommandLine::Get(),TEXT("TIRStay"))) GEngine->Exec(world,TEXT("QUIT_EDITOR"));
        return false;
    }
};
}
class FRideMapModule : public IModuleInterface {
    Ride::FPreview Preview;
public:
    void StartupModule() override {
        if(FParse::Value(FCommandLine::Get(),TEXT("TIRData="),Preview.Dir))
            FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateRaw(&Preview,&Ride::FPreview::Tick));
    }
};
IMPLEMENT_MODULE(FRideMapModule,RideMap)
