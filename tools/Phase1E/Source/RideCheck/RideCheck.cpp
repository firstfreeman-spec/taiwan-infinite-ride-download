#include "CoreMinimal.h"
#include "Modules/ModuleManager.h"
#include "Engine/World.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "GameFramework/PlayerController.h"
#include "Camera/CameraActor.h"
#include "ProceduralMeshComponent.h"
#include "Materials/MaterialInterface.h"
#include "Misc/FileHelper.h"
#include "Containers/Ticker.h"

namespace CheckRide {
template<typename T>
TArray<T> Read(const FString& path,int32 count){
    TArray<uint8> bytes;
    if(!FFileHelper::LoadFileToArray(bytes,*path) || bytes.Num()!=count*sizeof(T))
        UE_LOG(LogTemp,Fatal,TEXT("Invalid packaged route %s"),*path);
    TArray<T> out;
    out.SetNumUninitialized(count);
    FMemory::Memcpy(out.GetData(),bytes.GetData(),bytes.Num());
    return out;
}

struct FCheck {
    TArray<FVector> road;
    UProceduralMeshComponent* deck[2]={};
    ACameraActor* camera=nullptr;
    int frame=0;
    bool wuhe=false;
    FVector seam;

    void Build(UWorld* world){
        wuhe=FParse::Param(FCommandLine::Get(),TEXT("Wuhe"));
        const FString dir=FPaths::ProjectContentDir()/TEXT("Routes")/(wuhe?TEXT("B"):TEXT("A"));
        road=Read<FVector>(dir/TEXT("road.bin"),wuhe?2146:1008);
        const int boundary=wuhe?1027:503;
        seam=road[boundary];
        UMaterialInterface* material=LoadObject<UMaterialInterface>(nullptr,TEXT("/Game/Check/RouteColor.RouteColor"));
        if(!material) UE_LOG(LogTemp,Fatal,TEXT("Missing RouteColor"));
        TArray<FVector> vertices;
        TArray<int32> indices;
        TArray<FLinearColor> colors;
        auto section=[&](bool collision){
            auto actor=world->SpawnActor<AActor>();
            auto mesh=NewObject<UProceduralMeshComponent>(actor);
            actor->SetRootComponent(mesh);
            actor->AddInstanceComponent(mesh);
            mesh->SetCollisionProfileName(TEXT("BlockAll"));
            mesh->SetCollisionEnabled(collision?ECollisionEnabled::QueryOnly:ECollisionEnabled::NoCollision);
            mesh->bUseComplexAsSimpleCollision=true;
            mesh->RegisterComponent();
            mesh->CreateMeshSection_LinearColor(0,vertices,indices,{},{},colors,{},collision);
            mesh->SetMaterial(0,material);
            vertices.Reset(); indices.Reset(); colors.Reset();
            return mesh;
        };
        constexpr int N=1009;
        TArray<uint16> prior;
        for(int t=0;t<2;t++){
            const auto heights=Read<uint16>(dir/FString::Printf(TEXT("tile%d.r16"),t),N*N);
            for(int i=0;t && i<N;i++){
                if(prior[wuhe?i*N+N-1:(N-1)*N+i]!=heights[wuhe?i*N:i])
                    UE_LOG(LogTemp,Fatal,TEXT("Terrain seam mismatch"));
            }
            prior=heights;
            constexpr int stride=4;
            constexpr int width=(N-1)/stride+1;
            for(int y=0;y<N;y+=stride) for(int x=0;x<N;x+=stride){
                const double z=15000.+(int(heights[y*N+x])-32768)*100./128;
                int k=vertices.Add(FVector(x*100000./1008+(wuhe?t*100000:0),
                    y*100000./1008+(wuhe?0:t*100000),z));
                colors.Add(FLinearColor(.08f,.26f,.13f)*float(.8+.2*sin(z*.005)));
                if(x && y) indices.Append({k-width-1,k-width,k,k-width-1,k,k-1});
            }
            section(false);
            auto strip=[&](double a,double b,double height,FLinearColor color,bool dash){
                for(int i=t?boundary:0;i<(t?road.Num()-1:boundary);i++){
                    if(dash && i%6>=3) continue;
                    int k=vertices.Num();
                    for(int j:{i,i+1}){
                        FVector f=road[FMath::Min(j+1,road.Num()-1)]-road[FMath::Max(j-1,0)];
                        FVector side=FVector::CrossProduct(FVector::UpVector,f).GetSafeNormal();
                        for(double off:{a,b}){
                            vertices.Add(road[j]+side*off+FVector(0,0,height));
                            colors.Add(color);
                        }
                    }
                    indices.Append({k,k+1,k+2,k+1,k+3,k+2});
                }
            };
            strip(-350,350,1,FLinearColor(.045f,.055f,.07f),false);
            deck[t]=section(true);
            strip(-10,10,2,FLinearColor(1,.55f,.02f),true);
            for(double s:{-320.,320.}) strip(s-8,s+8,2,FLinearColor::White,false);
            section(false);
        }
        int switches=0;
        for(int direction:{1,-1}){
            int last=-1;
            for(int i=0;i<road.Num();i++){
                const FVector p=road[direction>0?i:road.Num()-1-i];
                FVector up(0,0,100);
                FHitResult h;
                if(!world->SweepSingleByChannel(h,p+up,p-up,FQuat::Identity,ECC_Visibility,
                        FCollisionShape::MakeSphere(1.0f),FCollisionQueryParams(TEXT("Route"),true))
                   || (h.GetComponent()!=deck[0] && h.GetComponent()!=deck[1]) || FMath::Abs(h.ImpactPoint.Z-p.Z)>2)
                    UE_LOG(LogTemp,Fatal,TEXT("Road collision failed %d"),i);
                int current=h.GetComponent()==deck[1];
                if(last>=0 && current!=last) switches++;
                last=current;
            }
            if(switches!=(direction>0?1:2)) UE_LOG(LogTemp,Fatal,TEXT("Crossing count failed"));
        }
        UE_LOG(LogTemp,Display,TEXT("TIR PACKAGE PASS sample=%s nodes=%d checks=%d crossings=%d seam=1009"),
            wuhe?TEXT("B"):TEXT("A"),road.Num(),road.Num()*2,switches);
        camera=world->SpawnActor<ACameraActor>();
        camera->SetActorLocationAndRotation(seam+FVector(-5000,-3500,4500),FVector(5000,3500,-4500).Rotation());
    }
    bool Tick(float){
        if(!GEngine || !GEngine->GameViewport) return true;
        auto world=GEngine->GameViewport->GetWorld();
        if(!world || !world->HasBegunPlay() || !world->GetFirstPlayerController()) return true;
        if(!camera) Build(world);
        world->GetFirstPlayerController()->SetViewTarget(camera);
        frame++;
        if(frame==100) FScreenshotRequest::RequestScreenshot(wuhe?TEXT("B.png"):TEXT("A.png"),false,false);
        if(frame==180 && FParse::Param(FCommandLine::Get(),TEXT("CheckExit"))) FPlatformMisc::RequestExit(false);
        return true;
    }
};
}
class FRideCheckModule : public FDefaultGameModuleImpl {
    CheckRide::FCheck checkRide;
    FTSTicker::FDelegateHandle handle;
public:
    void StartupModule() override{
        handle=FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateRaw(&checkRide,&CheckRide::FCheck::Tick));
    }
    void ShutdownModule() override {FTSTicker::GetCoreTicker().RemoveTicker(handle);}
};
IMPLEMENT_PRIMARY_GAME_MODULE(FRideCheckModule,RideCheck,"RideCheck");
