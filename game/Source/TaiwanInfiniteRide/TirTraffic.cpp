#include "TirTraffic.h"

#include "Components/StaticMeshComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/StaticMesh.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"

namespace
{
constexpr double Nearest = 28000;  // 在前方 280 m 外才出現，遠到看不出是突然冒出來的
constexpr double Farthest = 160000;  // 最遠只排到前方 1.6 km，排不下的先等著
constexpr double Behind = 1500;    // 錯身 15 m 後離開畫面
constexpr double Still = 250;      // 停下來時與前車相隔 2.5 m
constexpr double Follow = 1.1;     // 行駛時再多留幾秒的距離

// 台灣路上常見的車色、外套、褲子與安全帽（線性）
const FLinearColor Paints[] = {{0.72f, 0.72f, 0.72f}, {0.02f, 0.02f, 0.022f}, {0.40f, 0.012f, 0.012f}, {0.015f, 0.06f, 0.25f}, {0.18f, 0.19f, 0.20f}, {0.55f, 0.42f, 0.03f}, {0.05f, 0.28f, 0.27f}};
const FLinearColor Autos[] = {{0.72f, 0.72f, 0.71f}, {0.70f, 0.70f, 0.70f}, {0.36f, 0.37f, 0.38f}, {0.09f, 0.095f, 0.10f}, {0.015f, 0.015f, 0.017f}, {0.02f, 0.05f, 0.14f}, {0.24f, 0.015f, 0.018f}, {0.30f, 0.26f, 0.19f}};
const FLinearColor Coats[] = {{0.035f, 0.045f, 0.085f}, {0.10f, 0.10f, 0.105f}, {0.27f, 0.25f, 0.21f}, {0.16f, 0.025f, 0.03f}, {0.05f, 0.09f, 0.05f}, {0.45f, 0.45f, 0.44f}, {0.09f, 0.15f, 0.25f}};
const FLinearColor Legs[] = {{0.03f, 0.045f, 0.08f}, {0.02f, 0.02f, 0.022f}, {0.14f, 0.12f, 0.085f}, {0.07f, 0.07f, 0.075f}};
const FLinearColor Hats[] = {{0.70f, 0.70f, 0.70f}, {0.02f, 0.02f, 0.022f}, {0.35f, 0.02f, 0.02f}, {0.12f, 0.13f, 0.14f}, {0.55f, 0.20f, 0.25f}};
}

ATirTraffic::ATirTraffic()
{
	PrimaryActorTick.bCanEverTick = false;  // 由 TirRider 在移動之後呼叫，兩邊才在同一格
	RootComponent = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
}

UStaticMeshComponent* ATirTraffic::Part(USceneComponent* Parent)
{
	UStaticMeshComponent* New = NewObject<UStaticMeshComponent>(this);
	New->SetMobility(EComponentMobility::Movable);
	New->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	New->SetupAttachment(Parent);
	New->bAffectDistanceFieldLighting = false;
	New->SetVisibility(false);
	New->RegisterComponent();
	AddInstanceComponent(New);
	return New;
}

int32 ATirTraffic::Open(const TArray<TSharedPtr<FJsonValue>>& Listed, TArray<FVector4d>&& Line, double InStep, int32 Count)
{
	if (Line.Num() < 100)
	{
		return 0;
	}
	auto Load = [this](const FString& Name)
	{
		UStaticMesh* Mesh = LoadObject<UStaticMesh>(nullptr, *FString::Printf(TEXT("/Game/Map/Mesh/%s.%s"), *Name, *Name), nullptr, LOAD_NoWarn | LOAD_Quiet);
		if (Mesh)
		{
			Kept.AddUnique(Mesh);
		}
		return Mesh;
	};
	double Cars = 1;  // 汽車出現的比重再乘幾倍，檢查用
	FParse::Value(FCommandLine::Get(), TEXT("TirCars="), Cars);
	for (const TSharedPtr<FJsonValue>& Value : Listed)
	{
		const TSharedPtr<FJsonObject>& Item = Value->AsObject();
		FKind Kind;
		Kind.Body = Load(Item->GetStringField(TEXT("mesh")));
		bool bWhole = Kind.Body != nullptr;
		FString Rider;
		if (Item->TryGetStringField(TEXT("rider"), Rider))
		{
			Kind.Rider = Load(Rider);
			bWhole &= Kind.Rider != nullptr;
		}
		for (const TSharedPtr<FJsonValue>& One : Item->GetArrayField(TEXT("wheels")))
		{
			const TSharedPtr<FJsonObject>& Data = One->AsObject();
			const TArray<TSharedPtr<FJsonValue>>& At = Data->GetArrayField(TEXT("at_cm"));
			FWheel& Wheel = Kind.Wheels.AddDefaulted_GetRef();
			Wheel.Mesh = Load(Data->GetStringField(TEXT("mesh")));
			Wheel.At = FVector(At[0]->AsNumber(), At[1]->AsNumber(), At[2]->AsNumber());
			Wheel.Radius = FMath::Max(1.0, Data->GetNumberField(TEXT("radius_cm")));
			Data->TryGetBoolField(TEXT("steer"), Wheel.bSteer);
			Data->TryGetBoolField(TEXT("flip"), Wheel.bFlip);
			bWhole &= Wheel.Mesh != nullptr;
		}
		Item->TryGetNumberField(TEXT("length_cm"), Kind.Long);
		Item->TryGetNumberField(TEXT("base_cm"), Kind.Base);
		Item->TryGetNumberField(TEXT("share"), Kind.Share);
		Item->TryGetBoolField(TEXT("lean"), Kind.bLean);
		for (auto& Range : {TPair<const TCHAR*, FVector2D*>(TEXT("pace"), &Kind.Pace), TPair<const TCHAR*, FVector2D*>(TEXT("side_cm"), &Kind.Side)})
		{
			const TArray<TSharedPtr<FJsonValue>>* Pair = nullptr;
			if (Item->TryGetArrayField(Range.Key, Pair) && Pair->Num() == 2)
			{
				*Range.Value = FVector2D((*Pair)[0]->AsNumber(), (*Pair)[1]->AsNumber());
			}
		}
		Kind.Share *= Kind.bLean ? 1 : Cars;
		if (Kind.Body)
		{
			// 會發光的材質取自機車，汽車的燈罩晚上也換成它
			for (const FStaticMaterial& One : Kind.Body->GetStaticMaterials())
			{
				const FString Slot = One.MaterialSlotName.ToString();
				HeadGlow = Slot.StartsWith(TEXT("M_Glow_Head")) ? One.MaterialInterface : HeadGlow;
				TailGlow = Slot.StartsWith(TEXT("M_Glow_Tail")) ? One.MaterialInterface : TailGlow;
			}
			Kind.Lamp = Kind.bLean ? FVector(50, 0, 105) : FVector(Kind.Body->GetBoundingBox().Max.X - 5, 0, 68);
		}
		if (bWhole && Kind.Share > 0)
		{
			Wheels = FMath::Max(Wheels, Kind.Wheels.Num());
			Kinds.Add(MoveTemp(Kind));
		}
	}
	if (Kinds.IsEmpty())
	{
		return 0;
	}
	Way = MoveTemp(Line);
	Step = InStep;
	Length = Step * Way.Num();
	Dice.GenerateNewSeed();
	Crowd(Count);
	while (Rides.Num() < Most)
	{
		AddRide();
	}
	return Kinds.Num();
}

void ATirTraffic::AddRide()
{
	FRide& Ride = Rides.AddDefaulted_GetRef();
	Ride.Frame = NewObject<USceneComponent>(this);
	Ride.Frame->SetMobility(EComponentMobility::Movable);
	Ride.Frame->SetupAttachment(RootComponent);
	Ride.Frame->SetVisibility(false);
	Ride.Frame->RegisterComponent();
	AddInstanceComponent(Ride.Frame);
	Ride.Body = Part(Ride.Frame);
	Ride.Rider = Part(Ride.Body);
	for (int32 K = 0; K < Wheels; K++)
	{
		Ride.Wheels.Add(Part(Ride.Frame));
	}
	Beams.AddDefaulted_GetRef().Make(this, Ride.Frame);
}

void ATirTraffic::Crowd(int32 Count)
{
	Most = FMath::Clamp(Count, 0, 30);
}

FVector4d ATirTraffic::Sample(double At) const
{
	const double Where = FMath::Fmod(FMath::Fmod(At, Length) + Length, Length) / Step;
	const int32 I = FMath::Min(int32(Where), Way.Num() - 1);
	const FVector4d& A = Way[I];
	return A + (Way[(I + 1) % Way.Num()] - A) * (Where - I);
}

/** 換一種車與一套顏色，看起來才不會都是同一個人。 */
void ATirTraffic::Dress(FRide& Ride)
{
	double Sum = 0;
	for (const FKind& Kind : Kinds)
	{
		Sum += Kind.Share;
	}
	double Draw = Dice.FRand() * Sum;
	Ride.Kind = 0;
	while (Ride.Kind < Kinds.Num() - 1 && Draw >= Kinds[Ride.Kind].Share)
	{
		Draw -= Kinds[Ride.Kind++].Share;
	}
	const FKind& Kind = Kinds[Ride.Kind];
	auto Pick = [this](TConstArrayView<FLinearColor> From) { return From[Dice.RandHelper(From.Num())]; };
	const TPair<const TCHAR*, FLinearColor> Looks[] = {{TEXT("M_Paint_Body"), Pick(Paints)}, {TEXT("M_Paint_Car"), Pick(Autos)}, {TEXT("M_Cloth_Jacket"), Pick(Coats)}, {TEXT("M_Cloth_Trousers"), Pick(Legs)}, {TEXT("M_Paint_Helmet"), Pick(Hats)}};
	Ride.Glows.Reset();
	auto Wear = [&](UStaticMeshComponent* Part, UStaticMesh* Mesh)
	{
		Part->EmptyOverrideMaterials();
		Part->SetStaticMesh(Mesh);
		if (!Mesh)
		{
			return;
		}
		const TArray<FName> Slots = Part->GetMaterialSlotNames();
		for (int32 K = 0; K < Slots.Num(); K++)
		{
			const FString Slot = Slots[K].ToString();
			const bool bHead = Slot.StartsWith(TEXT("M_Glow_Head")) || (!Kind.bLean && Slot.StartsWith(TEXT("M_Bike_Lamp")));
			const bool bTail = Slot.StartsWith(TEXT("M_Glow_Tail")) || (!Kind.bLean && Slot.StartsWith(TEXT("M_Bike_Red")));
			UMaterialInterface* Shining = bHead ? HeadGlow.Get() : bTail ? TailGlow.Get() : nullptr;
			if (Shining && (Kind.bLean || Night > 0.3))
			{
				Ride.Glows.Emplace(Part->CreateDynamicMaterialInstance(K, Shining), bHead);
			}
			for (const auto& Look : Looks)
			{
				if (Slot.StartsWith(Look.Key))
				{
					Part->CreateDynamicMaterialInstance(K)->SetVectorParameterValue(TEXT("Color"), Look.Value);
				}
			}
		}
	};
	Wear(Ride.Body, Kind.Body);
	Wear(Ride.Rider, Kind.Rider);
	for (int32 K = 0; K < Ride.Wheels.Num(); K++)
	{
		Wear(Ride.Wheels[K], Kind.Wheels.IsValidIndex(K) ? Kind.Wheels[K].Mesh : nullptr);
	}
	Ride.Pace = Dice.FRandRange(Kind.Pace.X, Kind.Pace.Y);
	Ride.Side = Dice.FRandRange(Kind.Side.X, Kind.Side.Y);
	Ride.Bank = Ride.BankRate = Ride.Nod = Ride.NodRate = 0;
}

/** 與主角相距 150 m 內切近燈，其他時候用遠燈。遠燈亮時燈罩也比較刺眼。 */
void ATirTraffic::Shine(FRide& Ride, double Gap, bool bSeen, double Seconds)
{
	const FKind& Kind = Kinds[Ride.Kind];
	FTirBeam& Beam = Beams[&Ride - Rides.GetData()];
	const FLinearColor Color = Kind.bLean ? FLinearColor(1, 0.86f, 0.66f) : FLinearColor(0.93f, 0.96f, 1);
	Beam.Put(Kind.Lamp);
	Beam.Update(Gap > 0 ? Gap : MAX_dbl, bSeen ? Night : 0, Seconds, Color, Kind.bLean ? 0.8 : 1.5);
	for (const TPair<UMaterialInstanceDynamic*, bool>& One : Ride.Glows)
	{
		if (One.Key)
		{
			One.Key->SetVectorParameterValue(TEXT("Color"), One.Value ? Color * (1 + 2 * Night * Beam.Part) : FLinearColor(0.75f, 0.02f, 0.01f));
		}
	}
}

void ATirTraffic::Advance(const FVector& Me, double Seconds, double Fast, TFunctionRef<bool(const FVector&)> Shown)
{
	if (Rides.Num() < Most)
	{
		AddRide();  // 一格只多做一台，畫面才不會停頓
	}
	if (Rides.IsEmpty())
	{
		return;
	}
	// 自己在對向行駛線旁邊的哪裡
	int32 Close = 0;
	double Best = MAX_dbl;
	for (int32 K = 0; K < Way.Num(); K++)
	{
		const double Far = FMath::Square(Way[K].X - Me.X) + FMath::Square(Way[K].Y - Me.Y);
		if (Far < Best)
		{
			Best = Far;
			Close = K;
		}
	}
	const double Here = Close * Step;
	// 還有多遠才錯身，負的為已經過去。路線是一圈，所以取較短的一邊
	auto Left = [&](const FRide& Ride)
	{
		const double Gap = FMath::Fmod(Here - Ride.At + 2 * Length, Length);
		return Gap > Length / 2 ? Gap - Length : Gap;
	};
	Meet = MAX_dbl;
	double Last = 0;
	int32 Out = 0;  // 正在路上的有幾台
	for (const FRide& Ride : Rides)
	{
		Out += Ride.At >= 0;
		const double Gap = Ride.At < 0 ? 0 : Left(Ride);
		Last = Gap < Farthest * 1.2 ? FMath::Max(Last, Gap) : Last;
	}
	for (FRide& Ride : Rides)
	{
		const double Gap = Ride.At < 0 ? 0 : Left(Ride);
		const bool bAim = Aim == &Ride - Rides.GetData();
		const bool bGone = Ride.At >= 0 && !bAim && (Gap < -Behind || Gap > Nearest);  // 拿掉也看不到
		if ((Ride.At < 0 && Out >= Most) || (bGone && Out > Most))
		{
			Out -= bGone;
			Passed += bGone && Gap < 0;
			Ride.At = Ride.Room = -1;
			Ride.Frame->SetVisibility(false, true);
			continue;
		}
		if (Ride.At < 0 || (Gap < -Behind && !bAim) || Gap > Farthest * 1.2)
		{
			Passed += Ride.At >= 0 && Gap < 0;
			if (Ride.Room < 0)
			{
				// 有時單獨一台，有時兩三台一起
				Ride.Room = Dice.FRand() < 0.35 ? Dice.FRandRange(2400, 4800) : Dice.FRandRange(12000, 42000) * 5 / FMath::Max(Most, 1);  // 5 台時的間隔為準
			}
			const double Next = FMath::Max(Nearest, Last + Ride.Room);
			if (Next > Farthest)
			{
				Out -= Ride.At >= 0;
				Ride.At = -1;
				Ride.Frame->SetVisibility(false, true);
				continue;
			}
			Last = Next;
			Out += Ride.At < 0;
			Ride.Room = -1;
			Dress(Ride);
			Ride.At = FMath::Fmod(Here - Last + 2 * Length, Length);
			Ride.Speed = Sample(Ride.At).W * Ride.Pace;
		}
		const FKind& Kind = Kinds[Ride.Kind];
		double Want = Sample(Ride.At).W * Ride.Pace;
		for (const FRide& Other : Rides)
		{
			const double Ahead = &Other == &Ride || Other.At < 0 ? -1 : FMath::Fmod(Other.At - Ride.At + Length, Length);
			if (Ahead > 0 && Ahead < 8000)
			{
				// 跟在前車後面，不超車。太近就比前車慢，拉開之後恢復
				const double Between = Ahead - (Kind.Long + Kinds[Other.Kind].Long) / 2;
				Nearby = FMath::Min(Nearby, Between);
				Want = FMath::Min(Want, FMath::Max(0.0, Other.Speed + (Between - Still - Ride.Speed * Follow) / 1.5));
			}
		}
		if (Halt > 0 && !bAim && Gap > 0)
		{
			// 前面有人倒在地上，停下來等
			Want = FMath::Min(Want, FMath::Max(0.0, (Gap - Halt - Kind.Long / 2 - Ride.Speed * Follow) / 1.5));
		}
		// 汽車起步與煞車都比機車緩
		const double Before = Ride.Speed;
		const double Change = bAim && bStruck ? -1100.0 : FMath::Clamp((Want - Ride.Speed) * 1.5, Kind.bLean ? -500.0 : -450.0, Kind.bLean ? 250.0 : 160.0);
		Ride.Speed = FMath::Max(0.0, Ride.Speed + Change * Seconds * Fast);
		Ride.At = FMath::Fmod(Ride.At + Ride.Speed * Fast * Seconds, Length);
		// 前後輪各踩在行駛線上，車身朝向就跟著彎道走
		const FVector Rear(Sample(Ride.At - Kind.Base / 2)), Front(Sample(Ride.At + Kind.Base / 2)), Later(Sample(Ride.At + 400 + Kind.Base / 2)), Soon(Sample(Ride.At + 400 - Kind.Base / 2));
		const FRotator Along = (Front - Rear).Rotation();
		const double Turn = FMath::DegreesToRadians(FMath::FindDeltaAngleDegrees(Along.Yaw, (Later - Soon).Rotation().Yaw)) / 400;
		const double Lean = FMath::RadiansToDegrees(FMath::Atan(Ride.Speed * Ride.Speed * Turn / 981));
		FMath::CriticallyDampedSmoothing(Ride.Bank, Ride.BankRate, Kind.bLean ? FMath::Clamp(Lean, -18.0, 18.0) : FMath::Clamp(Lean * -0.12, -2.0, 2.0), 0.0, Seconds, 0.3);
		// 汽車煞車時車頭往下沉一點
		const double Pull = Seconds > 0 ? (Ride.Speed - Before) / Seconds / Fast : 0;
		FMath::CriticallyDampedSmoothing(Ride.Nod, Ride.NodRate, Kind.bLean ? 0.0 : FMath::Clamp(Pull / 300, -1.2, 0.8), 0.0, Seconds, 0.3);
		const FVector Rightward = FRotator(0, Along.Yaw, 0).RotateVector(FVector::RightVector);
		if (bAim && !bStruck)
		{
			// 越靠近越往主角的車道偏，車頭跟著轉過去
			// 以直線距離為準。彎道上只看前後距離的話，車子會從別處橫移過來
			const double Near = FMath::SmoothStep(500.0, 2600.0, FVector::Dist2D(Me, (Rear + Front) / 2));
			const double Goal = FMath::Lerp(FVector::DotProduct(Me - (Rear + Front) / 2, Rightward), Ride.Side, Near);
			const double Run = Ride.Speed * Seconds;
			AimYaw = FMath::FInterpTo(AimYaw, Run > 0.01 ? FMath::Clamp(FMath::RadiansToDegrees(FMath::Atan((Goal - AimSide) / Run)), -35.0, 35.0) : 0.0, Seconds, 8.0);
			AimSide = Goal;
			AimRise = (Me.Z - Sample(Here).Z) * (1 - Near);  // 兩個車道可能不一樣高。比的是主角旁邊的對向車道，不是來車腳下的，否則坡道的高低差會讓車子陷下去或浮起來
		}
		const FVector Place = (Rear + Front) / 2 + Rightward * (bAim ? AimSide : Ride.Side) + FVector(0, 0, bAim ? AimRise : 0);
		const bool bSeen = Shown(Place);
		if (Ride.Frame->IsVisible() != bSeen)
		{
			Ride.Frame->SetVisibility(bSeen, true);
		}
		const double Off = Left(Ride);
		Ride.Gap = bSeen ? Off : MAX_dbl;
		AimGap = bAim ? FVector::Dist2D(Place, Me) : AimGap;
		Meet = bSeen && Off > 0 ? FMath::Min(Meet, Off) : Meet;
		Shine(Ride, Off, bSeen, Seconds);
		// 原點在輪胎著地處。機車整台傾斜，汽車只有車身晃動，車輪留在路面上
		Ride.Frame->SetWorldLocationAndRotation(Place, FRotator(Along.Pitch, Along.Yaw + (bAim ? AimYaw : 0), Kind.bLean ? Ride.Bank : 0));
		Ride.Body->SetRelativeRotation(Kind.bLean ? FRotator::ZeroRotator : FRotator(Ride.Nod, 0, Ride.Bank));
		Ride.Spin += Ride.Speed * Seconds;
		const double Steer = FMath::Clamp(FMath::Atan(Kind.Base * Turn), -0.6, 0.6);
		for (int32 K = 0; K < Kind.Wheels.Num(); K++)
		{
			const FWheel& Wheel = Kind.Wheels[K];
			// 機車的前輪和車身、龍頭是一體的，只有汽車的前輪另外轉
			const FQuat Turned = FQuat(FVector::UpVector, Wheel.bSteer ? Steer : 0) * FQuat(FVector::RightVector, FMath::Fmod(Ride.Spin / Wheel.Radius, UE_DOUBLE_TWO_PI)) * FQuat(FVector::UpVector, Wheel.bFlip ? UE_DOUBLE_PI : 0);
			Ride.Wheels[K]->SetRelativeLocationAndRotation(Wheel.At, Turned);
		}
	}
}

bool ATirTraffic::Stranded(TFunctionRef<bool(double, double&)> Shift) const
{
	double There;
	return Rides.ContainsByPredicate([&](const FRide& Ride) { return Ride.At >= 0 && Ride.Gap > -Behind && Ride.Gap < Nearest && !Shift(Ride.At, There); });
}

void ATirTraffic::Reroute(const TArray<FVector4d>& Line, TFunctionRef<bool(double, double&)> Shift)
{
	for (FRide& Ride : Rides)
	{
		double There;
		if (Ride.At >= 0 && Shift(Ride.At, There))
		{
			Ride.At = There;
		}
		else
		{
			Ride.At = Ride.Room = -1;
			Ride.Gap = MAX_dbl;
			Ride.Frame->SetVisibility(false, true);
		}
	}
	Way = Line;
	Length = Step * Way.Num();
}

bool ATirTraffic::Scooter(TArray<TPair<UStaticMesh*, FTransform>>& Parts) const
{
	const FKind* Kind = Kinds.FindByPredicate([](const FKind& One) { return One.bLean; });
	if (!Kind)
	{
		return false;
	}
	Parts = {{Kind->Body, FTransform::Identity}};
	for (const FWheel& Wheel : Kind->Wheels)
	{
		Parts.Emplace(Wheel.Mesh, FTransform(FQuat(FVector::UpVector, Wheel.bFlip ? UE_DOUBLE_PI : 0), Wheel.At));
	}
	return true;
}

bool ATirTraffic::Grab(double Near, double Far, bool bCarOnly)
{
	int32 Best = INDEX_NONE;
	for (int32 K = 0; K < Rides.Num(); K++)
	{
		const FRide& Ride = Rides[K];
		if (Ride.At >= 0 && Ride.Gap > Near && Ride.Gap < Far && !(bCarOnly && Kinds[Ride.Kind].bLean) && (Best == INDEX_NONE || (Kinds[Rides[Best].Kind].bLean && !Kinds[Ride.Kind].bLean)))
		{
			Best = K;
		}
	}
	if (Best == INDEX_NONE)
	{
		return false;
	}
	Aim = Best;
	AimGap = Rides[Best].Gap;
	AimSide = Rides[Best].Side;
	AimYaw = AimRise = 0;
	bStruck = false;
	return true;
}

FVector ATirTraffic::AimedSize() const
{
	const FKind& Kind = Kinds[Rides[Aim].Kind];
	const FVector Size = Kind.Body->GetBoundingBox().GetSize();
	return FVector(Kind.Long, Kind.bLean ? 60 : FMath::Min(Size.Y, 185.0), Kind.bLean ? 130 : Kind.Body->GetBoundingBox().Max.Z);
}

bool ATirTraffic::Coming(double Range) const
{
	for (int32 K = 0; K < Rides.Num(); K++)
	{
		if (K != Aim && Rides[K].At >= 0 && Rides[K].Gap > 0 && Rides[K].Gap < Range && Rides[K].Speed > 100 && Rides[K].Frame->IsVisible())
		{
			return true;
		}
	}
	return false;
}

void ATirTraffic::Release()
{
	if (Aim != INDEX_NONE)
	{
		Rides[Aim].At = -1;
		Rides[Aim].Frame->SetVisibility(false, true);
	}
	Aim = INDEX_NONE;
	AimGap = MAX_dbl;
	bStruck = false;
}

void ATirTraffic::Empty(double Range)
{
	for (int32 K = 0; K < Rides.Num(); K++)
	{
		if (K != Aim && Rides[K].At >= 0 && FMath::Abs(Rides[K].Gap) < Range)
		{
			Rides[K].At = -1;
			Rides[K].Frame->SetVisibility(false, true);
		}
	}
}
