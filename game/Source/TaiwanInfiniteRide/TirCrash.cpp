#include "TirCrash.h"
#include "TirTraffic.h"

#include "Animation/AnimSequence.h"
#include "Camera/PlayerCameraManager.h"
#include "CineCameraActor.h"
#include "CineCameraComponent.h"
#include "Components/BoxComponent.h"
#include "Components/MeshComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/GameViewportClient.h"
#include "Engine/HitResult.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "Kismet/GameplayStatics.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "PhysicsEngine/BodyInstance.h"
#include "Styling/CoreStyle.h"
#include "Widgets/Images/SImage.h"
#include "Widgets/SBoxPanel.h"

DEFINE_LOG_CATEGORY_STATIC(LogTirCrash, Log, All);

namespace
{
constexpr double Middle = 55;  // 機車物理外形的中心離地幾公分

/** 一個鏡頭：撞上之後幾秒切過來、時間放慢成幾倍、焦距與光圈。 */
struct FShot
{
	double From, Slow;
	float Focal, Stop;
};
const FShot Shots[] = {{-10, 0.16, 26, 4.0f}, {2.3, 0.26, 40, 2.8f}, {6.3, 0.55, 32, 2.8f}};
constexpr double Settles = 7.5;  // 最後一個鏡頭先看一會兒，撞上之後至少過這幾秒才算躺著不動
constexpr double Latest = 13;    // 一直微微晃動時，最晚到這時也算不動
constexpr double Fades = 0.7;
}

ATirCrash::ATirCrash()
{
	PrimaryActorTick.bCanEverTick = false;  // 由 TirRider 呼叫，順序才固定
	RootComponent = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
}

UStaticMeshComponent* ATirCrash::Part(USceneComponent* Parent)
{
	UStaticMeshComponent* New = NewObject<UStaticMeshComponent>(this);
	New->SetMobility(EComponentMobility::Movable);
	New->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	New->SetupAttachment(Parent);
	New->bAffectDistanceFieldLighting = false;
	New->RegisterComponent();
	AddInstanceComponent(New);
	return New;
}

bool ATirCrash::Open(const ATirTraffic& Traffic)
{
	USkeletalMesh* Skin = LoadObject<USkeletalMesh>(nullptr, TEXT("/Game/Map/Fall/rider_fall.rider_fall"), nullptr, LOAD_NoWarn | LOAD_Quiet);
	Sit = LoadObject<UAnimSequence>(nullptr, TEXT("/Game/Map/Fall/rider_fall_Anim.rider_fall_Anim"), nullptr, LOAD_NoWarn | LOAD_Quiet);
	TArray<TPair<UStaticMesh*, FTransform>> Parts;
	if (!Skin || !Sit || !Skin->GetPhysicsAsset() || !Traffic.Scooter(Parts))
	{
		return false;
	}
	Frame = NewObject<UBoxComponent>(this);
	Frame->SetMobility(EComponentMobility::Movable);
	Frame->SetBoxExtent(FVector(88, 24, 42));
	Frame->SetupAttachment(RootComponent);
	Frame->SetCollisionObjectType(ECC_Vehicle);
	Frame->SetCollisionResponseToAllChannels(ECR_Block);
	Frame->SetCollisionResponseToChannel(ECC_PhysicsBody, ECR_Ignore);  // 不和自己的騎士互相推擠
	Frame->SetCollisionResponseToChannel(ECC_Visibility, ECR_Ignore);
	Frame->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Frame->BodyInstance.bUseCCD = true;
	Frame->SetLinearDamping(0.15f);
	Frame->SetAngularDamping(0.8f);
	Frame->RegisterComponent();
	Frame->SetMassOverrideInKg(NAME_None, 115);
	AddInstanceComponent(Frame);
	for (const TPair<UStaticMesh*, FTransform>& One : Parts)
	{
		UStaticMeshComponent* New = Part(Frame);
		New->SetStaticMesh(One.Key);
		New->SetRelativeTransform(One.Value * FTransform(FVector(0, 0, -Middle)));
		const TArray<FName> Slots = New->GetMaterialSlotNames();
		for (int32 K = 0; K < Slots.Num(); K++)
		{
			if (Slots[K].ToString().StartsWith(TEXT("M_Paint_Body")))
			{
				New->CreateDynamicMaterialInstance(K)->SetVectorParameterValue(TEXT("Color"), FLinearColor(0.72f, 0.72f, 0.72f));  // 和自己的車頭一樣是白色
			}
		}
	}
	Rider = NewObject<USkeletalMeshComponent>(this);
	Rider->SetMobility(EComponentMobility::Movable);
	Rider->SetupAttachment(Frame);
	Rider->SetSkeletalMeshAsset(Skin);
	Rider->SetCollisionObjectType(ECC_PhysicsBody);
	Rider->SetCollisionResponseToAllChannels(ECR_Block);
	Rider->SetCollisionResponseToChannel(ECC_Vehicle, ECR_Ignore);
	Rider->SetCollisionResponseToChannel(ECC_Visibility, ECR_Ignore);
	Rider->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Rider->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
	Rider->RegisterComponent();
	AddInstanceComponent(Rider);
	// 模型面向哪裡由兩側的大腿決定，轉成和車子同一個方向
	const FReferenceSkeleton& Bones = Skin->GetRefSkeleton();
	auto At = [&](const TCHAR* Name)
	{
		FTransform Out;
		for (int32 K = Bones.FindBoneIndex(Name); K != INDEX_NONE; K = Bones.GetParentIndex(K))
		{
			Out *= Bones.GetRefBonePose()[K];
		}
		return Out.GetLocation();
	};
	const FVector Right = (At(TEXT("thigh_r")) - At(TEXT("thigh_l"))).GetSafeNormal2D();
	Seat = FTransform(FQuat(FVector::UpVector, -FMath::Atan2(-Right.X, Right.Y)), FVector(0, 0, -Middle));
	Fill = NewObject<UPointLightComponent>(this);
	Fill->SetMobility(EComponentMobility::Movable);
	Fill->SetupAttachment(RootComponent);
	Fill->IntensityUnits = ELightUnits::Candelas;
	Fill->SetAttenuationRadius(1400);
	Fill->SetSourceRadius(60);
	Fill->SetSpecularScale(0.3f);
	Fill->SetLightColor(FLinearColor(0.80f, 0.88f, 1));
	Fill->SetCastShadows(false);
	Fill->SetVisibility(false);
	Fill->RegisterComponent();
	AddInstanceComponent(Fill);
	SetActorHiddenInGame(true);
	return true;
}

FTransform ATirCrash::Bike() const
{
	return FTransform(FVector(0, 0, -Middle)) * Frame->GetComponentTransform();
}

FVector ATirCrash::View() const
{
	return Eye ? Eye->GetActorLocation() : GetActorLocation();
}

double ATirCrash::Reach() const
{
	return FVector::Dist2D(Subject(), Origin.GetLocation());
}

FVector ATirCrash::Subject() const
{
	return bHit ? Rider->GetBoneLocation(TEXT("spine_02")) : Frame->GetComponentLocation() + FVector(0, 0, 35);
}

/** 騎士坐回車上。 */
void ATirCrash::Mount()
{
	Rider->AttachToComponent(Frame, FAttachmentTransformRules::KeepRelativeTransform);
	Rider->SetRelativeTransform(Seat);
	Rider->PlayAnimation(Sit, true);
	Rider->TickAnimation(0, false);
	Rider->RefreshBoneTransforms();
}

/** 切換成只有影子，或恢復成一般看得到的人車。 */
void ATirCrash::Veil(bool bOn)
{
	bShade = bOn;
	TInlineComponentArray<UMeshComponent*> Meshes(this);
	for (UMeshComponent* One : Meshes)
	{
		One->SetFirstPersonPrimitiveType(bOn ? EFirstPersonPrimitiveType::WorldSpaceRepresentation : EFirstPersonPrimitiveType::None);
	}
}

void ATirCrash::Shade(bool bShow, const FTransform& Bike)
{
	if (bPlaying)
	{
		return;
	}
	if (bShow != bShade)
	{
		Veil(bShow);
		if (bShow)
		{
			Mount();
			const FVector Head = Frame->GetComponentTransform().InverseTransformPosition(Rider->GetBoneLocation(TEXT("head")));
			ShadeLead = FMath::Clamp(-10 - Head.X, -80.0, 80.0);  // 眼睛約在頭骨節點前面 10 cm
			UE_LOG(LogTirCrash, Display, TEXT("TIR shade head=%s lead_cm=%.0f"), *Head.ToCompactString(), ShadeLead);
		}
		SetActorHiddenInGame(!bShow);
	}
	if (bShow)
	{
		Frame->SetWorldTransform(FTransform(FVector(ShadeLead, 0, Middle)) * Bike, false, nullptr, ETeleportType::TeleportPhysics);
	}
}

void ATirCrash::Begin(TFunction<FVector(double)>&& InPath, const FTransform& Bike, double InSpeed, bool bInHeadOn, const FPostProcessSettings& Look)
{
	Path = MoveTemp(InPath);
	Origin = Bike;
	bHeadOn = bInHeadOn;
	bPlaying = true;
	bHit = bFading = bFalling = bLanded = false;
	Clock = 0;
	HitAt = StillAt = -1;
	Resting = 0;
	Side = FMath::RandBool() ? 1 : -1;
	Veil(false);  // 影子用的就是這一組，現在直接讓它現身，所以不會有兩個影子
	SetActorHiddenInGame(false);
	Mount();
	Follow(Bike, InSpeed);

	Eye = GetWorld()->SpawnActor<ACineCameraActor>();
	UCineCameraComponent* Lens = Eye->GetCineCameraComponent();
	FCameraFilmbackSettings Film;
	Film.SensorWidth = 36;
	Film.SensorHeight = 20.25f;
	Lens->SetFilmback(Film);
	Lens->LensSettings.MinFocalLength = 10;
	Lens->LensSettings.MaxFocalLength = 200;
	Lens->LensSettings.MinFStop = 1;
	Lens->SetConstraintAspectRatio(false);
	// 曝光、間接光與動態模糊沿用騎乘的鏡頭，只拿掉行車鏡頭專用的廣角材質
	Lens->PostProcessSettings = Look;
	Lens->PostProcessSettings.WeightedBlendables.Array.Reset();
	Lens->PostProcessSettings.bOverride_VignetteIntensity = true;
	Lens->PostProcessSettings.VignetteIntensity = 0.55f;
	Shot = INDEX_NONE;
	Shoot(0);
	Bars(true);
	if (APlayerController* Player = GetWorld()->GetFirstPlayerController())
	{
		Player->SetViewTarget(Eye);
		Player->PlayerCameraManager->SetGameCameraCutThisFrame();
	}
	UE_LOG(LogTirCrash, Display, TEXT("TIR crash begin kind=%s speed_kmh=%.0f"), bHeadOn ? TEXT("headon") : TEXT("solo"), Speed * 0.036);
	if (!bHeadOn)
	{
		Hit(nullptr, FVector::ZeroVector, false);
	}
}

void ATirCrash::Follow(const FTransform& Bike, double InSpeed)
{
	Speed = InSpeed;
	Frame->SetWorldTransform(FTransform(FVector(0, 0, Middle)) * Bike, false, nullptr, ETeleportType::TeleportPhysics);
}

void ATirCrash::Hit(USceneComponent* Struck, const FVector& Size, bool bCar)
{
	bHit = true;
	HitAt = Clock;
	Origin = Bike();
	const FVector Ahead = Frame->GetForwardVector().GetSafeNormal2D(), Right = Frame->GetRightVector().GetSafeNormal2D();
	for (int32 K = 0; Struck && K < (bCar ? 2 : 1); K++)
	{
		// 汽車的車頭與車廂各一塊，機車只有下半部，跟著撞過來的車移動
		UBoxComponent* Wall = NewObject<UBoxComponent>(this);
		Wall->SetMobility(EComponentMobility::Movable);
		const bool bCabin = K == 1;
		Wall->SetBoxExtent(bCabin ? FVector(Size.X * 0.29, Size.Y * 0.40, Size.Z * 0.24) : FVector(Size.X * 0.5, Size.Y * 0.48, Size.Z * 0.23));
		Wall->SetupAttachment(Struck);
		Wall->SetRelativeLocation(FVector(bCabin ? -Size.X * 0.06 : 0, 0, Size.Z * (bCabin ? 0.74 : 0.36)));
		Wall->SetCollisionObjectType(ECC_WorldDynamic);
		Wall->SetCollisionResponseToAllChannels(ECR_Ignore);
		Wall->SetCollisionResponseToChannel(ECC_PhysicsBody, ECR_Block);
		Wall->SetCollisionResponseToChannel(ECC_Vehicle, ECR_Block);
		Wall->SetCollisionEnabled(ECollisionEnabled::QueryAndPhysics);
		Wall->RegisterComponent();
		Walls.Add(Wall);
	}
	Frame->SetCollisionEnabled(ECollisionEnabled::QueryAndPhysics);
	Frame->SetSimulatePhysics(true);
	if (bHeadOn)
	{
		// 車子被頂回去、車尾翹起，人往前上方拋出
		Frame->SetPhysicsLinearVelocity(-Ahead * Speed * 0.35 + FVector(0, 0, 190) + Right * Side * 120);
		Frame->SetPhysicsAngularVelocityInRadians(Right * 3.2 + FVector::UpVector * Side * 2.6);
		Release(Ahead * FMath::Max(Speed, 700.0) * 0.95 + FVector(0, 0, bCar ? 560 : 420) + Right * Side * 90, Right * 5.5 + FVector::UpVector * Side * 1.2);
	}
	else
	{
		// 前輪鎖死，車子往旁邊倒下滑行，人越過車頭
		Frame->SetPhysicsLinearVelocity(Ahead * Speed * 0.72 + FVector(0, 0, 130) + Right * Side * 60);
		Frame->SetPhysicsAngularVelocityInRadians(Right * 2.4 + Ahead * Side * 3.0 + FVector::UpVector * Side * 1.6);
		Release(Ahead * FMath::Max(Speed, 700.0) * 1.05 + FVector(0, 0, 430) + Right * Side * 110, Right * 5.0 + Ahead * Side * 1.5);
	}
}

/** 整個人以同一個速度與轉動拋出去，之後由關節與地面決定怎麼摔。 */
void ATirCrash::Release(const FVector& Throw, const FVector& Turn)
{
	Rider->DetachFromComponent(FDetachmentTransformRules::KeepWorldTransform);
	Rider->SetCollisionEnabled(ECollisionEnabled::QueryAndPhysics);
	Rider->SetAllBodiesSimulatePhysics(true);
	Rider->SetAllUseCCD(true);
	Rider->WakeAllRigidBodies();
	const FVector Centre = Rider->GetBoneLocation(TEXT("spine_02"));
	for (FBodyInstance* One : Rider->Bodies)
	{
		if (One && One->IsValidBodyInstance())
		{
			One->SetLinearVelocity(Throw + FVector::CrossProduct(Turn, One->GetCOMPosition() - Centre), false);
			One->SetAngularVelocityInRadians(Turn, false);
		}
	}
}

/** From 看得到 To 嗎。看不到時 Best 是擋住之前最遠的位置。 */
bool ATirCrash::Sees(const FVector& From, const FVector& To, FVector& Best) const
{
	FCollisionQueryParams Params(SCENE_QUERY_STAT(TirCrash), true, this);
	FHitResult Out;
	const bool bWall = GetWorld()->SweepSingleByChannel(Out, From, To, FQuat::Identity, ECC_Visibility, FCollisionShape::MakeSphere(20), Params);
	Best = bWall ? FMath::Lerp(From, To, double(FMath::Max(0.0f, Out.Time - 0.05f))) : To;
	return !bWall;
}

/** 換鏡頭。位置優先選在路面上，被擋住就換另一側。 */
void ATirCrash::Shoot(int32 Which)
{
	Shot = Which;
	const FVector Now = Subject();
	const FVector Ahead = Origin.GetUnitAxis(EAxis::X).GetSafeNormal2D(), Right = Origin.GetUnitAxis(EAxis::Y).GetSafeNormal2D();
	const FVector Ground = Origin.GetLocation();
	TArray<FVector> Picks;
	if (Which == 0)
	{
		// 側面低角度，看著車與人分開。對撞時撞擊點在更前面
		const double Lead = bHeadOn ? 330 : 420;
		Picks = {Ground + Ahead * Lead - Right * 520 + FVector(0, 0, 95), Ground + Ahead * Lead + Right * 480 + FVector(0, 0, 110), Ground + Ahead * (Lead + 420) - Right * 330 + FVector(0, 0, 130)};
	}
	else if (Which == 1)
	{
		// 正前方貼近地面，人朝鏡頭飛過來
		const FVector Spot = Path(1750);
		Picks = {Spot - Right * 170 + FVector(0, 0, 50), Spot + Right * 150 + FVector(0, 0, 60), Spot + FVector(0, 0, 160)};
	}
	else
	{
		// 落地之後，慢慢繞著人看
		Picks = {Now - Right * 330 + Ahead * 170 + FVector(0, 0, 130), Now - Ahead * 360 + FVector(0, 0, 140), Now + Right * 330 + FVector(0, 0, 150), Now + FVector(-60, 0, 420)};
	}
	double Most = -1;
	for (const FVector& One : Picks)
	{
		FVector Best;
		const bool bClear = Sees(Now, One, Best);
		const double Far = FVector::Dist(Now, Best) / FVector::Dist(Now, One);
		if (Far > Most)
		{
			Most = Far;
			Stand = Best;
		}
		if (bClear)
		{
			break;
		}
	}
	Aim = Was = Now;
	Eye->SetActorLocationAndRotation(Stand, (Now - Stand).Rotation());  // 馬上就位，否則第一格會拍到海上的原點
	UCineCameraComponent* Lens = Eye->GetCineCameraComponent();
	Lens->SetCurrentFocalLength(Shots[Which].Focal);
	Lens->SetCurrentAperture(Shots[Which].Stop);
	UGameplayStatics::SetGlobalTimeDilation(this, Shots[Which].Slow);
	if (APlayerController* Player = GetWorld()->GetFirstPlayerController())
	{
		Player->PlayerCameraManager->SetGameCameraCutThisFrame();
	}
}

bool ATirCrash::Advance(double Seconds, double Night)
{
	if (!bPlaying)
	{
		return false;
	}
	Clock += Seconds;
	const double Since = bHit ? Clock - HitAt : -1;
	if (Shot + 1 < UE_ARRAY_COUNT(Shots) && Since >= Shots[Shot + 1].From)
	{
		Shoot(Shot + 1);
	}
	if (bHit && !bLanded)
	{
		// 往下掉到一半突然停住，就是碰到地面
		const double Drop = Rider->GetPhysicsLinearVelocity(TEXT("spine_02")).Z;
		bLanded = bFalling && Drop > -80;
		bFalling |= Drop < -200;
	}
	if (bHit && StillAt < 0)
	{
		double Most = 0;
		for (const FBodyInstance* One : Rider->Bodies)
		{
			Most = One && One->IsValidBodyInstance() ? FMath::Max(Most, One->GetUnrealWorldVelocity().Size()) : Most;
		}
		Resting = Most < 25 ? Resting + Seconds : 0;
		if ((Since >= Settles && Resting > 0.4) || Since >= Latest)
		{
			StillAt = Since;
			UE_LOG(LogTirCrash, Display, TEXT("TIR crash still at=%.1f moving=%.0f linger=%.1f"), Since, Most, Linger);
		}
	}
	const double Ends = StillAt < 0 ? MAX_dbl : StillAt + Linger;
	const FVector Now = Subject();
	Aim = FMath::VInterpTo(Aim, Now, Seconds, Shot == 0 ? 9.0f : 14.0f);
	FVector At = Stand;
	if (Shot == 2)
	{
		// 人還在滾就跟著走，每秒繞 5 度，撞到東西就停在原處
		const FVector Next = Now + FRotator(0, 5 * Seconds, 0).RotateVector(Stand - Was);
		FVector Best;
		Stand = At = Sees(Now, Next, Best) ? Next : Stand;
	}
	Was = Now;
	// 鏡頭不能埋進地面
	FHitResult Floor;
	if (GetWorld()->LineTraceSingleByChannel(Floor, At + FVector(0, 0, 150), At - FVector(0, 0, 400), ECC_Visibility, FCollisionQueryParams(SCENE_QUERY_STAT(TirCrashFloor), true, this)))
	{
		At.Z = FMath::Max(At.Z, Floor.ImpactPoint.Z + 30);
	}
	Eye->SetActorLocationAndRotation(At, (Aim - At).Rotation());
	Fill->SetVisibility(Night > 0.05);
	Fill->SetIntensity(14 * Night);
	Fill->SetWorldLocation(Now + (At - Now).GetSafeNormal() * 230 + FVector(0, 0, 260));
	FCameraFocusSettings Focus;
	Focus.FocusMethod = ECameraFocusMethod::Manual;
	Focus.ManualFocusDistance = FVector::Dist(At, Now);
	Eye->GetCineCameraComponent()->SetFocusSettings(Focus);
	if (Since >= Ends && !bFading)
	{
		bFading = true;
		UGameplayStatics::SetGlobalTimeDilation(this, 1);
		UE_LOG(LogTirCrash, Display, TEXT("TIR crash rider_m=%.1f above_cm=%.0f speed=%.0f"), FVector::Dist2D(Now, Origin.GetLocation()) / 100, Now.Z - Origin.GetLocation().Z, Rider->GetPhysicsLinearVelocity(TEXT("spine_02")).Size());
		if (APlayerController* Player = GetWorld()->GetFirstPlayerController())
		{
			Player->PlayerCameraManager->StartCameraFade(0, 1, Fades, FLinearColor::Black, false, true);
		}
	}
	return Since >= Ends + Fades + 0.15;
}

void ATirCrash::Close()
{
	bPlaying = bHit = false;
	UGameplayStatics::SetGlobalTimeDilation(this, 1);
	Bars(false);
	Fill->SetVisibility(false);
	for (UBoxComponent* Wall : Walls)
	{
		Wall->DestroyComponent();
	}
	Walls.Reset();
	Rider->SetAllBodiesSimulatePhysics(false);
	Rider->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Frame->SetSimulatePhysics(false);
	Frame->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Frame->AttachToComponent(RootComponent, FAttachmentTransformRules::KeepWorldTransform);
	SetActorHiddenInGame(true);
	if (Eye)
	{
		Eye->Destroy();
		Eye = nullptr;
	}
	UE_LOG(LogTirCrash, Display, TEXT("TIR crash end"));
}

/** 電影比例的上下黑邊。 */
void ATirCrash::Bars(bool bShow)
{
	UGameViewportClient* View = GetWorld()->GetGameViewport();
	if (!View || bShow == Black.IsValid())
	{
		return;
	}
	if (!bShow)
	{
		View->RemoveViewportWidgetContent(Black.ToSharedRef());
		Black.Reset();
		return;
	}
	const FSlateBrush* White = FCoreStyle::Get().GetBrush("GenericWhiteBox");
	Black = SNew(SVerticalBox)
		+ SVerticalBox::Slot().FillHeight(0.128f)[SNew(SImage).Image(White).ColorAndOpacity(FLinearColor::Black)]
		+ SVerticalBox::Slot().FillHeight(0.744f)
		+ SVerticalBox::Slot().FillHeight(0.128f)[SNew(SImage).Image(White).ColorAndOpacity(FLinearColor::Black)];
	View->AddViewportWidgetContent(Black.ToSharedRef(), 50);
}
