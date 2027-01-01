#include "TirRider.h"
#include "TirCrash.h"
#include "TirSpout.h"
#include "TirTraffic.h"
#include "TirWindow.h"
#include "TirSky.h"

#include "Camera/PlayerCameraManager.h"
#include "CineCameraComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Dom/JsonObject.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Engine/AssetManager.h"
#include "Engine/DirectionalLight.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/HitResult.h"
#include "Engine/LevelStreamingDynamic.h"
#include "Engine/SkyLight.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Shakes/CompositeCameraShakePattern.h"
#include "Shakes/PerlinNoiseCameraShakePattern.h"
#include "Shakes/DefaultCameraShakeBase.h"
#include "Engine/StreamableManager.h"
#include "Containers/Ticker.h"
#include "ContentStreaming.h"
#include "Engine/Texture2D.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/WorldSettings.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "HAL/PlatformNamedPipe.h"
#include "LandscapeComponent.h"
#include "LandscapeProxy.h"
#include "LandscapeSubsystem.h"
#include "LensComponent.h"
#include "HAL/PlatformMemory.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Models/BrownConradyDULensModel.h"
#include "Misc/App.h"
#include "IPlatformFilePak.h"
#include "Misc/CommandLine.h"
#include "Misc/CoreDelegates.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Parse.h"
#include "Misc/SecureHash.h"
#include "Misc/Paths.h"
#include "RenderTimer.h"
#include "PipelineStateCache.h"
#include "RHI.h"
#include "Serialization/JsonSerializer.h"
#include "Styling/CoreStyle.h"
#include "UnrealClient.h"
#include "UObject/ConstructorHelpers.h"
#include "Widgets/Images/SImage.h"
#include "Widgets/Layout/SBox.h"
#include "Widgets/Notifications/SProgressBar.h"
#include "Widgets/SBoxPanel.h"
#include "Widgets/SOverlay.h"
#include "Widgets/Text/STextBlock.h"

DEFINE_LOG_CATEGORY_STATIC(LogTir, Log, All);

namespace
{
constexpr double TileSize = 100000;
constexpr double LoadRange = 120000;    // 距離一格 1.2 km 內開始載入
constexpr double UnloadRange = 160000;  // 超過 1.6 km 才卸載，避免在邊界反覆進出
constexpr double LoadSight = 80000;     // 接下來 800 m 的路上看得到才載入
constexpr double KeepSight = 120000;    // 接下來 1.2 km 的路上都看不到就卸載。要比上一項長，才不會反覆進出
constexpr double Trail = 10000;         // 離開車後 100 m 才算看不到，低角度的陽光會把後方的影子投到前面
constexpr double StandRange = 1000000;  // 簡化地形看到 10 km
constexpr double FarRange = 2000000;    // 遠景看到 20 km
constexpr double FarSize = 500000;
constexpr double Gap = 20000;           // 與未載入路段至少保持 200 m
constexpr double Brake = 120;
constexpr double EyeHeight = 145;
constexpr double Pitch = 9;  // 車頭模型是以眼睛朝下 9 度的座標做的
constexpr double LookAhead = 500;
constexpr double ProbeStep = 200;
constexpr double GrowLimit = 90;     // 其他都好了，最多再等草木這麼久
constexpr double GrowRange = 15000;  // 這個距離內的地面都要先算出哪裡長草木
constexpr double SettleSeconds = 5;  // 出發前要連續這麼久沒有待載入的東西
constexpr double Together = 0.85;    // 攝影機掛在騎士胸前，跟著車身傾斜的比例。影片中車身在畫面裡幾乎不動，傾斜的是地平線
constexpr double WheelBase = 130;
/** 把錄影寫進具名管道。 */
class FPipeWriter : public FArchive
{
public:
	explicit FPipeWriter(const FString& Name)
	{
		SetIsSaving(true);
		if (!Pipe.Create(Name, false, false))
		{
			SetError();
		}
	}
	virtual void Serialize(void* Data, int64 Size) override
	{
		if (!IsError() && !Pipe.WriteBytes(int32(Size), Data))
		{
			SetError();
		}
	}
	virtual bool Close() override
	{
		Pipe.Destroy();
		return !IsError();
	}

private:
	FPlatformNamedPipe Pipe;
};

constexpr double SwaySpeed = 1100;   // 影片直線路段的估計車速 40 km/h
constexpr double RetrySeconds = 20;  // 一格這麼久還沒顯示就重新載入，正常不到 3 秒
constexpr double RetryLater = 60;    // 連續失敗後放慢重試
constexpr int32 MostTries = 3;       // 連續失敗這麼多次就先跳過這一格
constexpr double WarmLimit = 600;    // 首次啟動要編譯數千個著色程式，沒編完的模型不會顯示

/** 一個軸的晃動：慢晃與快晃各自的幅度（公分或度）與頻率。數值照 tools/Game/sway.csv 對準，幅度與速度的標準差都和實拍相同。 */
struct FAxis
{
	FPerlinNoiseShaker UPerlinNoiseCameraShakePattern::* Part;
	float Slow, SlowRate, Quick, QuickRate;
};

UCameraShakeBase* MakeShake(UObject* Owner, std::initializer_list<FAxis> Axes)
{
	UCameraShakeBase* Shake = NewObject<UDefaultCameraShakeBase>(Owner);
	auto* Both = Shake->ChangeRootShakePattern<UCompositeCameraShakePattern>();
	for (bool bQuick : {false, true})
	{
		auto* One = NewObject<UPerlinNoiseCameraShakePattern>(Both);
		One->Duration = 0;  // 不停止
		One->BlendInTime = One->BlendOutTime = 0;
		for (FPerlinNoiseShaker* Part : {&One->X, &One->Y, &One->Z, &One->Pitch, &One->Yaw, &One->Roll, &One->FOV})
		{
			Part->Amplitude = 0;
		}
		for (const FAxis& Axis : Axes)
		{
			(One->*Axis.Part).Amplitude = bQuick ? Axis.Quick : Axis.Slow;
			(One->*Axis.Part).Frequency = bQuick ? Axis.QuickRate : Axis.SlowRate;
		}
		Both->ChildPatterns.Add(One);
	}
	Shake->StartShake(nullptr, 1, ECameraShakePlaySpace::CameraLocal);
	return Shake;
}

double Away(const FBox2D& Area, const FVector& At)
{
	return FMath::Sqrt(Area.ComputeSquaredDistanceToPoint(FVector2D(At)));
}
}

ATirGameMode::ATirGameMode()
{
	DefaultPawnClass = ATirRider::StaticClass();
	HUDClass = nullptr;
}

ATirRider::ATirRider()
{
	PrimaryActorTick.bCanEverTick = true;
	Camera = CreateDefaultSubobject<UCineCameraComponent>(TEXT("Camera"));
	SetRootComponent(Camera);
	Camera->Filmback.SensorWidth = 36;  // 全片幅的寬度，焦距與光圈可直接用 35 mm 等效的數字
	Camera->Filmback.SensorHeight = 20.25f;
	Camera->LensSettings.MinFStop = 0.5f;
	Camera->LensSettings.MaxFStop = 64;
	Camera->SetConstraintAspectRatio(false);
	Camera->FocusSettings.FocusMethod = ECameraFocusMethod::Disable;
	Curve = CreateDefaultSubobject<ULensComponent>(TEXT("Curve"));
	Camera->SetFieldOfView(88);
	Camera->PostProcessSettings.bOverride_AutoExposureBias = true;
	Camera->PostProcessSettings.AutoExposureBias = -0.7f;
	Bike = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Bike"));
	Bike->SetupAttachment(Camera);
	Bike->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Bike->SetCastShadow(false);
	Bike->bReceivesDecals = false;  // 路面的水痕不會印在車上
	Arms = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Arms"));
	Arms->SetupAttachment(Bike);
	Arms->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Arms->SetCastShadow(false);
	Arms->bReceivesDecals = false;
	Body = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Body"));
	Body->SetupAttachment(Camera);
	Body->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Body->SetCastShadow(false);
	Body->bReceivesDecals = false;
	Needle = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Needle"));
	Glass = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Glass"));
	for (UStaticMeshComponent* Part : {Needle.Get(), Glass.Get()})
	{
		Part->SetupAttachment(Bike);  // 跟著車頭一起擺動
		Part->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		Part->SetCastShadow(false);
		Part->bReceivesDecals = false;
	}
	Needle->SetRelativeLocation(DialAt);
	static ConstructorHelpers::FObjectFinder<UTexture2D> Dirt(TEXT("/Engine/MapTemplates/T_ScreenDirt02_w.T_ScreenDirt02_w"));  // 在這裡引用才會一起打包
	Style.Dust = Dirt.Object;
}

/** 引擎的鏡頭：Lens Component 負責彎曲。景深與 Petzval 散景負責人決定先不用，保留參數。Corner 為彎曲前畫面左右邊緣的正切。 */
void ATirRider::UseEngineLens(double Corner, float Bend)
{
	// 中央不放大時的視角，四周由 Lens Component 自動多畫一圈
	const double Half = Corner * (1 - Bend);
	Camera->SetFieldOfView(FMath::RadiansToDegrees(2 * FMath::Atan(Half)));
	if (Bend > 0)
	{
		Curve->SetLensModel(UBrownConradyDULensModel::StaticClass());
		FLensDistortionState State = Curve->GetDistortionState();
		// 原式為 out * (1 - Bend + Bend * r2)，r2 在四角為 1；這個鏡頭模型為 out * (1 + K1 * r2)，r 是角度的正切
		State.DistortionInfo.Parameters[0] = Bend / (1 - Bend) / (Half * Half * (1 + FMath::Square(9.0 / 16)));
		State.FocalLengthInfo.FxFy = FVector2D(1, 16.0 / 9) / (2 * Half);
		Curve->SetDistortionSource(EDistortionSource::Manual);
		Curve->SetFIZEvaluationMode(EFIZEvaluationMode::DoNotEvaluate);
		Curve->SetApplyNodalOffsetOnTick(false);
		Curve->SetDistortionState(State);
		// 預設的做法只支援 TSR 或攝影機演員，這裡改用後製材質。元件沒有提供設定的函式
		if (FProperty* Drawing = FindFProperty<FProperty>(ULensComponent::StaticClass(), TEXT("DistortionRenderingMode")))
		{
			*Drawing->ContainerPtrToValuePtr<EDistortionRenderingMode>(Curve) = EDistortionRenderingMode::PostProcessMaterial;
		}
		Curve->SetApplyDistortion(true);
	}
	float Swirl = 0, Focus = 8, Stop = 1.4f;  // 散景旋轉的強度（0 為連景深一起關閉）、對焦距離（公尺）、光圈
	FParse::Value(FCommandLine::Get(), TEXT("TirPetzval="), Swirl);
	FParse::Value(FCommandLine::Get(), TEXT("TirFocus="), Focus);
	FParse::Value(FCommandLine::Get(), TEXT("TirStop="), Stop);
	if (Swirl != 0)
	{
		Camera->FocusSettings.FocusMethod = ECameraFocusMethod::Manual;
		Camera->FocusSettings.ManualFocusDistance = Focus * 100;
		Camera->SetCurrentAperture(Stop);
		// 比對焦處近的不模糊，車頭、儀表與近處路面保持清楚
		if (IConsoleVariable* Near = IConsoleManager::Get().FindConsoleVariable(TEXT("r.DOF.Kernel.MaxForegroundRadius")))
		{
			Near->Set(0.0f, ECVF_SetByCode);
		}
		FPostProcessSettings& Post = Camera->PostProcessSettings;
		Post.bOverride_DepthOfFieldPetzvalBokeh = Post.bOverride_DepthOfFieldPetzvalBokehFalloff = true;
		Post.bOverride_DepthOfFieldPetzvalExclusionBoxExtents = Post.bOverride_DepthOfFieldPetzvalExclusionBoxRadius = true;
		Post.DepthOfFieldPetzvalBokeh = Swirl;
		Post.DepthOfFieldPetzvalBokehFalloff = 1;
		Post.DepthOfFieldPetzvalExclusionBoxExtents = FVector2f(0.3f, 0.3f);
		Post.DepthOfFieldPetzvalExclusionBoxRadius = 1;
	}
}

bool ATirRider::LoadRide()
{
	const FString Folder = FPaths::ProjectContentDir() / TEXT("Ride");
	FString Text;
	TSharedPtr<FJsonObject> Plan;
	if (!FFileHelper::LoadFileToString(Text, *(Folder / TEXT("plan.json"))) ||
		!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Plan) || !Plan)
	{
		return false;
	}
	const TSharedPtr<FJsonObject> Rides = Plan->GetObjectField(TEXT("rides"));
	FParse::Value(FCommandLine::Get(), TEXT("TirWay="), Way);
	if (!Rides->HasField(Way))
	{
		Way = FString(*Rides->Values.CreateConstIterator()->Key);  // 只有來回一圈的短程版
	}
	TirRoute::Load(Plan, Folder, Way, Routes);
	if (Routes[0].Ride.IsEmpty() || Routes[0].Ride.Num() != int32(Rides->GetObjectField(Way)->GetNumberField(TEXT("samples"))))
	{
		return false;
	}
	Ride = Routes[0].Ride;
	Step = Plan->GetNumberField(TEXT("step_cm"));
	const TArray<TSharedPtr<FJsonValue>>* Base = nullptr;
	if (Plan->TryGetArrayField(TEXT("base_enh"), Base) && Base->Num() >= 2)
	{
		Sound.Locate((*Base)[0]->AsNumber(), (*Base)[1]->AsNumber());
	}
	Length = Step * Ride.Num();
	for (const FTirRoute& Any : Routes)
	{
		for (const FVector4d& One : Any.Ride)
		{
			Top = FMath::Max(Top, One.W);
		}
	}

	auto Add = [&](const FString& Name, const FVector2D& Low, double Size, double Range)
	{
		FScenery& Item = Scenery.AddDefaulted_GetRef();
		Item.Mesh = FSoftObjectPath(FString::Printf(TEXT("/Game/Map/Mesh/%s.%s"), *Name, *Name));
		Item.At = FVector(Low, 0);
		Item.Area = FBox2D(Low, Low + FVector2D(Size, Size));
		Item.Range = Range;
		return Scenery.Num() - 1;
	};
	const TArray<TSharedPtr<FJsonValue>>* Pivot = nullptr;
	FSeat Scooter;
	Scooter.Name = TEXT("機車");
	Scooter.Mesh = TEXT("bike");
	if (Plan->TryGetArrayField(TEXT("dial_cm"), Pivot) && Pivot->Num() >= 6)  // 換過車頭時，指針的軸心、方向，與每公里轉幾度
	{
		auto At = [Pivot](int32 I) { return FVector((*Pivot)[I]->AsNumber(), (*Pivot)[I + 1]->AsNumber(), (*Pivot)[I + 2]->AsNumber()); };
		DialAt = At(0);
		DialOut = At(3).GetSafeNormal();
		DialTurn = Pivot->Num() > 6 ? (*Pivot)[6]->AsNumber() : DialTurn;
		Needle->SetRelativeLocation(DialAt);
	}
	if (Plan->TryGetArrayField(TEXT("steer_cm"), Pivot) && Pivot->Num() == 6)
	{
		auto At = [Pivot](int32 I) { return FVector((*Pivot)[I]->AsNumber(), (*Pivot)[I + 1]->AsNumber(), (*Pivot)[I + 2]->AsNumber()); };
		StemAt = At(0);
		StemUp = At(3).GetSafeNormal();
	}
	if (Plan->TryGetArrayField(TEXT("traffic"), Pivot))
	{
		Vehicles = *Pivot;
	}
	if (Plan->TryGetArrayField(TEXT("glass_cm"), Pivot) && Pivot->Num() == 10)
	{
		TArray<double>& One = Scooter.Glass.AddDefaulted_GetRef();
		for (const TSharedPtr<FJsonValue>& Value : *Pivot)
		{
			One.Add(Value->AsNumber());
		}
	}
	Scooter.DialAt = DialAt;
	Scooter.DialOut = DialOut;
	Scooter.DialTurn = DialTurn;
	Scooter.StemAt = StemAt;
	Scooter.StemUp = StemUp;
	Seats = {Scooter};
	if (Plan->TryGetArrayField(TEXT("seats"), Pivot))
	{
		for (const TSharedPtr<FJsonValue>& Value : *Pivot)
		{
			const TSharedPtr<FJsonObject> Item = Value->AsObject();
			auto Read = [&Item](const TCHAR* Name) { TArray<double> Out; for (const TSharedPtr<FJsonValue>& X : Item->GetArrayField(Name)) { Out.Add(X->AsNumber()); } return Out; };
			FSeat& One = Seats.AddDefaulted_GetRef();
			One.Name = Item->GetStringField(TEXT("name"));
			One.Mesh = Item->GetStringField(TEXT("mesh"));
			One.bCar = Item->GetBoolField(TEXT("car"));
			const TArray<double> Eye = Read(TEXT("eye_cm")), Face = Read(TEXT("dial_cm")), Turned = Read(TEXT("steer_cm")), Lamp = Read(TEXT("lamp_cm"));
			One.Side = Eye[0];
			One.Height = Eye[1];
			One.DialAt = FVector(Face[0], Face[1], Face[2]);
			One.DialOut = FVector(Face[3], Face[4], Face[5]).GetSafeNormal();
			One.DialTurn = Face[6];
			One.StemAt = FVector(Turned[0], Turned[1], Turned[2]);
			One.StemUp = FVector(Turned[3], Turned[4], Turned[5]).GetSafeNormal();
			One.LampAt = FVector(Lamp[0], 0, Lamp[1]);
			for (const TSharedPtr<FJsonValue>& Mirror : Item->GetArrayField(TEXT("mirrors_cm")))
			{
				TArray<double>& Row = One.Glass.AddDefaulted_GetRef();
				for (const TSharedPtr<FJsonValue>& X : Mirror->AsArray())
				{
					Row.Add(X->AsNumber());
				}
			}
		}
	}
	for (const TSharedPtr<FJsonValue>& Value : Plan->GetArrayField(TEXT("tiles")))
	{
		const TSharedPtr<FJsonObject> Item = Value->AsObject();
		const FVector2D Low(Item->GetNumberField(TEXT("x_cm")), Item->GetNumberField(TEXT("y_cm")));
		const FString Name = Item->GetStringField(TEXT("tile"));
		FTile& Tile = Tiles.AddDefaulted_GetRef();
		Tile.Name = FName(Name);
		Tile.Area = FBox2D(Low, Low + FVector2D(TileSize, TileSize));
		Tile.Stand = Add(TEXT("near_") + Name, Low, TileSize, StandRange);
		Grid.Add(FIntPoint(FMath::RoundToInt(Low.X / TileSize), FMath::RoundToInt(Low.Y / TileSize)), Tiles.Num() - 1);
	}
	for (const TSharedPtr<FJsonValue>& Value : Plan->GetArrayField(TEXT("far")))
	{
		const TSharedPtr<FJsonObject> Item = Value->AsObject();
		Add(Item->GetStringField(TEXT("mesh")), FVector2D(Item->GetNumberField(TEXT("x_cm")), Item->GetNumberField(TEXT("y_cm"))), FarSize, FarRange);
	}
	return Tiles.Num() > 0;
}

FVector4d ATirRider::Sample(double At) const
{
	return TirRoute::Sample(Ride, Step, At);
}

FVector ATirRider::Along(double At) const
{
	return (FVector(Sample(At + LookAhead)) - FVector(Sample(At - 100))).GetSafeNormal();
}

const ATirRider::FTile* ATirRider::TileAt(double At) const
{
	const FVector4d P = Sample(At);
	const int32* Index = Grid.Find(FIntPoint(FMath::FloorToInt(P.X / TileSize), FMath::FloorToInt(P.Y / TileSize)));
	return Index ? &Tiles[*Index] : nullptr;
}

double ATirRider::Clear(const TArray<FVector4d>& Line, double From, double Need) const
{
	for (double Ahead = 0; Ahead < Need; Ahead += 500)
	{
		const FVector4d P = TirRoute::Sample(Line, Step, From + Ahead);
		const int32* Index = Grid.Find(FIntPoint(FMath::FloorToInt(P.X / TileSize), FMath::FloorToInt(P.Y / TileSize)));
		if (!Index || !Tiles[*Index].bShown)
		{
			return Ahead;
		}
	}
	return Need;
}

/** 前方連續已載入的路程，最多查到 Need。 */
double ATirRider::Clear(double Need) const
{
	for (double Ahead = 0; Ahead < Need; Ahead += 500)  // 斜切過格角的路段可能很短
	{
		const FTile* Tile = TileAt(Distance + Ahead);
		if (!Tile || !Tile->bShown)
		{
			return Ahead;
		}
	}
	return Need;
}

void ATirRider::BeginPlay()
{
	Super::BeginPlay();
	if (!LoadRide())
	{
		UE_LOG(LogTir, Error, TEXT("找不到騎乘資料"));
		SetActorTickEnabled(false);
		FPlatformMisc::RequestExitWithStatus(false, 3);
		return;
	}
	for (const FSeat& One : Seats)
	{
		for (const FString& Part : SeatParts(One))
		{
			SeatMeshes.Add(LoadObject<UStaticMesh>(nullptr, *FString::Printf(TEXT("/Game/Map/Mesh/%s.%s"), *Part, *Part), nullptr, LOAD_NoWarn | LOAD_Quiet));
		}
	}
	CabinLamp = NewObject<UPointLightComponent>(this);
	CabinLamp->SetMobility(EComponentMobility::Movable);
	CabinLamp->SetupAttachment(Body);
	CabinLamp->IntensityUnits = ELightUnits::Candelas;
	CabinLamp->SetSourceRadius(8);
	CabinLamp->SetCastShadows(false);
	CabinLamp->SetVisibility(false);
	CabinLamp->RegisterComponent();
	AddInstanceComponent(CabinLamp);
	Board(0);
	const TCHAR* Command = FCommandLine::Get();
	FParse::Value(Command, TEXT("TirSway="), SwayScale);
	FParse::Value(Command, TEXT("TirLower="), Lower);
	FParse::Value(Command, TEXT("TirForth="), Forth);
	FParse::Value(Command, TEXT("TirTilt="), Tilt);
	FParse::Value(Command, TEXT("TirAside="), Aside);
	FString Off;
	if (FParse::Value(Command, TEXT("TirView="), Off, false))
	{
		TArray<FString> Words;
		Off.ParseIntoArray(Words, TEXT(","));
		for (const FString& Word : Words)
		{
			Aloof.Add(FCString::Atod(*Word));
		}
		Aloof.SetNumZeroed(5);
	}
	int32 Oncoming = 5;  // 同時在前方的對向來車，0 為關閉
	FParse::Value(Command, TEXT("TirTraffic="), Oncoming);
	// 另一個方向的行駛線就是對向車道，彎道的車速也算好了
	if (Oncoming > 0 && Routes[0].Other.Num())
	{
		TArray<FVector4d> Line = Routes[0].Other;
		Traffic = GetWorld()->SpawnActor<ATirTraffic>();
		const int32 Kinds = Traffic ? Traffic->Open(Vehicles, MoveTemp(Line), Step, FMath::Min(Oncoming, 30)) : 0;
		if (Traffic && Kinds == 0)
		{
			Traffic->Destroy();
			Traffic = nullptr;
		}
		UE_LOG(LogTir, Display, TEXT("TIR traffic=%d kinds=%d"), Traffic ? Oncoming : 0, Kinds);
		if (Traffic)
		{
			FActorSpawnParameters Mine;
			Mine.Owner = this;  // 引擎依這一項判斷是不是自己的身體
			Crash = GetWorld()->SpawnActor<ATirCrash>(Mine);
			if (Crash && !Crash->Open(*Traffic))
			{
				Crash->Destroy();
				Crash = nullptr;
			}
		}
		FParse::Value(Command, TEXT("TirCrashEvery="), CrashEvery);
		UE_LOG(LogTir, Display, TEXT("TIR crash=%d every_min=%.0f"), Crash != nullptr, CrashEvery);
	}
	Usual = Traffic ? Traffic->Crowd() : 0;
	// 鏡頭效果都可以單獨調整，0 為關閉
	float Curved = 0;  // 之後由引擎彎曲的程度，邊緣失焦要先換算位置
	float Move = 0.5f, Bend = 0.4f, Soft = 0, Fade = 5, Sharp = 10;  // 自寫的動態模糊從 Fade 公尺起變清楚，到 Sharp 公尺完全清楚
	FParse::Value(Command, TEXT("TirBlur="), Move);
	FParse::Value(Command, TEXT("TirBend="), Bend);
	FParse::Value(Command, TEXT("TirSoft="), Soft);
	FParse::Value(Command, TEXT("TirFade="), Fade);
	FParse::Value(Command, TEXT("TirSharp="), Sharp);
	Bend = FMath::Clamp(Bend, 0.0f, 0.4f);
	int32 bEngineBlur = 1;
	FParse::Value(Command, TEXT("TirEngineBlur="), bEngineBlur);
	if (bEngineBlur)
	{
		// 引擎內建的動態模糊，不分遠近。模糊量與上限和自己寫的相同
		FPostProcessSettings& Post = Camera->PostProcessSettings;
		Post.bOverride_MotionBlurAmount = Post.bOverride_MotionBlurMax = Post.bOverride_MotionBlurTargetFPS = Post.bOverride_MotionBlurPerObjectSize = true;
		Post.MotionBlurAmount = Move;
		Post.MotionBlurMax = 3;
		Post.MotionBlurTargetFPS = 30;
		Post.MotionBlurPerObjectSize = 0;
		Move = 0;
	}
	int32 bEngineLens = 1;
	FParse::Value(Command, TEXT("TirEngineLens="), bEngineLens);
	// 彎曲會放大中央，視角跟著加寬，中央的景物大小才大致不變
	double Corner = FMath::Tan(FMath::DegreesToRadians(44.0)) / (1 - 0.75 * Bend);
	float Focal = 11;  // 35 mm 等效焦距，與負責人實拍的鏡頭相同。0 為先前的視角（約 14 mm）
	FParse::Value(Command, TEXT("TirFocal="), Focal);
	if (Focal > 0)
	{
		// 以彎曲之後畫面左右看得到的範圍為準。左右邊緣的 r2 為 256 / 337
		Corner = 18 / FMath::Clamp(Focal, 10.0f, 200.0f) / (1 - Bend + Bend * 256 / 337);
	}
	if (bEngineLens)
	{
		UseEngineLens(Corner, Bend);
		Curved = Bend;
		Bend = 0;
	}
	else
	{
		Camera->SetFieldOfView(FMath::RadiansToDegrees(2 * FMath::Atan(Corner)));
	}
	UE_LOG(LogTir, Display, TEXT("TIR engine_blur=%d engine_lens=%d"), bEngineBlur, bEngineLens);
	if (UMaterialInterface* Glassy = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/M_Lens.M_Lens")))
	{
		Lens = UMaterialInstanceDynamic::Create(Glassy, this);
		Lens->SetScalarParameterValue(TEXT("Move"), Move);
		Lens->SetScalarParameterValue(TEXT("Fade"), Fade * 100);
		Lens->SetScalarParameterValue(TEXT("Sharp"), Sharp * 100);
		Lens->SetScalarParameterValue(TEXT("Bend"), Bend);
		Lens->SetScalarParameterValue(TEXT("Soft"), Soft);
		Lens->SetScalarParameterValue(TEXT("Curved"), Curved);
		Camera->PostProcessSettings.AddBlendable(Lens, 1);
	}
	else
	{
		UE_LOG(LogTir, Warning, TEXT("TIR 沒有鏡頭材質"));
	}
	// DLAA 取代 TSR。沒有外掛、不是 RTX 顯示卡或 -TirDlaa=0 時，維持 TSR
	FParse::Value(Command, TEXT("TirDlaa="), bDlaa);
	IConsoleVariable* Dlss = IConsoleManager::Get().FindConsoleVariable(TEXT("r.NGX.DLSS.Enable"));
	bDlaa = bDlaa && Dlss;
	if (Dlss)
	{
		Dlss->Set(bDlaa, ECVF_SetByCode);
	}
	UE_LOG(LogTir, Display, TEXT("TIR dlaa=%d"), bDlaa);
	int32 bLumen = 1;
	FParse::Value(Command, TEXT("TirLumen="), bLumen);
	if (bLumen)
	{
		// 有間接光之後，不再需要用加強的天光補陰影
		Camera->PostProcessSettings.bOverride_DynamicGlobalIlluminationMethod = true;
		Camera->PostProcessSettings.DynamicGlobalIlluminationMethod = EDynamicGlobalIlluminationMethod::Lumen;
		float Ambient = 1.4f;
		FParse::Value(Command, TEXT("TirAmbient="), Ambient);
		for (ASkyLight* Glowing : TActorRange<ASkyLight>(GetWorld()))
		{
			Glowing->GetLightComponent()->SetIntensity(Ambient);
		}
	}
	GripShake = MakeShake(this, {{&UPerlinNoiseCameraShakePattern::X, 1.79f, 2.02f, 0.87f, 6.19f}, {&UPerlinNoiseCameraShakePattern::Y, 1.58f, 0.87f, 0.69f, 2.65f},
		{&UPerlinNoiseCameraShakePattern::Z, 1.35f, 1.94f, 0.53f, 5.93f}, {&UPerlinNoiseCameraShakePattern::Roll, 2.22f, 0.99f, 0.58f, 3.02f}});
	LookShake = MakeShake(this, {{&UPerlinNoiseCameraShakePattern::Yaw, 1.77f, 0.46f, 1.20f, 1.40f}, {&UPerlinNoiseCameraShakePattern::Pitch, 1.37f, 0.53f, 0.69f, 1.61f},
		{&UPerlinNoiseCameraShakePattern::Roll, 0.66f, 0.63f, 0.38f, 1.92f}});
	FParse::Value(Command, TEXT("TirSpout="), bSpout);
	FParse::Value(Command, TEXT("TirState="), StateFile);
	FParse::Value(Command, TEXT("TirPhone="), Phone, false);  // 名稱之間有逗號，不能在逗號停下
	FParse::Value(Command, TEXT("TirPhoneFlip="), PhoneFlip);
	Phone = Phone == TEXT("0") ? FString() : Phone;
#if !UE_BUILD_SHIPPING
	FParse::Value(Command, TEXT("TirBreak="), BreakTile);
	FParse::Value(Command, TEXT("TirBreakTimes="), BreakTimes);
#endif
	if (bSpout)
	{
		TirSpout::Start();
	}
	double Start = 0;
	FParse::Value(Command, TEXT("TirStart="), Start);
	FParse::Value(Command, TEXT("TirFast="), Fast);
	FParse::Value(Command, TEXT("TirMeters="), Limit);
	FParse::Value(Command, TEXT("TirLog="), LogFolder);
	float Rate = 30;
	FParse::Value(Command, TEXT("TirFps="), Rate);
	GEngine->SetMaxFPS(Rate);  // 使用者設定會蓋掉設定檔的值
	Distance = FMath::Fmod(FMath::Fmod(Start * 100, Length) + Length, Length);
	Limit *= 100;
	UpdateFolder = FPaths::ConvertRelativePathToFull(FPaths::ProjectDir() / TEXT("../更新"));
	FParse::Value(Command, TEXT("TirUpdate="), UpdateFolder);
	FParse::Value(Command, TEXT("TirLow="), FTirBeam::LowPower);
	FParse::Value(Command, TEXT("TirHigh="), FTirBeam::HighPower);
	FParse::Value(Command, TEXT("TirPost="), PostPower);
	FParse::Value(Command, TEXT("TirFlood="), FloodPower);
	FParse::Value(Command, TEXT("TirCabin="), CabinPower);
	FParse::Value(Command, TEXT("TirDash="), DashPower);
	FParse::Bool(Command, TEXT("TirOwnShadow="), bOwnShadow);
	Sky = GetWorld()->SpawnActor<ATirSky>();
	Sky->Open(UpdateFolder);
	Style.Sunset(Sky->Light(), Sky->Height);
	Beam.Make(this, GetRootComponent());
	Headlight(0);
	Renew();
	Style.Open(Camera);
	Style.Read(UpdateFolder, true);
	ReadSeat();
	ReadRoad(true);
	ReadRoute(true);
	TArray<FString> Cars;
	for (const FSeat& One : Seats)
	{
		Cars.Add(One.Name);
	}
	TArray<FString> Names;
	for (const FTirRoute& One : Routes)
	{
		Names.Add(One.Name);
	}
	Panel.Open(UpdateFolder, Cars, Names, Usual, [this] { NextUpdate = 0; });
	Lines = TEXT("seconds,m,speed_kmh,frame_ms,game_ms,render_ms,gpu_ms,levels,ram_mib,held_s\n");
	Place();
	Loading(0, TEXT("正在載入地圖"));
	FString Raw;
	FParse::Value(Command, TEXT("TirEvery="), Every);
	FParse::Value(Command, TEXT("TirShrink="), Shrink);
	if (FParse::Value(Command, TEXT("TirVideo="), Raw))
	{
		// 錄影用固定步長，讀回畫面再慢也不影響影片的速度
		FApp::SetUseFixedTimeStep(true);
		FApp::SetFixedDeltaTime(1.0 / 30.0);
		if (Raw.StartsWith(TEXT("\\\\.\\pipe\\")))
		{
			// 長影片直接交給外面的程式壓縮，不寫未壓縮的檔案（1080p 每分鐘 15 GB）
			Video = MakeUnique<FPipeWriter>(Raw);
		}
		else
		{
			Video.Reset(IFileManager::Get().CreateFileWriter(*Raw));
		}
		Shot = UGameViewportClient::OnScreenshotCaptured().AddUObject(this, &ATirRider::Capture);
	}
	Sound.Load(Routes[0].SoundFile);
	Began = Previous = Opened = Settled = Bare = FPlatformTime::Seconds();
	UE_LOG(LogTir, Display, TEXT("TIR start way=%s tiles=%d samples=%d length_m=%.1f"), *Way, Tiles.Num(), Ride.Num(), Length / 100);
}

void ATirRider::EndPlay(const EEndPlayReason::Type Reason)
{
	UGameViewportClient::OnScreenshotCaptured().Remove(Shot);
	if (Screen && GetWorld()->GetGameViewport())
	{
		GetWorld()->GetGameViewport()->RemoveViewportWidgetContent(Screen.ToSharedRef());
	}
	Screen.Reset();
	if (Reason == EEndPlayReason::Quit)
	{
		Report(TEXT("closed"));  // 使用者自己關閉，看守程式不再重開
	}
	Panel.Close();
	TirWindow::Stop();
	TirSpout::Blind();
	TirSpout::Stop();
	Super::EndPlay(Reason);
}

/** 全自動騎乘不需要滑鼠。不鎖定、不隱藏，讓使用者照常操作其他視窗。 */
void ATirRider::PossessedBy(AController* NewController)
{
	Super::PossessedBy(NewController);
	APlayerController* Player = Cast<APlayerController>(NewController);
	UGameViewportClient* Viewport = GetWorld()->GetGameViewport();
	if (Player && Viewport)
	{
		Player->SetShowMouseCursor(true);
		Player->SetInputMode(FInputModeGameAndUI().SetLockMouseToViewportBehavior(EMouseLockMode::DoNotLock).SetHideCursorDuringCapture(false));
		Viewport->SetMouseCaptureMode(EMouseCaptureMode::NoCapture);
	}
}

/** 啟動時的黑底載入條。進度只會前進，不會倒退。 */
void ATirRider::Loading(double Goal, const FString& Text)
{
	Done = FMath::Max(Done, FMath::Clamp(Goal, 0.0, 1.0));
	Doing = FText::FromString(Text);
	UGameViewportClient* Viewport = GetWorld()->GetGameViewport();
	if (Screen || !Viewport)
	{
		return;
	}
	Screen = SNew(SOverlay)
		+ SOverlay::Slot()[SNew(SImage).Image(FCoreStyle::Get().GetBrush("GenericWhiteBox")).ColorAndOpacity(FLinearColor(0.008f, 0.012f, 0.016f))]
		+ SOverlay::Slot().HAlign(HAlign_Center).VAlign(VAlign_Center)
		[
			SNew(SBox).WidthOverride(560)
			[
				SNew(SVerticalBox)
				+ SVerticalBox::Slot().AutoHeight().HAlign(HAlign_Center).Padding(0, 0, 0, 28)
				[
					SNew(STextBlock).Font(FCoreStyle::GetDefaultFontStyle("Regular", 26)).Text(INVTEXT("無限環島"))
				]
				+ SVerticalBox::Slot().AutoHeight()
				[
					SNew(SBox).HeightOverride(10)
					[
						SNew(SProgressBar).Percent_Lambda([this] { return TOptional<float>(Done); }).FillColorAndOpacity(FLinearColor(0.05f, 0.6f, 0.5f))
					]
				]
				+ SVerticalBox::Slot().AutoHeight().HAlign(HAlign_Center).Padding(0, 14, 0, 0)
				[
					SNew(STextBlock).Font(FCoreStyle::GetDefaultFontStyle("Regular", 14)).Text_Lambda([this] { return Doing; })
				]
				+ SVerticalBox::Slot().AutoHeight().HAlign(HAlign_Center).Padding(0, 8, 0, 0)
				[
					SNew(STextBlock).Font(FCoreStyle::GetDefaultFontStyle("Regular", 11)).ColorAndOpacity(FLinearColor(0.35f, 0.35f, 0.35f)).Text(INVTEXT("更新遊戲後第一次啟動會比較久"))
				]
				+ SVerticalBox::Slot().AutoHeight().HAlign(HAlign_Center).Padding(0, 8, 0, 0)
				[
					SNew(STextBlock).Font(FCoreStyle::GetDefaultFontStyle("Regular", 11)).ColorAndOpacity(FLinearColor(0.35f, 0.35f, 0.35f)).Text(INVTEXT("地圖資料 © OpenStreetMap contributors"))
				]
				+ SVerticalBox::Slot().AutoHeight().HAlign(HAlign_Center).Padding(0, 8, 0, 0)
				[
					SNew(STextBlock).Font(FCoreStyle::GetDefaultFontStyle("Regular", 11)).ColorAndOpacity(FLinearColor(0.35f, 0.35f, 0.35f)).Text(bDlaa ? INVTEXT("使用 NVIDIA DLSS 技術") : FText::GetEmpty())
				]
			]
		];
	Viewport->AddViewportWidgetContent(Screen.ToSharedRef(), 100);
}

/** 騎士先轉龍頭，前輪改變方向，車身再依前輪的角度與車速傾斜。直線上的晃動取自實拍影片。 */
void ATirRider::Lean(double Speed, double Seconds)
{
	const double Ahead = Distance + 350 + Speed * 0.35;  // 車身朝向約看前方 2.5 m，龍頭要比它更早
	const double Reach = 400;
	const FVector A(Sample(Ahead - Reach)), B(Sample(Ahead)), C(Sample(Ahead + Reach));
	const double Turn = FMath::FindDeltaAngleRadians(FMath::Atan2(B.Y - A.Y, B.X - A.X), FMath::Atan2(C.Y - B.Y, C.X - B.X)) / Reach;
	const double Wheel = FMath::Clamp(FMath::RadiansToDegrees(FMath::Atan(WheelBase * Turn)), -25.0, 25.0);
	FMath::CriticallyDampedSmoothing(Steer, SteerRate, Wheel * SwayScale + Wobble, 0.0, Seconds, 0.12);
	const bool bCar = Seats[Seat].bCar;
	const double Goal = bCar ? 0 : FMath::RadiansToDegrees(FMath::Atan(Speed * Speed * FMath::Tan(FMath::DegreesToRadians(Steer)) / WheelBase / 981));
	FMath::CriticallyDampedSmoothing(Bank, BankRate, FMath::Clamp(Goal, -16.0, 16.0), 0.0, Seconds, 0.3);
	const float Size = SwayScale * FMath::Clamp(Speed / SwaySpeed, 0.0, 1.2) * (bCar ? 0.35f : 1.0f);  // 汽車比機車穩
	Grip = FMinimalViewInfo();
	Look = FMinimalViewInfo();
	GripShake->UpdateAndApplyCameraShake(Seconds, Size, Grip);
	LookShake->UpdateAndApplyCameraShake(Seconds, Size, Look);
	if (bCar)
	{
		// 車身跟著路走，視線在車內稍微晃動。方向盤轉得比前輪多
		CarView = FRotator(Look.Rotation.Pitch - 6, Look.Rotation.Yaw + 4 + Aside, Look.Rotation.Roll).Quaternion();
		const FQuat Back = CarView.Inverse();
		const FTransform Cabin(Back, Back.RotateVector(Grip.Location * 0.3));
		const FQuat Turned(StemUp, FMath::DegreesToRadians(FMath::Clamp(Steer * 6, -75.0, 75.0)));
		Bike->SetRelativeTransform(FTransform(Turned, StemAt - Turned.RotateVector(StemAt)) * Cabin);
		Body->SetRelativeTransform(Cabin);
		return;
	}
	// 攝影機往前往下，看起來就是車頭往後往上
	const FVector Shifted = FRotator(Pitch, 0, 0).RotateVector(FVector(-Forth, 0, Lower));
	const FTransform Raised(FRotator(-Tilt, 0, 0));  // 攝影機抬高，看起來就是車頭往下
	// 整台車一起晃動與傾斜，龍頭只能繞著車身上的轉向柱轉，兩者才不會分開
	const FRotator Leaned(0, 0, Grip.Rotation.Roll + (1 - Together) * Bank);
	const FTransform Whole = FTransform(Leaned, Shifted + StemAt + Grip.Location - Leaned.RotateVector(StemAt)) * Raised;
	// 彎度小時轉不到 1 度，畫面上看不出來，所以小角度放大到約 2 倍，急彎維持實際角度
	const FQuat Turned(StemUp, FMath::DegreesToRadians(Steer * (1 + FMath::Exp(-FMath::Abs(Steer) / 3))));
	Bike->SetRelativeTransform(FTransform(Turned, StemAt - Turned.RotateVector(StemAt)) * Whole);
	Body->SetRelativeTransform(Whole);
}

/** OBS 送來手機畫面時貼在後照鏡上，沒有時只是銀灰色的鏡面。遊戲不畫車後方。 */
void ATirRider::Mirrors()
{
	UTextureRenderTarget2D* Picture = Shines.Num() ? TirSpout::Look(Phone) : nullptr;
	for (int32 K = 0; Picture && K < Shines.Num(); K++)
	{
		Shines[K]->SetTextureParameterValue(TEXT("Phone"), Picture);
		Shines[K]->SetVectorParameterValue(TEXT("Frame"), FLinearColor(ShineWide[K], float(Picture->SizeX) / Picture->SizeY, PhoneFlip ? -1 : 1));
	}
	if (bPhone != (Picture != nullptr))
	{
		bPhone = Picture != nullptr;
		for (int32 K = 0; !bPhone && K < Shines.Num(); K++)
		{
			Shines[K]->SetVectorParameterValue(TEXT("Frame"), FLinearColor(0, 1, 1));
		}
		UE_LOG(LogTir, Display, TEXT("TIR mirrors show %s"), bPhone ? TEXT("phone") : TEXT("nothing"));
	}
}

/** 一台車的五個零件：會轉的龍頭或方向盤、指針、鏡面、雙手、車身。 */
TArray<FString> ATirRider::SeatParts(const FSeat& One) const
{
	return {One.bCar ? One.Mesh + TEXT("_wheel") : One.Mesh, One.Mesh + TEXT("_needle"), One.Mesh + TEXT("_glass"), One.Mesh + TEXT("_arms"), One.bCar ? One.Mesh : One.Mesh + TEXT("_body")};
}

/** 換成另一台車。 */
void ATirRider::Board(int32 Which)
{
	Seat = Which;
	const FSeat& One = Seats[Seat];
	UStaticMeshComponent* const Parts[] = {Bike, Needle, Glass, Arms, Body};
	for (int32 K = 0; K < UE_ARRAY_COUNT(Parts); K++)
	{
		Parts[K]->EmptyOverrideMaterials();
		Parts[K]->SetStaticMesh(SeatMeshes[Seat * UE_ARRAY_COUNT(Parts) + K]);
		// 機車標成第一人稱，自己身體的影子才不會落在手和車頭上。汽車的車頂要在車內投影，維持一般的畫法
		Parts[K]->SetFirstPersonPrimitiveType(One.bCar ? EFirstPersonPrimitiveType::None : EFirstPersonPrimitiveType::FirstPerson);
	}
	DialAt = One.DialAt;
	DialOut = One.DialOut;
	DialTurn = One.DialTurn;
	StemAt = One.StemAt;
	StemUp = One.StemUp;
	// 機車的儀表與後照鏡跟著龍頭轉，汽車的固定在車身上
	for (UStaticMeshComponent* Part : {Needle.Get(), Glass.Get()})
	{
		Part->AttachToComponent(One.bCar ? Body : Bike, FAttachmentTransformRules::KeepRelativeTransform);
	}
	Needle->SetRelativeLocation(DialAt);
	// 汽車是車內微光。機車是儀表的琥珀色光，放在儀表後上方，照得到兩手和車頭，照不到路面
	CabinLamp->SetRelativeLocation(One.bCar ? FVector(-10, 41, -12) : FVector(DialAt.X - 35, 0, DialAt.Z + 30));
	CabinLamp->SetAttenuationRadius(One.bCar ? 220 : 120);
	CabinLamp->SetLightColor(One.bCar ? FLinearColor(1, 0.80f, 0.58f) : FLinearColor(1, 0.70f, 0.42f));
	CabinLamp->SetSpecularScale(One.bCar ? 1 : 0.3f);  // 靠得近，塑膠上才不會出現一個亮點
	Body->SetCastShadow(One.bCar);  // 車頂要擋住太陽，車內才不會全亮
	Shines.Reset();
	ShineWide.Reset();
	const TArray<FName> Slots = Glass->GetMaterialSlotNames();
	for (int32 K = 0; K < Slots.Num(); K++)
	{
		// 材質名稱結尾的數字是第幾面，機車兩面對稱共用一份
		const int32 Row = FMath::Max(0, FCString::Atoi(*Slots[K].ToString().RightChop(12)) - 1);
		if (One.Glass.IsValidIndex(Row))
		{
			const TArray<double>& G = One.Glass[Row];
			UMaterialInstanceDynamic* Shine = Glass->CreateDynamicMaterialInstance(K);
			Shine->SetVectorParameterValue(TEXT("Centre"), FLinearColor(G[0], G[1], G[2]));
			Shine->SetVectorParameterValue(TEXT("Outward"), FLinearColor(G[3], G[4], G[5]));
			Shine->SetVectorParameterValue(TEXT("Upward"), FLinearColor(G[6], G[7], G[8]));
			Shines.Add(Shine);
			ShineWide.Add(G[9]);
		}
	}
	bBacklit = false;  // 儀表的發光材質要重新套用
	Backlit.Reset();
	BacklitColor.Reset();
	UE_LOG(LogTir, Display, TEXT("TIR seat=%d %s mirrors=%d"), Seat, *One.Name, Shines.Num());
}

/** 更新資料夾裡的「車輛.txt」寫車名或編號，改了就換車。 */
void ATirRider::ReadSeat()
{
	FString Text;
	if (!FFileHelper::LoadFileToString(Text, *(UpdateFolder / TEXT("車輛.txt")), FFileHelper::EHashOptions::None, FILEREAD_Silent) && Began == 0)
	{
		FParse::Value(FCommandLine::Get(), TEXT("TirSeat="), Text);
	}
	Text.TrimStartAndEndInline();
	if (Text.IsEmpty() || Text == SeatText)
	{
		return;
	}
	SeatText = Text;
	const int32 Which = Text.IsNumeric() ? FCString::Atoi(*Text) : Seats.IndexOfByPredicate([&Text](const FSeat& One) { return One.Name == Text; });
	if (!Seats.IsValidIndex(Which))
	{
		UE_LOG(LogTir, Error, TEXT("TIR 車輛.txt 看不懂：%s"), *Text);
		return;
	}
	if (Began == 0)
	{
		Board(Which);  // 剛啟動，畫面還沒出現
	}
	else if (Which != (NextSeat == INDEX_NONE ? Seat : NextSeat))
	{
		NextSeat = Which;
		SeatAt = 0;
	}
}

void ATirRider::ReadRoad(bool bFirst)
{
	auto Number = [this](const TCHAR* File, double Default)
	{
		FString Text;
		FFileHelper::LoadFileToString(Text, *(UpdateFolder / File), FFileHelper::EHashOptions::None, FILEREAD_Silent);
		Text.TrimStartAndEndInline();
		return Text.IsNumeric() ? FCString::Atod(*Text) : Default;
	};
	const double Goal = FMath::Clamp(Number(TEXT("車速.txt"), 100), 30.0, 150.0) / 100;
	if (Goal != PaceGoal)
	{
		PaceGoal = Goal;
		UE_LOG(LogTir, Display, TEXT("TIR pace=%.2f"), PaceGoal);
	}
	Pace = bFirst ? PaceGoal : Pace;
	const int32 Count = FMath::Clamp(FMath::RoundToInt(Number(TEXT("車流.txt"), Usual)), 0, FMath::Max(Usual, 15));
	if (Traffic && Count != Traffic->Crowd())
	{
		Traffic->Crowd(Count);
		UE_LOG(LogTir, Display, TEXT("TIR crowd=%d"), Count);
	}
}

/** 視窗有焦點時按 P，或在畫面上按右鍵，打開或收起控制面板。 */
void ATirRider::ShowPanel()
{
	const APlayerController* Player = GetWorld()->GetFirstPlayerController();
	const bool bKey = Player && Player->WasInputKeyJustPressed(EKeys::P);
	const bool bMouse = TirWindow::RightClicked();
	static bool bAtStart = FParse::Param(FCommandLine::Get(), TEXT("TirPanel"));  // 檢查用，出發時就打開
	Panel.Step(bKey || bMouse || bAtStart, Panel.Shown() || bKey || bMouse || bAtStart ?
		FString::Printf(TEXT("遊戲時間 %s　時速 %.0f 公里　已騎到 %.1f 公里處"), *Sky->Clock().ToString(TEXT("%H:%M")), LastSpeed * 0.036, Distance / 100000) : FString());
	bAtStart = false;
}

/** 畫面淡出、換車、再淡入。遊戲視窗有焦點時也可以按 V 換下一台。 */
void ATirRider::ChangeSeat()
{
	APlayerController* Player = GetWorld()->GetFirstPlayerController();
	if (HopStage > 0)
	{
		return;  // 畫面正因為換路線而變黑
	}
	if (Player && Player->WasInputKeyJustPressed(EKeys::V) && NextSeat == INDEX_NONE && Seats.Num() > 1)
	{
		SeatText = Seats[(Seat + 1) % Seats.Num()].Name;
		NextSeat = (Seat + 1) % Seats.Num();
		SeatAt = 0;
		FFileHelper::SaveStringToFile(SeatText, *(UpdateFolder / TEXT("車輛.txt")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	}
	if (NextSeat == INDEX_NONE)
	{
		return;
	}
	APlayerCameraManager* Eyes = Player ? Player->PlayerCameraManager.Get() : nullptr;
	const double Now = FPlatformTime::Seconds();
	if (SeatAt == 0)
	{
		SeatAt = Now + 0.45;
		if (Eyes)
		{
			Eyes->StartCameraFade(0, 1, 0.4f, FLinearColor::Black, false, true);
		}
	}
	else if (Now >= SeatAt)
	{
		Board(NextSeat);
		NextSeat = INDEX_NONE;
		if (Eyes)
		{
			Eyes->SetGameCameraCutThisFrame();
			Eyes->StartCameraFade(1, 0, 0.6f, FLinearColor::Black, false, false);
		}
	}
}

void ATirRider::TellRoute(const FString& Result) const
{
	const FString File = UpdateFolder / TEXT("路線結果.txt"), Part = File + TEXT(".tmp");
	if (!FFileHelper::SaveStringToFile(Result + TEXT("\n"), *Part, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM) || !IFileManager::Get().Move(*File, *Part, true, true))
	{
		UE_LOG(LogTir, Error, TEXT("TIR 無法寫入路線結果.txt"));
	}
	RouteTold = Result;
	UE_LOG(LogTir, Display, TEXT("TIR route result %s"), *Result);
}

void ATirRider::SaveRoute(int32 Which)
{
	const FString File = UpdateFolder / TEXT("路線.txt");
	FFileHelper::SaveStringToFile(Routes[Which].Name, *File, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	RouteStamp = IFileManager::Get().GetTimeStamp(*File);
}

double ATirRider::MainAt() const
{
	double There = Distance;
	return Route == 0 || TirRoute::Shift(Routes, Route, 0, false, Distance, There) ? There : Routes[Route].Fork.Leave;
}

void ATirRider::ReadRoute(bool bFirst)
{
	if (HopStage > 0)
	{
		return;  // 正在變黑，過幾秒再讀
	}
	const FString File = UpdateFolder / TEXT("路線.txt");
	const FDateTime Stamp = IFileManager::Get().GetTimeStamp(*File);
	FString Text;
	if (Stamp == FDateTime::MinValue())
	{
		if (bFirst)
		{
			FParse::Value(FCommandLine::Get(), TEXT("TirRoute="), Text);
		}
	}
	else if (Stamp != RouteStamp && FFileHelper::LoadFileToString(Text, *File, FFileHelper::EHashOptions::None, FILEREAD_Silent))
	{
		RouteStamp = Text.TrimStartAndEnd().IsEmpty() ? RouteStamp : Stamp;  // 空的可能是正在寫，下次再讀
	}
	Text.TrimStartAndEndInline();
	if (Text.IsEmpty())
	{
		return;
	}
	TArray<FString> Words;
	Text.ParseIntoArrayWS(Words);
	const int32 Which = Words[0].IsNumeric() ? FCString::Atoi(*Words[0]) : Routes.IndexOfByPredicate([&Words](const FTirRoute& One) { return One.Name == Words[0]; });
	if (!Routes.IsValidIndex(Which))
	{
		TellRoute(TEXT("略過 沒有這條路線"));
		return;
	}
	const bool bOnce = Which != 0 && Words.Contains(TEXT("一次")), bNow = !bFirst && Words.Contains(TEXT("馬上"));
	if (bOnce && ((Which == Route && bRouteInside) || HopTo >= 0))
	{
		// 不打斷進行中的這一趟。原本就每圈都去時，把檔案改回來
		TellRoute(HopTo >= 0 ? TEXT("略過 已經排定，馬上就去") : TEXT("略過 正在走這條路線"));
		if (!bRouteOnce)
		{
			SaveRoute(RouteHome);
		}
		return;
	}
	RouteHome = bOnce ? RouteHome : Which;
	bRouteOnce = bOnce;
	AskRoute(Which, bNow);
}

void ATirRider::AskRoute(int32 Which, bool bNow)
{
	NextRoute = Which == Route ? INDEX_NONE : Which;
	HopTo = -1;
	HopStage = 0;
	if (Which == 0)
	{
		TellRoute(bRouteInside ? TEXT("排定 走完這一段就回環島") : TEXT("排定 環島"));
		return;
	}
	const FTirRoute& One = Routes[Which];
	double There = Distance;
	const bool bShared = TirRoute::Shift(Routes, Route, Which, false, Distance, There);
	const double Left = bShared ? FMath::Fmod(One.Fork.Out - There + One.Fork.Length, One.Fork.Length) : One.Fork.Length;  // 離岔路口還有多遠
	constexpr double Before = 20000;  // 「馬上」時從岔路口前 200 m 開始
	if (Which == Route && bRouteInside)
	{
		TellRoute(TEXT("進入 ") + One.Name);
		return;
	}
	if (bNow && Left > Before * 2)
	{
		NextRoute = Which;  // 就算已經在這條路線上，也要跳過去
		HopTo = FMath::Fmod(One.Fork.Out - Before + One.Fork.Length, One.Fork.Length);
		HopAt = FPlatformTime::Seconds();
	}
	TellRoute(FString::Printf(TEXT("排定 %s %.0f"), *One.Name, (HopTo >= 0 ? Before : Left) / 100));
}

/** 換到另一條路線的 At。位置不變時畫面看不出來。 */
void ATirRider::TakeRoute(int32 Which, double At)
{
	const FTirRoute& One = Routes[Which];
	const double Moved = FVector::Dist(FVector(Sample(Distance)), FVector(TirRoute::Sample(One.Ride, Step, At)));
	if (Traffic)
	{
		const int32 From = Route;
		Traffic->Reroute(One.Other, [this, From, Which](double Was, double& There) { return TirRoute::Shift(Routes, From, Which, true, Was, There); });
	}
	Route = Which;
	Ride = One.Ride;
	Length = Step * Ride.Num();
	Distance = FMath::Fmod(At, Length);
	Sound.Load(One.SoundFile);
	LightSignals();
	UE_LOG(LogTir, Display, TEXT("TIR route=%d %s m=%.1f moved_cm=%.2f"), Route, *One.Name, Distance / 100, Moved);
}

/** 每格檢查：兩條線重合時直接換過去，騎到岔路口自然就轉彎。遊戲視窗有焦點時按 R 換下一條。 */
void ATirRider::RunRoute()
{
	APlayerController* Player = GetWorld()->GetFirstPlayerController();
	const double Now = FPlatformTime::Seconds();
	if (Player && Player->WasInputKeyJustPressed(EKeys::R) && Routes.Num() > 1 && HopStage == 0)
	{
		const int32 Which = ((NextRoute == INDEX_NONE ? Route : NextRoute) + 1) % Routes.Num();
		RouteHome = Which;
		bRouteOnce = false;
		SaveRoute(Which);
		AskRoute(Which, false);
	}
	// 進入與離開和環島不同的那一段
	const bool bInside = Route != 0 && Distance > Routes[Route].Fork.Out && Distance < Routes[Route].Fork.Back;
	if (bInside != bRouteInside)
	{
		bRouteInside = bInside;
		// 走完的時候剛好有新的要求還沒讀，就不寫「結束」也不改檔案，留給它
		const FDateTime Stamp = IFileManager::Get().GetTimeStamp(*(UpdateFolder / TEXT("路線.txt")));
		const bool bWaiting = Stamp != FDateTime::MinValue() && Stamp != RouteStamp;
		if (bInside)
		{
			TellRoute(TEXT("進入 ") + Routes[Route].Name);
		}
		else if (!bWaiting && RouteTold.StartsWith(TEXT("進入")))
		{
			TellRoute(TEXT("結束 ") + Routes[Route].Name);
		}
		if (!bInside && bRouteOnce)
		{
			bRouteOnce = false;
			if (!bWaiting)
			{
				SaveRoute(RouteHome);
			}
			NextRoute = RouteHome == Route ? INDEX_NONE : RouteHome;
			HopTo = -1;
		}
		NextUpdate = bWaiting ? 0 : NextUpdate;
	}
	APlayerCameraManager* Eyes = Player ? Player->PlayerCameraManager.Get() : nullptr;
	if (HopStage == 2)
	{
		if (Now >= HopDark)
		{
			HopStage = 0;
			if (Eyes)
			{
				Eyes->StartCameraFade(1, 0, 0.6f, FLinearColor::Black, false, false);
			}
		}
		return;
	}
	if (NextRoute == INDEX_NONE)
	{
		return;
	}
	if (HopTo >= 0)
	{
		if (HopStage == 0 && Clear(Routes[NextRoute].Ride, HopTo, 60000) >= 60000 && Now - HopAt > 3)
		{
			HopStage = 1;
			HopDark = Now + 0.45;
			if (Eyes)
			{
				Eyes->StartCameraFade(0, 1, 0.4f, FLinearColor::Black, false, true);
			}
		}
		else if (HopStage == 1 && Now >= HopDark)
		{
			TakeRoute(NextRoute, HopTo);
			if (Traffic)
			{
				Traffic->Empty(MAX_dbl);
			}
			NextRoute = INDEX_NONE;
			HopTo = -1;
			HopStage = 2;
			HopDark = Now + 2.5;  // 地上的草到了才開始長
			Steer = SteerRate = Bank = BankRate = 0;
			Place();
			if (Eyes)
			{
				Eyes->SetGameCameraCutThisFrame();
			}
		}
		else if (HopStage == 0 && Now - HopAt > 60)
		{
			TellRoute(TEXT("略過 岔路口的地圖載不出來"));
			HopTo = -1;
			bRouteOnce = false;
			SaveRoute(RouteHome);
			NextRoute = RouteHome == Route ? INDEX_NONE : RouteHome;
		}
		return;
	}
	double There = 0;
	if (!TirRoute::Shift(Routes, Route, NextRoute, false, Distance, There) || Clear(Routes[NextRoute].Ride, There, 30000) < 30000)
	{
		return;  // 還在另一段路上，或前方的地圖還沒好
	}
	const double Fork = Route != 0 ? Routes[Route].Fork.Out : Routes[NextRoute].Fork.Leave;
	const double Left = FMath::Fmod(Fork - Distance + Length, Length);
	const int32 From = Route, To = NextRoute;
	if (Traffic && Left > 2000 && Traffic->Stranded([this, From, To](double Was, double& Then) { return TirRoute::Shift(Routes, From, To, true, Was, Then); }))
	{
		return;  // 等看得到的對向車先過去，快到岔路口就不再等
	}
	TakeRoute(NextRoute, There);
	NextRoute = INDEX_NONE;
}

/** 車子在路面上的位置與傾斜，原點在輪胎著地處。 */
FTransform ATirRider::OnRoad() const
{
	const FRotator Road = (FVector(Sample(Distance + WheelBase / 2)) - FVector(Sample(Distance - WheelBase / 2))).Rotation();
	return FTransform(FRotator(Road.Pitch, Road.Yaw, Bank), FVector(Sample(Distance)));
}

FString ATirRider::AskCrash(bool bHeadOn)
{
	const TCHAR* Why = !Crash ? TEXT("沒有騎士模型") : bCrashAsked || Crash->Playing() ? TEXT("上一次還沒演完") : NextSeat != INDEX_NONE ? TEXT("正在換車") : HopStage > 0 ? TEXT("正在換路線") : Seats[Seat].bCar ? TEXT("正在開汽車") : Launch < 1 ? TEXT("剛重新起步") : nullptr;
	if (Why)
	{
		UE_LOG(LogTir, Display, TEXT("TIR 不演車禍：%s"), Why);
		return Why;
	}
	bCrashAsked = true;
	bCrashFile = false;
	bCrashHeadOn = bHeadOn;
	CrashClock = 0;
	return FString();
}

void ATirRider::TellCrash(const FString& Result) const
{
	// 先寫到旁邊再改名，外部程式才不會讀到寫了一半的檔案
	const FString File = UpdateFolder / TEXT("車禍結果.txt"), Part = File + TEXT(".tmp");
	if (!FFileHelper::SaveStringToFile(Result + TEXT("\n"), *Part, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM) || !IFileManager::Get().Move(*File, *Part, true, true))
	{
		UE_LOG(LogTir, Error, TEXT("TIR 無法寫入車禍結果.txt"));
	}
	UE_LOG(LogTir, Display, TEXT("TIR crash result %s"), *Result);
}

/** 視窗有焦點時按 C 自己摔車，按 X 對撞。「車禍.txt」寫「摔車」「對撞」，或「隨機 20」平均每 20 分鐘一次，「隨機 0」關閉。讀完會清空。 */
void ATirRider::ReadCrash()
{
	const APlayerController* Player = GetWorld()->GetFirstPlayerController();
	if (Player && Player->WasInputKeyJustPressed(EKeys::C))
	{
		AskCrash(false);
	}
	else if (Player && Player->WasInputKeyJustPressed(EKeys::X))
	{
		AskCrash(true);
	}
	const double Now = FPlatformTime::Seconds();
	if (Now >= NextCrashRead)
	{
		const bool bFirst = NextCrashRead == 0;  // 遊戲啟動前就留在裡面的不算
		NextCrashRead = Now + 0.5;
		const FString File = UpdateFolder / TEXT("車禍.txt");
		const FDateTime Stamp = IFileManager::Get().GetTimeStamp(*File);
		FString Text;
		if (Stamp != CrashStamp && Stamp != FDateTime::MinValue() && FFileHelper::LoadFileToString(Text, *File, FFileHelper::EHashOptions::None, FILEREAD_Silent))
		{
			CrashStamp = Stamp;
			TArray<FString> Words;
			Text.ParseIntoArrayWS(Words);
			if (Words.Num())
			{
				FFileHelper::SaveStringToFile(FString(), *File);
				CrashStamp = IFileManager::Get().GetTimeStamp(*File);
				if (Words[0] == TEXT("隨機") && Words.Num() > 1 && Words[1].IsNumeric())
				{
					CrashEvery = FMath::Clamp(FCString::Atod(*Words[1]), 0.0, 1440.0);
					NextCrash = 0;
					UE_LOG(LogTir, Display, TEXT("TIR crash every_min=%.0f"), CrashEvery);
				}
				else if (Words[0] == TEXT("停留") && Words.Num() > 1 && Words[1].IsNumeric() && Crash)
				{
					Crash->Linger = FMath::Clamp(FCString::Atod(*Words[1]), 0.0, 30.0);
					UE_LOG(LogTir, Display, TEXT("TIR crash linger=%.1f"), Crash->Linger);
				}
				else if (Words[0] != TEXT("摔車") && Words[0] != TEXT("對撞"))
				{
					UE_LOG(LogTir, Error, TEXT("TIR 車禍.txt 看不懂：%s"), *Text);
					TellCrash(TEXT("略過 看不懂內容"));
				}
				else if (bFirst)
				{
					TellCrash(TEXT("略過 遊戲剛啟動"));
				}
				else
				{
					const FString Why = AskCrash(Words[0] == TEXT("對撞"));
					bCrashFile |= Why.IsEmpty();
					if (!Why.IsEmpty())
					{
						TellCrash(TEXT("略過 ") + Why);
					}
				}
			}
		}
	}
	if (CrashEvery > 0 && Crash)
	{
		if (NextCrash > 0 && Now >= NextCrash)
		{
			AskCrash(FMath::RandBool());
			NextCrash = 0;
		}
		NextCrash = NextCrash > 0 ? NextCrash : Now + CrashEvery * 60 * FMath::FRandRange(0.5, 1.5);
	}
}

/** Real 為現在的車速（cm/s）。Seconds 是放慢後的時間，鏡頭的節奏要換回真正的時間。 */
void ATirRider::RunCrash(double Seconds, double Real)
{
	constexpr double Shaky = 0.8;     // 摔車前先甩動幾秒
	constexpr double Patience = 40;   // 等對向來車最多幾秒，等不到就自己摔
	if (!Crash || (!bCrashAsked && !Crash->Playing()))
	{
		return;
	}
	constexpr double CarsFirst = 25;  // 先等汽車，過了這麼久才接受機車
	auto Reach = [this] { return Traffic->AimedSize().X / 2 + 105; };  // 兩台車的車頭碰到時，中心相距多遠
	if (Crash->Playing())
	{
		if (!Crash->Struck())
		{
			Crash->Follow(OnRoad(), Real);
			if (Traffic->AimGap <= Reach())
			{
				Traffic->Struck();
				Crash->Hit(Traffic->Aimed(), Traffic->AimedSize(), Traffic->AimedCar());
			}
		}
		Traffic->Halt = Crash->Struck() ? Crash->Reach() + 1200 : 0;  // 人可能滾到對向車道，來車離人 12 m 停下
		if (Crash->Advance(Seconds / GetWorld()->GetWorldSettings()->GetEffectiveTimeDilation(), Night))
		{
			EndCrash();
		}
		return;
	}
	CrashClock += Seconds;
	bool bCut = false;
	if (bCrashHeadOn)
	{
		if (!Traffic->Aimed() && !Traffic->Grab(4500, 9000, CrashClock < CarsFirst) && CrashClock > Patience)
		{
			UE_LOG(LogTir, Display, TEXT("TIR 等不到對向來車，改為自己摔車"));
			bCrashHeadOn = false;
			CrashClock = 0;
		}
		bCut = Traffic->Aimed() && Traffic->AimGap < Reach() + 550;
	}
	else
	{
		Wobble = 9 * FMath::Min(1.0, CrashClock / Shaky) * FMath::Sin(CrashClock * 17);
		bCut = CrashClock >= Shaky;
	}
	if (!bCut)
	{
		return;
	}
	bCrashAsked = false;
	Wobble = 0;
	if (bCrashFile)
	{
		TellCrash(bCrashHeadOn ? TEXT("演出 對撞") : TEXT("演出 摔車"));
		bCrashFile = false;
	}
	Traffic->Empty(bCrashHeadOn ? 6000 : 15000);
	for (UStaticMeshComponent* Part : {Bike.Get(), Needle.Get(), Glass.Get(), Arms.Get(), Body.Get()})
	{
		Part->SetHiddenInGame(true);
	}
	const double From = Distance;
	Crash->Begin([this, From](double Ahead) { return FVector(Sample(From + Ahead)); }, OnRoad(), Real, bCrashHeadOn, Camera->PostProcessSettings);
}

/** 畫面全黑時收場，從前方 30 m 重新起步。 */
void ATirRider::EndCrash()
{
	Crash->Close();
	Traffic->Halt = 0;
	Traffic->Release();
	Traffic->Empty(15000);
	for (UStaticMeshComponent* Part : {Bike.Get(), Needle.Get(), Glass.Get(), Arms.Get(), Body.Get()})
	{
		Part->SetHiddenInGame(false);
	}
	Distance = FMath::Fmod(Distance + 3000, Length);
	Launch = 0;
	Steer = SteerRate = Bank = BankRate = LastSpeed = Dial = 0;
	Place();
	if (APlayerController* Player = GetWorld()->GetFirstPlayerController())
	{
		Player->SetViewTarget(this);
		Player->PlayerCameraManager->SetGameCameraCutThisFrame();
		Player->PlayerCameraManager->StartCameraFade(1, 0, 1.0f, FLinearColor::Black, false, false);
	}
}

void ATirRider::Place()
{
	FRotator View = Along(Distance).Rotation();
	if (Seats[Seat].bCar)
	{
		SetActorLocationAndRotation(FVector(Sample(Distance)) + View.RotateVector(FVector(0, Seats[Seat].Side, Seats[Seat].Height)), View.Quaternion() * CarView);
		return;
	}
	View.Pitch += Look.Rotation.Pitch - Pitch + Tilt;
	View.Yaw += Look.Rotation.Yaw + Aside;
	View.Roll = Look.Rotation.Roll + Together * Bank;
	// 以輪胎著地點為中心傾斜，所以眼睛也往彎內移
	const FVector Up = FRotator(0, Along(Distance).Rotation().Yaw, Bank).RotateVector(FVector(0, 0, EyeHeight - Lower));
	SetActorLocationAndRotation(FVector(Sample(Distance)) + Up, View);
}

void ATirRider::Stream()
{
	const FVector Here(Sample(Distance));
	const double Now = FPlatformTime::Seconds();
	TArray<TPair<FVector2D, FVector2D>> Road;  // 接下來的位置與朝向，每 25 m 一點
	for (double Ahead = 0; Ahead <= KeepSight; Ahead += 2500)
	{
		Road.Emplace(FVector2D(FVector(Sample(Distance + Ahead))), FVector2D(Along(Distance + Ahead)));
	}
	// 要直接換到別處時，那裡的地圖先在背後載入
	TArray<TPair<FVector2D, FVector2D>> Soon;
	for (double Ahead = 0; HopTo >= 0 && NextRoute != INDEX_NONE && Ahead <= LoadSight; Ahead += 2500)
	{
		const FVector P(TirRoute::Sample(Routes[NextRoute].Ride, Step, HopTo + Ahead)), Q(TirRoute::Sample(Routes[NextRoute].Ride, Step, HopTo + Ahead + LookAhead));
		Soon.Emplace(FVector2D(P), FVector2D((Q - P).GetSafeNormal()));
	}
	for (FTile& Tile : Tiles)
	{
		double Range = Away(Tile.Area, Here);
		// 多久之後會看到這一格。整格都在車後就看不到，後照鏡只放手機畫面
		auto Faces = [&Tile](const TPair<FVector2D, FVector2D>& Spot)
		{
			const FVector2D Corner(Spot.Value.X > 0 ? Tile.Area.Max.X : Tile.Area.Min.X, Spot.Value.Y > 0 ? Tile.Area.Max.Y : Tile.Area.Min.Y);
			return FVector2D::DotProduct(Corner - Spot.Key, Spot.Value) > -Trail;
		};
		int32 First = Road.IndexOfByPredicate(Faces);
		if (Soon.Num() && Away(Tile.Area, FVector(Soon[0].Key, 0)) < LoadRange && Soon.ContainsByPredicate(Faces))
		{
			Range = First = 0;
		}
		if (!Tile.bWanted && Range < LoadRange && First != INDEX_NONE && First * 2500 <= LoadSight && Now >= Tile.Retry)
		{
			bool bOk = false;
			// 每次進入都建立新的實例，之後才能在不停機的情況下換成新版地圖
			// 用路徑的版本會先查素材清單，直播中才掛上的更新不在清單裡，所以直接指定套件
			const FString Name = Tile.Root / TEXT("Tiles") / Tile.Name.ToString();
			if (FPackageName::DoesPackageExist(Name))
			{
				Tile.Level = ULevelStreamingDynamic::LoadLevelInstance(ULevelStreamingDynamic::FLoadLevelInstanceParams(GetWorld(), Name, FTransform::Identity), bOk);
			}
			if (!bOk)
			{
				UE_LOG(LogTir, Error, TEXT("TIR 無法載入 %s"), *Tile.Name.ToString());
				Drop(Tile);
				continue;
			}
			Tile.bWanted = true;
			Tile.Asked = Now;
			Loads++;
		}
		else if (Tile.bWanted && (Range > UnloadRange || First == INDEX_NONE))
		{
			if (ULevelStreamingDynamic* Level = Tile.Level.Get())
			{
				Level->SetIsRequestingUnloadAndRemoval(true);
			}
			Tile.bWanted = false;
			Tile.Tries = 0;
			Tile.Retry = 0;
			Unloads++;
		}
		const bool bBroken = BreakTimes > 0 && Tile.Name == FName(BreakTile);
		const bool bShown = Tile.bWanted && Tile.Level.IsValid() && Tile.Level->IsLevelVisible() && !bBroken;
		if (Tile.bWanted && !bShown && Now - Tile.Asked > RetrySeconds)
		{
			UE_LOG(LogTir, Warning, TEXT("TIR %s 超過 %.0f 秒沒有顯示，重新載入"), *Tile.Name.ToString(), Now - Tile.Asked);
			Drop(Tile);
		}
		if (bShown != Tile.bShown)
		{
			Tile.bShown = bShown;
			if (AStaticMeshActor* Stand = Scenery[Tile.Stand].Actor.Get())
			{
				Stand->SetActorHiddenInGame(bShown);
			}
			if (bShown)
			{
				LightTile(Tile);
				UE_LOG(LogTir, Verbose, TEXT("TIR shown %s from %s"), *Tile.Name.ToString(), *Tile.Root);
				Tile.Tries = 0;
				WorstLoad = FMath::Max(WorstLoad, Now - Tile.Asked);
			}
		}
	}
}

/** 放棄這次載入，稍後再試。 */
void ATirRider::Drop(FTile& Tile)
{
	if (ULevelStreamingDynamic* Level = Tile.Level.Get())
	{
		Level->SetIsRequestingUnloadAndRemoval(true);
	}
	Tile.Level.Reset();
	Tile.bWanted = false;
	Tile.Retry = FPlatformTime::Seconds() + (++Tile.Tries < MostTries ? 1 : RetryLater);
	Retries++;
	BreakTimes -= BreakTimes > 0 && Tile.Name == FName(BreakTile);
	if (Tile.Tries >= MostTries && !Tile.Before.IsEmpty())
	{
		UE_LOG(LogTir, Error, TEXT("TIR %s 的新版載不出來，退回 %s"), *Tile.Name.ToString(), *Tile.Before);
		Turn(Tile, FString(Tile.Before));
		Tile.Before.Reset();
		Tile.Tries = 0;
		Tile.Retry = 0;
	}
}

/** 改用另一版地圖。正在顯示的這一格不動，下次載入才會是新的。 */
void ATirRider::Turn(FTile& Tile, const FString& Root)
{
	Tile.Before = Tile.Root;
	Tile.Root = Root;
	const FString Name = TEXT("near_") + Tile.Name.ToString();
	FScenery& Stand = Scenery[Tile.Stand];
	Stand.Mesh = FSoftObjectPath(FString::Printf(TEXT("%s/Mesh/%s.%s"), *Root, *Name, *Name));
	Stand.bStale = Stand.Load.IsValid();
}

/** 找出還沒套用的更新。資料夾名稱是編號，由小到大套用。 */
void ATirRider::Headlight(double Seconds)
{
	if (!Beam.Low)
	{
		return;
	}
	Night = Sky ? Sky->Dark() : 0;
	// 燈在車頭前面，跟著車身傾斜，不跟著鏡頭晃動
	const FRotator Road = Along(Distance).Rotation();
	const FQuat Whole = FRotator(Road.Pitch, Road.Yaw, Bank).Quaternion();
	const FVector At = FVector(Sample(Distance)) + Whole.RotateVector(Seats[Seat].LampAt);
	if (Crash && Crash->Playing())
	{
		// 車子倒下時，車燈跟著車身
		const FTransform Fallen = Crash->Bike();
		Beam.Low->SetWorldLocationAndRotation(Fallen.TransformPosition(Seats[0].LampAt), Fallen.GetRotation() * FRotator(-8, 0, 0).Quaternion());
		Beam.High->SetWorldLocationAndRotation(Fallen.TransformPosition(Seats[0].LampAt), Fallen.GetRotation());
	}
	else
	{
		Beam.Low->SetWorldLocationAndRotation(At, Whole * FRotator(-8, 0, 0).Quaternion());
		Beam.High->SetWorldLocationAndRotation(At, Whole * FRotator(-1.2, 0, 0).Quaternion());
	}
	Beam.Update(Traffic ? Traffic->Meet : MAX_dbl, Night, Seconds, FLinearColor(1, 0.90f, 0.74f));
	if (Traffic)
	{
		Traffic->Night = Night;
	}
	// 儀表背光：琥珀色的字、里程窗與指針。遠燈指示燈是藍色，跟著遠燈亮
	const TPair<const TCHAR*, FLinearColor> Glows[] = {{TEXT("DialMark"), FLinearColor(0.30f, 0.125f, 0.032f)}, {TEXT("DialLcd"), FLinearColor(0.17f, 0.075f, 0.018f)}, {TEXT("DialRed"), FLinearColor(0.28f, 0.008f, 0.008f)}, {TEXT("DialHand"), FLinearColor(0.22f, 0.050f, 0.004f)}, {TEXT("DialHigh"), FLinearColor(0.03f, 0.10f, 0.60f)}};
	const bool bDark = Night > 0.05;
	const bool bGlow = bDark && !(Crash && Crash->Playing());  // 車禍時鏡頭離開車子
	if (CabinLamp->IsVisible() != bGlow)
	{
		CabinLamp->SetVisibility(bGlow);
	}
	CabinLamp->SetIntensity((Seats[Seat].bCar ? CabinPower : DashPower) * Night);
	if (bDark != bBacklit)
	{
		bBacklit = bDark;
		Backlit.Reset();
		BacklitColor.Reset();
		UMaterialInterface* Glow = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/M_Glow.M_Glow"));
		for (UStaticMeshComponent* Part : {Bike.Get(), Needle.Get(), Body.Get()})
		{
			const TArray<FName> Slots = Part->GetMaterialSlotNames();
			for (int32 K = 0; Glow && K < Slots.Num(); K++)
			{
				for (const auto& One : Glows)
				{
					if (Slots[K].ToString().Contains(One.Key))
					{
						Part->SetMaterial(K, nullptr);
						if (bDark)
						{
							Backlit.Add(Part->CreateDynamicMaterialInstance(K, Glow));
							BacklitColor.Add(One.Value);
						}
					}
				}
			}
		}
	}
	for (int32 K = 0; K < Backlit.Num(); K++)
	{
		const bool bBlue = BacklitColor[K].B > 0.5f;
		Backlit[K]->SetVectorParameterValue(TEXT("Color"), BacklitColor[K] * float(bBlue ? 0.03 + 0.97 * Beam.Part : Night));
	}
}

namespace
{
// 天黑時會亮的材質，以名稱的一部分辨認。顏色是發光的強弱
const TPair<const TCHAR*, FLinearColor> LitNames[] = {{TEXT("Town_Lens"), FLinearColor(1.1f, 0.78f, 0.42f)}, {TEXT("Town_LitWarm"), FLinearColor(0.21f, 0.115f, 0.038f)},
	{TEXT("Town_LitCool"), FLinearColor(0.13f, 0.15f, 0.16f)}, {TEXT("Town_LitShop"), FLinearColor(0.115f, 0.075f, 0.034f)},
	{TEXT("Town_LitSign"), FLinearColor(0.15f, 0.15f, 0.145f)}, {TEXT("Town_LitPaint"), FLinearColor(0.09f, 0.09f, 0.085f)}, {TEXT("Town_LitBrown"), FLinearColor(0.018f, 0.0065f, 0.0025f)}};  // 指示牌反光
constexpr double PostSight = 13000;  // 前方多遠以內的路燈真的照亮地面
constexpr double FloodSight = 11000;
constexpr int32 PostCount = 10, FloodCount = 10;  // 地標與店門口共用
}

namespace
{
// 紅綠燈的燈泡，見 crossing.py。結尾的 A、B 是哪一組方向通行時亮
const TPair<const TCHAR*, FLinearColor> SignalNames[] = {{TEXT("Signal_green_A"), FLinearColor(0.02f, 0.85f, 0.32f)}, {TEXT("Signal_red_A"), FLinearColor(1.0f, 0.03f, 0.015f)},
	{TEXT("Signal_green_B"), FLinearColor(0.02f, 0.85f, 0.32f)}, {TEXT("Signal_red_B"), FLinearColor(1.0f, 0.03f, 0.015f)}};
}

/** 讓現在這條路線經過的方向是綠燈。 */
void ATirRider::LightSignals()
{
	UMaterialInterface* Glow = Signals.IsEmpty() ? LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/M_Glow.M_Glow")) : nullptr;
	for (int32 K = 0; Glow && K < UE_ARRAY_COUNT(SignalNames); K++)
	{
		Signals.Add(UMaterialInstanceDynamic::Create(Glow, this));
	}
	for (int32 K = 0; K < Signals.Num(); K++)
	{
		// 不亮的燈泡留一點底色
		Signals[K]->SetVectorParameterValue(TEXT("Color"), SignalNames[K].Value * ((K < 2) == Routes[Route].bGreenA ? 1.0f : 0.006f));
	}
}

void ATirRider::LightTile(FTile& Tile)
{
	Tile.Lamps.Reset();
	Tile.Floods.Reset();
	const ULevel* Level = Tile.Level.IsValid() ? Tile.Level->GetLoadedLevel() : nullptr;
	if (!Level)
	{
		return;
	}
	for (const AActor* Actor : Level->Actors)
	{
		if (!Actor)
		{
			continue;
		}
		TInlineComponentArray<UStaticMeshComponent*> Parts(Actor);
		for (UStaticMeshComponent* Part : Parts)
		{
			const TArray<FName> Slots = Part->GetMaterialSlotNames();
			for (int32 K = 0; K < Slots.Num(); K++)
			{
				const FString Slot = Slots[K].ToString();
				for (int32 J = 0; J < Lit.Num(); J++)
				{
					if (Slot.Contains(LitNames[J].Key))
					{
						Part->SetMaterial(K, bTown ? Lit[J].Get() : nullptr);
					}
				}
				for (int32 J = 0; J < UE_ARRAY_COUNT(SignalNames); J++)
				{
					if (Slot.Contains(SignalNames[J].Key))
					{
						if (Signals.IsEmpty())
						{
							LightSignals();
						}
						Part->SetMaterial(K, Signals.IsValidIndex(J) ? Signals[J].Get() : nullptr);
					}
				}
			}
			const auto* Many = Cast<UInstancedStaticMeshComponent>(Part);
			if (Many && Many->GetStaticMesh() && Many->GetStaticMesh()->GetFName() == TEXT("lamp"))
			{
				for (int32 K = 0; K < Many->GetInstanceCount(); K++)
				{
					Many->GetInstanceTransform(K, Tile.Lamps.AddDefaulted_GetRef(), true);
				}
			}
			const FString Kind = Many && Many->GetStaticMesh() ? Many->GetStaticMesh()->GetName() : FString();
			if (Kind.StartsWith(TEXT("flood_")))
			{
				// 往上照的放在地上，往下照的掛在涼亭裡
				const bool bUp = Kind == TEXT("flood_up");
				for (int32 K = 0; K < Many->GetInstanceCount(); K++)
				{
					FTransform At;
					Many->GetInstanceTransform(K, At, true);
					Tile.Floods.Add(FTransform(FRotator(bUp ? 28 : -90, 0, 0), FVector(bUp ? 15 : 0, 0, bUp ? 35 : -20)) * At);
				}
			}
		}
	}
}

void ATirRider::Streetlight(double Seconds)
{
	if (Lit.IsEmpty())
	{
		UMaterialInterface* Glow = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/M_Glow.M_Glow"));
		if (!Glow)
		{
			return;
		}
		for (int32 K = 0; K < UE_ARRAY_COUNT(LitNames); K++)
		{
			// 招牌發光時仍要看得到字。舊的地圖沒有這個材質，就維持白天的樣子
			UMaterialInterface* Board = FCString::Strcmp(LitNames[K].Key, TEXT("Town_LitSign")) ? nullptr : LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/M_GlowSign.M_GlowSign"));
			Lit.Add(UMaterialInstanceDynamic::Create(Board ? Board : Glow, this));
		}
		for (int32 K = 0; K < PostCount + FloodCount; K++)
		{
			const bool bPost = K < PostCount;
			USpotLightComponent* Post = NewObject<USpotLightComponent>(this);
			Post->SetMobility(EComponentMobility::Movable);
			Post->SetUsingAbsoluteLocation(true);
			Post->SetUsingAbsoluteRotation(true);
			Post->SetupAttachment(GetRootComponent());
			Post->IntensityUnits = ELightUnits::Candelas;
			Post->SetInnerConeAngle(bPost ? 30 : 18);
			Post->SetOuterConeAngle(bPost ? 68 : 58);
			Post->SetAttenuationRadius(bPost ? 2400 : 1600);
			Post->SetSourceRadius(15);
			Post->SetSpecularScale(0.5f);
			Post->SetLightColor(FLinearColor(1, 0.76f, 0.45f));
			Post->SetCastShadows(false);
			Post->SetVisibility(false);
			Post->RegisterComponent();
			Post->SetWorldRotation(FRotator(-90, 0, 0));
			AddInstanceComponent(Post);
			Posts.Add(Post);
			PostAt.Add(FVector::ZeroVector);
			PostPart.Add(0);
			PostSize.Add(1);
		}
	}
	const bool bDark = Night > 0.05;
	if (bDark != bTown)
	{
		bTown = bDark;
		for (FTile& Tile : Tiles)
		{
			if (Tile.bShown)
			{
				LightTile(Tile);
			}
		}
	}
	for (int32 K = 0; K < Lit.Num(); K++)
	{
		Lit[K]->SetVectorParameterValue(TEXT("Color"), LitNames[K].Value * float(Night));
	}
	const double Now = FPlatformTime::Seconds();
	if (bDark && (Now >= NextPost || Fast > 1))
	{
		// 挑最近的幾支。已經亮著的留在原處，只有空出來的才換到新的路燈
		NextPost = Now + 0.2;
		const FVector Here(Sample(Distance)), Ahead = Along(Distance);
		auto Hand = [&](int32 First, int32 Count, double Sight, double Behind, TArray<FTransform> FTile::* List, const FTransform& Head)
		{
			TArray<TPair<double, FTransform>> Near;
			for (const FTile& Tile : Tiles)
			{
				for (int32 K = 0; Tile.bShown && K < (Tile.*List).Num(); K++)
				{
					const FTransform At = Head * (Tile.*List)[K];
					const double Front = FVector::DotProduct(At.GetLocation() - Here, Ahead), Far = FVector::Dist2D(At.GetLocation(), Here);
					if (Far < Sight && Front > -Behind)
					{
						Near.Emplace(Far, At);
					}
				}
			}
			Near.Sort([](const TPair<double, FTransform>& A, const TPair<double, FTransform>& B) { return A.Key < B.Key; });
			Near.SetNum(FMath::Min(Near.Num(), Count));
			TArray<bool> Kept;
			Kept.Init(false, Count);
			for (int32 K = Near.Num() - 1; K >= 0; K--)
			{
				for (int32 J = 0; J < Count; J++)
				{
					if (!Kept[J] && FVector::DistSquared(PostAt[First + J], Near[K].Value.GetLocation()) < 100)
					{
						Kept[J] = true;
						Near.RemoveAt(K);
						break;
					}
				}
			}
			for (int32 J = 0; J < Count; J++)
			{
				if (!Kept[J])
				{
					PostAt[First + J] = Near.Num() ? Near[0].Value.GetLocation() : FVector::ZeroVector;
					PostPart[First + J] = 0;
					if (Near.Num())
					{
						Posts[First + J]->SetWorldLocationAndRotation(Near[0].Value.GetLocation(), Near[0].Value.GetRotation());
						PostSize[First + J] = FMath::Pow(Near[0].Value.GetScale3D().X, 4.0);  // 燈具離得近就做得小，亮度依距離平方
						Near.RemoveAt(0);
					}
				}
			}
		};
		Hand(0, PostCount, PostSight, 2500, &FTile::Lamps, FTransform(FRotator(-90, 0, 0), FVector(250, 0, 835)));
		Hand(PostCount, FloodCount, FloodSight, 1200, &FTile::Floods, FTransform::Identity);
	}
	for (int32 K = 0; K < Posts.Num(); K++)
	{
		PostPart[K] = PostAt[K].IsZero() ? 0 : FMath::Min(1.0, PostPart[K] + Seconds * 0.7);
		const double Bright = Night * PostPart[K] * (K < PostCount ? PostPower : FloodPower) * PostSize[K];
		const bool bLit = Bright > 0.05;
		if (Posts[K]->IsVisible() != bLit)
		{
			Posts[K]->SetVisibility(bLit);
		}
		if (bLit)
		{
			Posts[K]->SetIntensity(Bright);
		}
	}
}

void ATirRider::Renew()
{
	TArray<FString> Names;
	IFileManager::Get().FindFiles(Names, *(UpdateFolder / TEXT("*")), false, true);
	TArray<int32> Ids;
	for (const FString& Name : Names)
	{
		const int32 Id = Name.IsNumeric() ? FCString::Atoi(*Name) : 0;
		if (Id > 0 && !Updates.Contains(Id))
		{
			Ids.Add(Id);
		}
	}
	Ids.Sort();
	for (const int32 Id : Ids)
	{
		Updates.Add(Id);  // 有問題的更新也只試一次，不會每幾秒重來
		Renew(UpdateFolder / FString::FromInt(Id), Id);
	}
}

void ATirRider::Renew(const FString& Folder, int32 Id)
{
	const double From = FPlatformTime::Seconds();
	FString Text, Hash, Root;
	TSharedPtr<FJsonObject> Plan;
	const TSharedPtr<FJsonObject>* Rides = nullptr;
	const TArray<TSharedPtr<FJsonValue>>* List = nullptr;
	if (!FFileHelper::LoadFileToString(Text, *(Folder / TEXT("update.json"))) ||
		!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Plan) || !Plan ||
		!Plan->TryGetStringField(TEXT("root"), Root) || !Plan->TryGetObjectField(TEXT("rides"), Rides) || !Plan->TryGetArrayField(TEXT("tiles"), List))
	{
		UE_LOG(LogTir, Error, TEXT("TIR 更新 %d 的 update.json 無法讀取"), Id);
		return;
	}
	for (const FTirRoute& One : Routes)
	{
		// 檔名是 ride_方向.bin 或 ride_方向_路線.bin，更新包以同樣的名稱列出
		if (!(*Rides)->TryGetStringField(FPaths::GetBaseFilename(One.SoundFile).RightChop(5), Hash) || Hash != One.Hash)
		{
			UE_LOG(LogTir, Error, TEXT("TIR 更新 %d 的路線「%s」與這個遊戲不同，不套用"), Id, *One.Name);
			return;
		}
	}
	const FString Pak = Folder / FString::Printf(TEXT("pakchunk%d-Windows.pak"), Id);
	if (!FCoreDelegates::MountPak.IsBound() || !FCoreDelegates::MountPak.Execute(Pak, 1000 + Id))
	{
		UE_LOG(LogTir, Error, TEXT("TIR 更新 %d 無法掛載"), Id);
		return;
	}
	int32 Count = 0;
	for (const TSharedPtr<FJsonValue>& Value : *List)
	{
		const FName Name(*Value->AsString());
		FTile* Tile = Tiles.FindByPredicate([Name](const FTile& One) { return One.Name == Name; });
		if (Tile && FPackageName::DoesPackageExist(Root / TEXT("Tiles") / Name.ToString()) && FPackageName::DoesPackageExist(Root / TEXT("Mesh/near_") + Name.ToString()))
		{
			Turn(*Tile, Root);
			Count++;
		}
		else
		{
			UE_LOG(LogTir, Error, TEXT("TIR 更新 %d 缺少 %s"), Id, *Name.ToString());
		}
	}
	UE_LOG(LogTir, Display, TEXT("TIR update %d tiles=%d of %d ms=%.1f"), Id, Count, List->Num(), (FPlatformTime::Seconds() - From) * 1000);
}

/** 前方的格一直載不出來時，跳到它後面繼續騎，直播不會停在原地。 */
bool ATirRider::Skip()
{
	const FTile* Bad = nullptr;
	for (double Ahead = 0; Ahead <= Gap && !Bad; Ahead += 500)
	{
		const FTile* Tile = TileAt(Distance + Ahead);
		Bad = Tile && !Tile->bShown && Tile->Tries >= MostTries ? Tile : nullptr;
	}
	if (!Bad)
	{
		return false;
	}
	double At = Distance;
	double Clean = 0;  // 路線可能擦過同一格好幾次，離開 200 m 才算過去
	while (Clean < Gap && At < Distance + Length)
	{
		At += 500;
		Clean = TileAt(At) == Bad ? 0 : Clean + 500;
	}
	UE_LOG(LogTir, Error, TEXT("TIR %s 連續 %d 次載不出來，由 %.0f m 跳到 %.0f m"), *Bad->Name.ToString(), Bad->Tries, Distance / 100, FMath::Fmod(At, Length) / 100);
	Distance = FMath::Fmod(At, Length);
	Skips++;
	Warm = 60;
	Done = 0;
	MostShaders = 0;
	Opened = Settled = Bare = FPlatformTime::Seconds();
	LastSpeed = 0;
	Place();
	Loading(0, TEXT("前方路段無法載入，正在前往下一段"));
	return true;
}

/** 寫下目前狀態：階段與里程（公尺）。 */
void ATirRider::Report(const TCHAR* Phase)
{
	if (!StateFile.IsEmpty())
	{
		FFileHelper::SaveStringToFile(FString::Printf(TEXT("%s %.0f"), Phase, MainAt() / 100), *StateFile, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	}
}

/** 回傳還沒出現的件數。每次最多放兩件，避免同一格做太多事。 */
int32 ATirRider::StreamScenery()
{
	const FVector Here(Sample(Distance));
	int32 Waiting = 0;
	int32 Placed = 0;
	for (int32 I = 0; I < Scenery.Num(); I++)
	{
		FScenery& Item = Scenery[I];
		const double Range = Away(Item.Area, Here);
		const bool bSwap = Item.bStale && Tiles.IsValidIndex(I) && Tiles[I].bShown;  // 這時它是隱藏的
		if (Item.Load && (bSwap || Range > Item.Range * 1.2))
		{
			if (AStaticMeshActor* Actor = Item.Actor.Get())
			{
				Actor->Destroy();
			}
			Item.Actor.Reset();
			Item.Load->ReleaseHandle();
			Item.Load.Reset();
			Item.bStale = false;
		}
		else if (!Item.Load && Range < Item.Range)
		{
			Item.Load = UAssetManager::GetStreamableManager().RequestAsyncLoad(Item.Mesh);
		}
		if (Item.Load && !Item.Actor.IsValid())
		{
			Waiting++;
			UStaticMesh* Mesh = Item.Load->HasLoadCompleted() && Placed < 2 ? Cast<UStaticMesh>(Item.Load->GetLoadedAsset()) : nullptr;
			if (Mesh)
			{
				Placed++;
				Waiting--;
				AStaticMeshActor* Actor = GetWorld()->SpawnActor<AStaticMeshActor>(Item.At, FRotator::ZeroRotator);
				Actor->SetMobility(EComponentMobility::Movable);
				Actor->GetStaticMeshComponent()->SetCollisionEnabled(ECollisionEnabled::NoCollision);
				Actor->GetStaticMeshComponent()->SetCastShadow(false);
				Actor->GetStaticMeshComponent()->SetStaticMesh(Mesh);
				Actor->SetActorHiddenInGame(Tiles.IsValidIndex(I) && Tiles[I].bShown);  // 前段與格的編號相同
				Item.Actor = Actor;
			}
		}
	}
	return Waiting;
}

/** 附近還有幾塊地面沒長好。著色器沒編完時草木的數量會停著不變，只看數量會太早出發。 */
int32 ATirRider::Growing() const
{
	int32 Waiting = 0;
	const FVector Here = GetActorLocation();
	for (const ALandscapeProxy* Land : TActorRange<ALandscapeProxy>(GetWorld()))
	{
		if (!Land->ShouldGenerateGrass() || !Land->GrassTypeSummary.bHasAnyGrass)
		{
			continue;
		}
		Waiting += Land->AsyncFoliageTasks.Num();
		for (const ULandscapeComponent* Part : Land->LandscapeComponents)
		{
			Waiting += Part && Part->IsRegistered() && Part->GrassData->NumElements < 0 && Part->Bounds.ComputeSquaredDistanceFromBoxToPoint(Here) < FMath::Square(GrowRange);
		}
	}
	for (TObjectIterator<UHierarchicalInstancedStaticMeshComponent> It; It; ++It)
	{
		Waiting += It->GetWorld() == GetWorld() && It->IsRegistered() && It->IsPSOPrecaching();
	}
	return Waiting;
}

/** 每 2 m 查一次：腳下是路面，而且眼睛前方沒有東西擋住。 */
void ATirRider::Probe(double From, double To)
{
	const FCollisionQueryParams Params(SCENE_QUERY_STAT(TirRoad), true, this);
	const FVector Eye(0, 0, EyeHeight);
	FVector Last(Sample(From));
	for (double At = From; At < To;)
	{
		At = FMath::Min(At + ProbeStep, To);
		const FVector Here(Sample(At));
		const FTile* Tile = TileAt(At);
		Probes++;
		if (!Tile || !Tile->bShown)
		{
			NotReady++;
			Last = Here;
			continue;
		}
		FHitResult Hit;
		const bool bHit = GetWorld()->LineTraceSingleByChannel(Hit, Here + FVector(0, 0, 150), Here - FVector(0, 0, 150), ECC_Visibility, Params);
		const UStaticMeshComponent* Mesh = Cast<UStaticMeshComponent>(Hit.GetComponent());
		if (bHit && Mesh && Mesh->GetStaticMesh() && Mesh->GetStaticMesh()->GetName().StartsWith(TEXT("road_")))
		{
			WorstHeight = FMath::Max(WorstHeight, FMath::Abs(Hit.ImpactPoint.Z - Here.Z));
		}
		else if (++OffRoad <= 200)
		{
			UE_LOG(LogTir, Warning, TEXT("TIR off_road m=%.1f tile=%s hit=%s above_cm=%.2f"), FMath::Fmod(At, Length) / 100, *Tile->Name.ToString(),
				Mesh ? *GetNameSafe(Mesh->GetStaticMesh()) : *GetNameSafe(Hit.GetComponent()), Hit.ImpactPoint.Z - Here.Z);
		}
		if (GetWorld()->LineTraceSingleByChannel(Hit, Last + Eye, Here + Eye, ECC_Visibility, Params) && ++Blocked <= 200)
		{
			const UStaticMeshComponent* Wall = Cast<UStaticMeshComponent>(Hit.GetComponent());
			UE_LOG(LogTir, Warning, TEXT("TIR blocked m=%.1f tile=%s by=%s"), FMath::Fmod(At, Length) / 100, *Tile->Name.ToString(),
				Wall ? *GetNameSafe(Wall->GetStaticMesh()) : *GetNameSafe(Hit.GetComponent()));
		}
		Last = Here;
	}
}

void ATirRider::Record(double Interval)
{
	int32 Shown = 0;
	for (const FTile& Tile : Tiles)
	{
		Shown += Tile.bShown;
	}
	const double Memory = FPlatformMemory::GetStats().UsedPhysical / 1048576.0;
	PeakMemory = FMath::Max(PeakMemory, Memory);
	const double Milliseconds = Interval * 1000;
	if (Frames > 30)
	{
		WorstFrame = FMath::Max(WorstFrame, Milliseconds);
		Slow50 += Milliseconds > 50;
		Slow100 += Milliseconds > 100;
	}
	if (!LogFolder.IsEmpty())
	{
		Lines += FString::Printf(TEXT("%.3f,%.2f,%.2f,%.3f,%.3f,%.3f,%.3f,%d,%.1f,%.2f\n"),
			FPlatformTime::Seconds() - Began, Distance / 100, LastSpeed * 0.036, Milliseconds,
			FPlatformTime::ToMilliseconds(GGameThreadTime), FPlatformTime::ToMilliseconds(GRenderThreadTime),
			FPlatformTime::ToMilliseconds(RHIGetGPUFrameCycles()), Shown, Memory, Held);
		if (Lines.Len() > 1000000)
		{
			// 長時間執行時分批寫出，記憶體不會因紀錄而增加
			FFileHelper::SaveStringToFile(Lines, *(LogFolder / TEXT("frames.csv")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM, &IFileManager::Get(), FILEWRITE_Append);
			Lines.Reset();
		}
	}
	Frames++;
}

void ATirRider::Tick(float Delta)
{
	Super::Tick(Delta);
	TirWindow::Start();  // 剛啟動時視窗還沒建立，掛上之後就不再動作
	TirSpout::Only(GetWorld()->GetGameViewport() ? GetWorld()->GetGameViewport()->GetWindow().Get() : nullptr);
	const double Now = FPlatformTime::Seconds();
	const double Interval = Now - Previous;
	Previous = Now;
	if (Now >= NextReport)
	{
		Report(Warm > 0 ? TEXT("loading") : TEXT("riding"));
		NextReport = Now + 2;
	}
	if (Warm > 0)
	{
		Sky->Step(Delta, GetActorLocation(), FVector::ZeroVector);
		if (Video)
		{
			FPlatformProcess::Sleep(0.03f);  // 固定步長不限格數，不讓顯示卡忙著畫載入畫面，著色器才編得動
		}
		if (auto* Lands = GetWorld()->GetSubsystem<ULandscapeSubsystem>())
		{
			Lands->PrioritizeGrassCreation(true);  // 載入時草木由近到遠盡快長
		}
		// 剛啟動時地形先以粗略高度顯示，會蓋住路面。載入畫面等到齊再淡入出發
		Stream();
		if (Warm == 57)
		{
			GetWorld()->FlushLevelStreaming();  // 會停住一下，所以先讓載入條畫出來
			Stream();
		}
		const int32 Scene = StreamScenery();
		const int32 Shaders = PipelineStateCache::NumActivePrecacheRequests();
		const int32 Wanting = IStreamingManager::Get().GetRenderAssetStreamingManager().GetNumWantingResources();
		// 草與樹在背後分批長出來，數量還在變就繼續等
		int32 Plants = 0;
		for (TObjectIterator<UHierarchicalInstancedStaticMeshComponent> It; It; ++It)
		{
			Plants += It->GetWorld() == GetWorld() ? 1 + It->GetInstanceCount() : 0;
		}
		const bool bLoading = Scene > 0 || IsAsyncLoading() || Shaders > 0;
		if (bLoading)
		{
			Bare = Now;
		}
		const int32 Grow = Growing();
		const bool bBusy = bLoading || Wanting != LastWanting || Plants != LastPlants || (Grow > 0 && Now - Bare < GrowLimit);
		MostShaders = FMath::Max(MostShaders, Shaders);
		if (Shaders > 0)
		{
			Loading(0.05 + 0.55 * (1 - double(Shaders) / MostShaders), FString::Printf(TEXT("正在編譯著色器　%d / %d"), MostShaders - Shaders, MostShaders));
		}
		else if (Warm < 57)
		{
			// 草木的總數事先不知道，先隨時間慢慢前進，長完後的等待才照實際秒數
			Loading(bBusy ? 0.6 + 0.2 * (1 - FMath::Exp((Opened - Now) / 8)) : 0.8 + 0.2 * (Now - Settled) / SettleSeconds, TEXT("正在佈置沿途的草木"));
		}
		LastWanting = Wanting;
		LastPlants = Plants;
		if (Now - Told > 5)
		{
			Told = Now;
			UE_LOG(LogTir, Display, TEXT("TIR warm seconds=%.0f scenery=%d loading=%d shaders=%d streaming=%d plants=%d growing=%d"), Now - Opened, Scene, IsAsyncLoading(), Shaders, Wanting, Plants, Grow);
		}
		if (bBusy && Now - Opened < WarmLimit)
		{
			Settled = Now;
		}
		Warm = FMath::Max(Warm - 1, Now - Settled < SettleSeconds ? 1 : 0);
		if (Warm == 0)
		{
			UE_LOG(LogTir, Display, TEXT("TIR ready after %.1f s"), Now - Opened);
			if (auto* Lands = GetWorld()->GetSubsystem<ULandscapeSubsystem>())
			{
				Lands->PrioritizeGrassCreation(false);
			}
			if (bBusy || Grow > 0)
			{
				UE_LOG(LogTir, Warning, TEXT("TIR 暖機逾時，部分模型可能還沒顯示"));
			}
			if (Skips == 0)
			{
				Sound.Start(this);
			}
			if (Screen)
			{
				GetWorld()->GetGameViewport()->RemoveViewportWidgetContent(Screen.ToSharedRef());
				Screen.Reset();
			}
		}
		Began = Now;
		if (const APlayerController* Player = GetController<APlayerController>())
		{
			Player->PlayerCameraManager->StartCameraFade(1, Warm > 0 ? 1 : 0, 0.5f, FLinearColor::Black, false, Warm > 0);
		}
		return;
	}
	const double Seconds = FMath::Min(double(Delta), 0.25);
	Pace = FMath::FInterpTo(Pace, PaceGoal, Seconds, 0.5);
	const double Usually = Sample(Distance).W;
	// 調快時彎道只快一點，直線才全部加上去
	const double Want = Usually * Fast * (Pace > 1 ? FMath::Lerp(1.0, Pace, FMath::Cube(Usually / Top)) : Pace);
	const double Free = Clear(Gap + FMath::Max(30000.0, Want * 1.5)) - Gap;
	if (Free <= 0 && Skip())
	{
		return;
	}
	// 前方還沒載入時減速，寧可慢下來也不騎進空地
	const bool bDown = Crash && Crash->Struck();  // 摔倒之後停在原地，直到演完
	Launch = bDown ? 0 : FMath::Min(1.0, Launch + Seconds / 5);
	const double Speed = bDown ? 0 : FMath::Min(Want, FMath::Sqrt(2 * Brake * FMath::Max(Free, 0.0)) * Fast) * FMath::Min(1.0, 0.15 + Launch);
	const double Move = FMath::Min(Speed * Seconds, FMath::Max(Free, 0.0));
	if (Speed < Want * 0.9 && !bDown && Launch >= 1)
	{
		Held += Seconds;
	}
	Probe(Distance, Distance + Move);
	Distance = FMath::Fmod(Distance + Move, Length);
	Travelled += Move;
	// 加速用來檢查地圖，晃動與聲音仍以實際車速表現
	const double Real = Speed / Fast;
	Lean(Real, Seconds);
	Place();
	RunCrash(Seconds, Real);
	if (Crash)
	{
		Crash->Shade(bOwnShadow && !Seats[Seat].bCar, OnRoad());
	}
	if (Traffic)
	{
		Traffic->Advance(FVector(Sample(Distance)), Seconds, Fast, [this](const FVector& At)
		{
			const int32* Index = Grid.Find(FIntPoint(FMath::FloorToInt(At.X / TileSize), FMath::FloorToInt(At.Y / TileSize)));
			return Index && Tiles[*Index].bShown;
		});
	}
	Headlight(Seconds);
	Streetlight(Seconds);
	const double Climb = (Sample(Distance + 1000).Z - Sample(Distance).Z) / 1000;
	const FDateTime Time = Sky->Clock();
	Sound.Around(Time.GetHour() + Time.GetMinute() / 60.0, GetActorLocation());
	const bool bShow = Crash && Crash->Playing();
	Sound.Film(bShow, bShow && Crash->Struck(), bShow && Crash->HeadOn(), bShow && Crash->Landed(), bShow && Crash->Still(), bShow && Traffic && Traffic->Coming(5000), bShow && Crash->Ending(), Seconds / GetWorld()->GetWorldSettings()->GetEffectiveTimeDilation());
	Sound.Update(Distance, Real * 0.036, Seconds > 0 ? (Real - LastSpeed) / Seconds / 100 : 0, Climb, Seconds);
	LastSpeed = Real;
	Dial = FMath::FInterpTo(Dial, FMath::Min(Speed / Fast * 0.036, 140.0), Seconds, 3.0);
	Needle->SetRelativeRotation(FQuat(DialOut, FMath::DegreesToRadians(Dial * DialTurn)));
	if (Now >= NextStream || Video || Fast > 1)
	{
		Stream();
		StreamScenery();
		NextStream = Now + 0.1;
	}
	if (Now >= NextUpdate)
	{
		Renew();
		Sky->Read();
		Sound.Read(UpdateFolder);
		Style.Read(UpdateFolder);
		ReadSeat();
		ReadRoad(false);
		ReadRoute(false);
		NextUpdate = Now + 5;
	}
	ShowPanel();
	ReadCrash();
	if (!bCrashAsked && !(Crash && Crash->Playing()))
	{
		ChangeSeat();  // 演車禍時先不換車，演完再換
		if (NextSeat == INDEX_NONE || HopStage > 0)
		{
			RunRoute();
		}
	}
	else if (HopStage == 0)
	{
		HopAt = Now;  // 演車禍的時間不算在等地圖裡
	}
	const bool bFilm = Crash && Crash->Playing();
	Sky->Step(Seconds, bFilm ? Crash->View() : GetActorLocation(), bFilm ? FVector::ZeroVector : Along(Distance) * Real);
	Style.Sunset(Sky->Light(), Sky->Height);
	Style.Step();
	if (bSpout && Now >= NextSpout)
	{
		// 另一個遊戲關閉後，由這一個接手輸出
		TirSpout::Start();
		NextSpout = Now + 5;
	}
	Mirrors();
	Record(Interval);
	if (Video && Frames % FMath::Max(1, Every) == 0)
	{
		FScreenshotRequest::RequestScreenshot(false);
	}
	if (Limit > 0 && Travelled >= Limit)
	{
		Finish();
	}
}

void ATirRider::Capture(int32 Width, int32 Height, const TArray<FColor>& Pixels)
{
	if (!Video || !(Width == 1280 && Height == 720 || Width == 1920 && Height == 1080))
	{
		return;
	}
	TArray<FColor> Small;
	if (Shrink > 1)
	{
		Small.Reserve(Pixels.Num() / (Shrink * Shrink));
		for (int32 Y = 0; Y + Shrink <= Height; Y += Shrink)
		{
			for (int32 X = 0; X + Shrink <= Width; X += Shrink)
			{
				Small.Add(Pixels[Y * Width + X]);
			}
		}
	}
	const TArray<FColor>& Out = Shrink > 1 ? Small : Pixels;
	Video->Serialize(const_cast<FColor*>(Out.GetData()), int64(Out.Num()) * sizeof(FColor));
}

void ATirRider::Finish()
{
	if (Traffic)
	{
		UE_LOG(LogTir, Display, TEXT("TIR traffic passed=%d nearest_cm=%.0f"), Traffic->Passed, Traffic->Nearby);
	}
	SetActorTickEnabled(false);
	if (Video)
	{
		Video->Close();
		Video.Reset();
	}
	const FString Report = FString::Printf(
		TEXT("{\"way\": \"%s\", \"meters\": %.1f, \"seconds\": %.1f, \"held_s\": %.2f, \"frames\": %d, \"probes\": %d, \"off_road\": %d, \"blocked\": %d, \"not_ready\": %d, \"max_height_cm\": %.3f, ")
		TEXT("\"max_frame_ms\": %.1f, \"over_50_ms\": %d, \"over_100_ms\": %d, \"loads\": %d, \"unloads\": %d, \"retries\": %d, \"skips\": %d, \"max_load_s\": %.2f, \"peak_ram_mib\": %.0f, \"end_ram_mib\": %.0f, \"fast\": %.1f}\n"),
		*Way, Travelled / 100, FPlatformTime::Seconds() - Began, Held, Frames, Probes, OffRoad, Blocked, NotReady, WorstHeight,
		WorstFrame, Slow50, Slow100, Loads, Unloads, Retries, Skips, WorstLoad, PeakMemory, FPlatformMemory::GetStats().UsedPhysical / 1048576.0, Fast);
	UE_LOG(LogTir, Display, TEXT("TIR result %s"), *Report);
	if (!LogFolder.IsEmpty())
	{
		FFileHelper::SaveStringToFile(Lines, *(LogFolder / TEXT("frames.csv")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM, &IFileManager::Get(), FILEWRITE_Append);
		FFileHelper::SaveStringToFile(Report, *(LogFolder / TEXT("result.json")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	}
	const uint8 Code = OffRoad || Blocked || NotReady ? 2 : 0;
	if (Sound.Finish(this))
	{
		// 錄音檔在背後寫入，等它寫完再關閉
		FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateLambda([Code](float) { FPlatformMisc::RequestExitWithStatus(false, Code); return false; }), 5);
		return;
	}
	FPlatformMisc::RequestExitWithStatus(false, Code);
}

/** -TirView：鏡頭離開車子，拍離公路較遠的地方。位置是相對車子的公尺數，轉向以車頭方向為 0、向右為正。 */
void ATirRider::CalcCamera(float DeltaTime, FMinimalViewInfo& OutResult)
{
	Super::CalcCamera(DeltaTime, OutResult);
	if (Aloof.Num() == 5)
	{
		const FRotator Ahead(0, GetActorRotation().Yaw, 0);
		OutResult.Location = GetActorLocation() + Ahead.RotateVector(FVector(Aloof[1], Aloof[0], Aloof[2]) * 100);
		OutResult.Rotation = FRotator(Aloof[4], Ahead.Yaw + Aloof[3], 0);
	}
}
