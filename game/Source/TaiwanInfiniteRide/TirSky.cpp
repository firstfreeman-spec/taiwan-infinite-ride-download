#include "TirSky.h"

#include "CelestialDataTypes.h"
#include "CelestialInputDataTypes.h"
#include "CelestialMaths.h"
#include "Components/DecalComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/ExponentialHeightFogComponent.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Components/SkyAtmosphereComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/VolumetricCloudComponent.h"
#include "Engine/DataTable.h"
#include "Engine/DirectionalLight.h"
#include "Engine/StaticMesh.h"
#include "EngineUtils.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"

DEFINE_LOG_CATEGORY_STATIC(LogTirSky, Log, All);

namespace
{
constexpr double Latitude = 22.34, Longitude = 120.37;  // 小琉球
constexpr double Vault = 4e10;    // 星空的半徑，照 CelestialVault 的預設值
constexpr double DropSpeed = 800;  // 雨滴落下的速度（cm/s）
constexpr double Loop = 96;       // 雨絲圖樣每 96 m 重複
constexpr double Radii[] = {1.6, 3.5, 7, 14};  // 每層雨絲離鏡頭幾公尺

struct FKind
{
	const TCHAR* Name;
	const TCHAR* Other;
	ATirSky::FAir Air;
	TArray<int32> Next;  // 自動時接下來可能的天氣，重複的機會較高
};

const TArray<FKind>& Kinds()
{
	static const TArray<FKind> All = {
		{TEXT("晴"), TEXT("clear"), {-0.2f, 0.008f, 0, 0, 0.2f, 0, 0}, {1, 1, 1, 4}},
		{TEXT("多雲"), TEXT("cloudy"), {0.1f, 0.012f, 0, 0.002f, 0.2f, 0, 0.1f}, {0, 0, 0, 2, 2}},
		{TEXT("陰"), TEXT("overcast"), {0.3f, 0.02f, 0, 0.005f, 0.15f, 0, 0.45f}, {1, 1, 3, 3, 4}},
		{TEXT("雨"), TEXT("rain"), {0.42f, 0.013f, 0.1f, 0.042f, 0.08f, 1, 0.8f}, {2, 2, 1}},
		{TEXT("霧"), TEXT("fog"), {0.3f, 0.015f, 0, 0.35f, 0.05f, 0, 0.7f}, {1, 1, 2}},  // 雲太薄反而很吃顯示卡
	};
	return All;
}

float Mix(float A, float B, float Part)
{
	return FMath::Lerp(A, B, Part);
}

/** 太陽剛下山前後的固定角度，沿用原本的 -TirSky。 */
bool SunAt(const FString& Word, FRotator& Out, double& Hour)
{
	if (Word == TEXT("dawn"))
	{
		Out = FRotator(-6, 250, 0);
		Hour = 7;
		return true;
	}
	if (Word == TEXT("dusk"))
	{
		Out = FRotator(-5, 98, 0);
		Hour = 17;
		return true;
	}
	if (!Word.IsNumeric())
	{
		return false;
	}
	// 小琉球的太陽在地平線附近每分鐘約降 0.22 度；看到日落時，太陽中心其實在 -0.83 度
	const double Minutes = FMath::Clamp(FCString::Atod(*Word), -60.0, 30.0);
	Out = FRotator(0.83 + 0.22 * Minutes, 98, 0);
	Hour = 17.4 + Minutes / 60;
	return true;
}
}

FDateTime ATirSky::Clock() const
{
	const FDateTime Real = FDateTime::UtcNow() + FTimespan::FromHours(8);
	switch (Mode)
	{
	case EMode::Cycle:
		return Anchor + FTimespan::FromMinutes((FPlatformTime::Seconds() - AnchorAt) / 60 * 1440 / DayMinutes);
	case EMode::Real:
		return Real;
	default:
		return Real.GetDate() + FTimespan::FromHours(FixedHour);
	}
}

void ATirSky::Bodies(const FDateTime& Local, FVector& ToSun, FVector& ToMoon, FQuat& Turned)
{
	const FDateTime Utc = Local - FTimespan::FromHours(8);
	const double Day = UCelestialMaths::UTCDateTimeToJulianDate(Utc);
	if (FMath::Abs(Day - BodyDay) > 1.0 / 48)
	{
		// 太陽與月亮在星空中移動得很慢，半小時算一次就夠
		BodyDay = Day;
		double Skip[7];
		UCelestialMaths::GetBodyCelestialCoordinatesAU(Day, EVSOP87BodyType::Sun, Latitude, Longitude, false, true, Skip[0], Skip[1], SunRa, SunDec, Skip[2], Skip[3], Skip[4], Skip[5], Skip[6]);
		UCelestialMaths::GetBodyCelestialCoordinatesAU(Day, EVSOP87BodyType::Moon, Latitude, Longitude, false, true, Skip[0], Skip[1], MoonRa, MoonDec, Skip[2], Skip[3], Skip[4], Skip[5], Skip[6]);
		MoonAge = UCelestialMaths::GetMoonNormalizedAgeSimple(Day);
	}
	const double Turn = UCelestialMaths::LocalSideralTime(Longitude, UCelestialMaths::DateTimeToGreenwichMeanSiderealTime(Utc));
	double S, C;
	FMath::SinCos(&S, &C, FMath::DegreesToRadians(Latitude));
	// 地圖的 X 向北、Y 向東、Z 向上
	auto Toward = [&](double Ra, double Dec)
	{
		const double H = FMath::DegreesToRadians(Turn - Ra * 15), D = FMath::DegreesToRadians(Dec);
		return FVector(C * FMath::Sin(D) - S * FMath::Cos(D) * FMath::Cos(H), -FMath::Cos(D) * FMath::Sin(H), S * FMath::Sin(D) + C * FMath::Cos(D) * FMath::Cos(H));
	};
	ToSun = Toward(SunRa, SunDec);
	ToMoon = Toward(MoonRa, MoonDec);
	// 星星存成赤經、赤緯的方向（Y 相反），整片一起轉
	Turned = FQuat(FMatrix(Toward(0, 0), Toward(18, 0), Toward(0, 90), FVector::ZeroVector));
}

bool ATirSky::HasWeather()
{
	FString Text;
	return FParse::Value(FCommandLine::Get(), TEXT("TirWeather="), Text) && !Text.IsEmpty();
}

void ATirSky::Open(const FString& InFolder)
{
	Folder = InFolder;
	bWeather = HasWeather();
	SetRootComponent(NewObject<USceneComponent>(this, TEXT("Root")));
	GetRootComponent()->SetMobility(EComponentMobility::Movable);
	GetRootComponent()->RegisterComponent();
	FParse::Value(FCommandLine::Get(), TEXT("TirMoon="), MoonPower);
	FParse::Value(FCommandLine::Get(), TEXT("TirGlow="), NightGlow);
	Dice.Initialize(int32(FDateTime::UtcNow().ToUnixTimestamp()));
	auto Add = [this](auto* Part)
	{
		Part->SetMobility(EComponentMobility::Movable);
		Part->SetupAttachment(GetRootComponent());
		Part->SetUsingAbsoluteLocation(true);
		Part->SetUsingAbsoluteRotation(true);
		Part->SetUsingAbsoluteScale(true);
		Part->RegisterComponent();
		AddInstanceComponent(Part);
	};
	auto Quiet = [](UPrimitiveComponent* Part)
	{
		Part->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		Part->SetCastShadow(false);
		Part->SetAffectDynamicIndirectLighting(false);
		Part->SetReceivesDecals(false);
	};
	for (ADirectionalLight* One : TActorRange<ADirectionalLight>(GetWorld()))
	{
		Sun = CastChecked<UDirectionalLightComponent>(One->GetLightComponent());
		Sun->SetLightSourceAngle(0.2f);  // 柔邊縮小，影子的邊緣才利落、沒有顆粒
		Sun->SetForwardShadingPriority(1);
		Sun->bCastCloudShadows = bWeather;  // 雲多時陽光自然變弱。晴天只有零星的雲，不值得每格算雲的影子
		Sun->CloudShadowOnAtmosphereStrength = 0;  // 只遮地面。日落後雲影會擋掉天空的暖色，整片變紫
		Sun->MarkRenderStateDirty();
	}
	Moon = NewObject<UDirectionalLightComponent>(this, TEXT("Moon"));
	Moon->SetIntensity(0);
	Moon->SetLightColor(FLinearColor(0.62f, 0.76f, 1));
	Moon->SetAtmosphereSunLight(true);
	Moon->SetAtmosphereSunLightIndex(1);
	Moon->SetAtmosphereSunDiskColorScale(FLinearColor::Black);  // 月亮的樣子另外畫，才看得到月相
	Moon->SetForwardShadingPriority(0);
	Moon->bCastCloudShadows = bWeather;
	Moon->CloudShadowOnAtmosphereStrength = 0;
	Moon->CloudShadowOnSurfaceStrength = 0.5f;  // 陰天的晚上仍留一點光
	Moon->SetVisibility(false);
	Add(Moon.Get());

	auto* Plane = LoadObject<UStaticMesh>(nullptr, TEXT("/CelestialVault/Meshes/SM_Plane_FacingX.SM_Plane_FacingX"));
	if (auto* Look = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/MI_Moon.MI_Moon")); Look && Plane)
	{
		Disc = NewObject<UStaticMeshComponent>(this, TEXT("Disc"));
		Disc->SetStaticMesh(Plane);
		DiscLook = UMaterialInstanceDynamic::Create(Look, this);
		float Bright;
		if (FParse::Value(FCommandLine::Get(), TEXT("TirMoonDisc="), Bright))
		{
			DiscLook->SetScalarParameterValue(TEXT("Brightness"), Bright);
		}
		Disc->SetMaterial(0, DiscLook);
		Disc->SetVisibility(false);
		Quiet(Disc);
		Add(Disc.Get());
	}
	MakeStars();

	if (bWeather)
	{
		Fog = NewObject<UExponentialHeightFogComponent>(this, TEXT("Fog"));
		Fog->SetFogInscatteringColor(FLinearColor::Black);  // 顏色由大氣決定，才會跟著時間變
		Fog->SetDirectionalInscatteringColor(FLinearColor::Black);
		Fog->SetVolumetricFogStartDistance(300);  // 車頭附近不算，才不會出現方塊狀的光
		Fog->SetVolumetricFogNearFadeInDistance(200);
		Fog->SetVolumetricFogDistance(8000);
		Fog->SetVolumetricFogScatteringDistribution(0.35f);
		Fog->SetVisibility(false);
		Add(Fog.Get());
	}

	for (TObjectIterator<UVolumetricCloudComponent> It; It; ++It)
	{
		if (It->GetWorld() == GetWorld() && It->GetMaterial())
		{
			Cloud = UMaterialInstanceDynamic::Create(It->GetMaterial(), this);
			Cloud->SetVectorParameterValue(TEXT("Storm_LightningColor"), FLinearColor(0, 0, 0, 0));
			It->SetMaterial(Cloud);
		}
	}

	for (TObjectIterator<USkyAtmosphereComponent> It; It; ++It)
	{
		if (It->GetWorld() == GetWorld())
		{
			Air = *It;
			Blue = Air->RayleighScatteringScale;
		}
	}
	for (const TCHAR* Name : {TEXT("M_WetTint"), TEXT("M_WetGloss")})
	{
		if (!bWeather)
		{
			break;
		}
		if (auto* Look = LoadObject<UMaterialInterface>(nullptr, *FString::Printf(TEXT("/Game/Map/Material/%s.%s"), Name, Name)))
		{
			auto* Film = NewObject<UDecalComponent>(this, Name);
			auto* Paint = UMaterialInstanceDynamic::Create(Look, this);
			Film->SetDecalMaterial(Paint);
			Film->DecalSize = FVector(12000, 30000, 30000);
			Film->SetFadeScreenSize(0);
			Film->SetVisibility(false);
			Add(Film);
			Film->SetWorldRotation(FRotator(-90, 0, 0));
			Films.Add(Film);
			FilmLook.Add(Paint);
		}
	}
	auto* Tube = bWeather ? LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Cylinder.Cylinder")) : nullptr;
	auto* Look = bWeather ? LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/M_Rain.M_Rain")) : nullptr;
	for (int32 K = 0; Tube && Look && K < UE_ARRAY_COUNT(Radii); K++)
	{
		auto* Veil = NewObject<UStaticMeshComponent>(this);
		auto* Paint = UMaterialInstanceDynamic::Create(Look, this);
		Veil->SetStaticMesh(Tube);
		Veil->SetMaterial(0, Paint);
		Veil->SetVisibility(false);
		Veil->SetTranslucentSortPriority(int32(UE_ARRAY_COUNT(Radii)) - K);
		Quiet(Veil);
		Add(Veil);
		// 引擎的圓筒半徑 50 cm、長 100 cm，拉成又長又細，兩端淡出就看不到筒口
		Veil->SetWorldScale3D(FVector(Radii[K] * 2, Radii[K] * 2, Radii[K] * 12));
		Paint->SetScalarParameterValue(TEXT("Radius"), Radii[K]);
		Paint->SetScalarParameterValue(TEXT("Long"), Radii[K] * 12);
		Paint->SetScalarParameterValue(TEXT("Seed"), K * 17);
		Veils.Add(Veil);
		VeilLook.Add(Paint);
	}

	FString Time = TEXT("real"), Weather = TEXT("clear");
	FParse::Value(FCommandLine::Get(), TEXT("TirSky="), Time);
	FParse::Value(FCommandLine::Get(), TEXT("TirWeather="), Weather);
	if (!ReadTime(Time.Replace(TEXT("+"), TEXT(" ")), true))
	{
		ReadTime(TEXT("real"), true);
	}
	if (!ReadWeather(Weather.Replace(TEXT("+"), TEXT(" ")), true))
	{
		ReadWeather(TEXT("auto"), true);
	}
	Read();
	Takes = 0;
	Blend = 1;
	Now = Goal;
	Wet = Now.Rain;
	Turn();
	Paint(0, FVector::ZeroVector, FVector::ZeroVector);  // 天氣關閉時，雲只在這裡設定一次
	UE_LOG(LogTirSky, Display, TEXT("TIR weather=%s"), bWeather ? TEXT("on") : TEXT("off"));
	UE_LOG(LogTirSky, Display, TEXT("TIR sky moon=%d stars=%d cloud=%d films=%d veils=%d"), Disc != nullptr, Stars ? Stars->GetInstanceCount() : 0, Cloud != nullptr, Films.Num(), Veils.Num());
}

void ATirSky::MakeStars()
{
	auto* Plane = LoadObject<UStaticMesh>(nullptr, TEXT("/CelestialVault/Meshes/SM_Plane_FacingX.SM_Plane_FacingX"));
	auto* Look = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/MI_Star.MI_Star"));
	auto* List = LoadObject<UDataTable>(nullptr, TEXT("/Game/Map/Sky/Stars.Stars"));
	if (!Plane || !Look || !List || List->GetRowStruct() != FCelestialStarInputData::StaticStruct())
	{
		UE_LOG(LogTirSky, Warning, TEXT("TIR 沒有星星的資料"));
		return;
	}
	Stars = NewObject<UInstancedStaticMeshComponent>(this, TEXT("Stars"));
	Stars->SetStaticMesh(Plane);
	float Offset;
	if (FParse::Value(FCommandLine::Get(), TEXT("TirStar="), Offset))
	{
		auto* Tuned = UMaterialInstanceDynamic::Create(Look, this);
		Tuned->SetScalarParameterValue(TEXT("MagnitudeOffset"), Offset);
		Look = Tuned;
	}
	Stars->SetMaterial(0, Look);
	Stars->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Stars->SetCastShadow(false);
	Stars->SetAffectDynamicIndirectLighting(false);
	Stars->SetTranslucentSortPriority(-1);
	Stars->SetNumCustomDataFloats(4);
	Stars->SetMobility(EComponentMobility::Movable);
	Stars->SetupAttachment(GetRootComponent());
	Stars->SetUsingAbsoluteLocation(true);
	Stars->SetUsingAbsoluteRotation(true);
	Stars->SetUsingAbsoluteScale(true);
	Stars->SetVisibility(false);
	TArray<FTransform> Places;
	TArray<float> Looks;
	List->ForeachRow<FCelestialStarInputData>(TEXT("TirSky"), [&](const FName&, const FCelestialStarInputData& One)
	{
		if (One.Magnitude < 6)
		{
			Places.Add(FTransform(UCelestialMaths::RADECToXYZ_RH(One.RA * 15, One.DEC, 99) * FVector(1, -1, 1)));
			const FLinearColor Color = UCelestialMaths::BVtoLinearColor(One.ColorIndex);
			Looks.Append({Color.R, Color.G, Color.B, float(One.Magnitude)});
		}
	});
	Stars->AddInstances(Places, false);
	for (int32 K = 0; K < Places.Num(); K++)
	{
		Stars->SetCustomData(K, MakeArrayView(&Looks[K * 4], 4));
	}
	Stars->RegisterComponent();
	AddInstanceComponent(Stars);
	Stars->SetWorldScale3D(FVector(Vault / 100));
}

void ATirSky::Read()
{
	FString Text;
	if (FFileHelper::LoadFileToString(Text, *(Folder / TEXT("天色.txt")), FFileHelper::EHashOptions::None, FILEREAD_Silent))
	{
		Text.TrimStartAndEndInline();
		if (Text != TimeText)
		{
			TimeText = Text;
			if (!ReadTime(Text, false))
			{
				UE_LOG(LogTirSky, Error, TEXT("TIR 天色.txt 看不懂：%s"), *Text);
			}
		}
	}
	if (bWeather && FFileHelper::LoadFileToString(Text, *(Folder / TEXT("天氣.txt")), FFileHelper::EHashOptions::None, FILEREAD_Silent))
	{
		Text.TrimStartAndEndInline();
		if (Text != WeatherText)
		{
			WeatherText = Text;
			if (!ReadWeather(Text, false))
			{
				UE_LOG(LogTirSky, Error, TEXT("TIR 天氣.txt 看不懂：%s"), *Text);
			}
		}
	}
}

/** 真實、加速 [幾分鐘一天]、時刻 14:30、dawn、dusk，或日落後幾分鐘。最後可以再寫花幾秒變過去。 */
bool ATirSky::ReadTime(const FString& Text, bool bFirst)
{
	TArray<FString> Words;
	Text.ParseIntoArrayWS(Words);
	if (!Words.Num())
	{
		return false;
	}
	const FDateTime Before = Clock();
	int32 Used = 1;
	FString Hours, Minutes;
	if (Words[0] == TEXT("真實") || Words[0] == TEXT("real"))
	{
		Mode = EMode::Real;
	}
	else if (Words[0] == TEXT("加速") || Words[0] == TEXT("cycle"))
	{
		if (Words.Num() > 1 && Words[1].IsNumeric())
		{
			DayMinutes = FMath::Clamp(FCString::Atod(*Words[1]), 2.0, 1440.0);
			Used = 2;
		}
		Anchor = Before;  // 由現在的時間接著走，不會跳
		AnchorAt = FPlatformTime::Seconds();
		Mode = EMode::Cycle;
	}
	else if (Words[0].Split(TEXT(":"), &Hours, &Minutes) && Hours.IsNumeric() && Minutes.IsNumeric())
	{
		FixedHour = FMath::Clamp(FCString::Atod(*Hours) + FCString::Atod(*Minutes) / 60, 0.0, 23.999);
		Mode = EMode::Clock;
	}
	else if (SunAt(Words[0], Fixed, FixedHour))
	{
		Mode = EMode::Fixed;
	}
	else
	{
		return false;
	}
	From = Shown;
	Began = FPlatformTime::Seconds();
	Takes = bFirst ? 0 : FMath::Clamp(Words.Num() > Used ? FCString::Atod(*Words[Used]) : 120.0, 0.1, 3600.0);
	UE_LOG(LogTirSky, Display, TEXT("TIR sky=%s mode=%d clock=%s seconds=%.0f"), *Text, int32(Mode), *Clock().ToString(TEXT("%H:%M")), Takes);
	return true;
}

/** 晴、多雲、陰、雨、霧，後面可以寫花幾秒變過去；或「自動 [平均幾分鐘換一次]」。
    也可以再寫 Cover=、Density=、Storm=、Fog=、Falloff=、Rain=、Gloom= 微調。 */
bool ATirSky::ReadWeather(const FString& Text, bool bFirst)
{
	TArray<FString> Words;
	Text.ParseIntoArrayWS(Words);
	if (!Words.Num())
	{
		return false;
	}
	const bool bNumber = Words.Num() > 1 && Words[1].IsNumeric();
	const double Value = bNumber ? FCString::Atod(*Words[1]) : 0;
	if (Words[0] == TEXT("自動") || Words[0] == TEXT("auto"))
	{
		bAuto = true;
		Hold = bNumber ? FMath::Clamp(Value, 1.0, 1440.0) : 30;
		NextChange = FPlatformTime::Seconds() + 60 * Hold * Dice.FRandRange(0.5f, 1.5f);
		if (bFirst)
		{
			ChangeTo(Dice.RandRange(0, 1), 0);  // 開場是晴或多雲
		}
		UE_LOG(LogTirSky, Display, TEXT("TIR weather=auto hold=%.0f"), Hold);
		return true;
	}
	for (int32 K = 0; K < Kinds().Num(); K++)
	{
		if (Words[0] == Kinds()[K].Name || Words[0] == Kinds()[K].Other)
		{
			bAuto = false;
			ChangeTo(K, bFirst ? 0 : bNumber ? FMath::Clamp(Value, 0.0, 3600.0) : 120);
			FParse::Value(*Text, TEXT("Cover="), Goal.Cover);
			FParse::Value(*Text, TEXT("Density="), Goal.Density);
			FParse::Value(*Text, TEXT("Storm="), Goal.Storm);
			FParse::Value(*Text, TEXT("Fog="), Goal.Fog);
			FParse::Value(*Text, TEXT("Falloff="), Goal.Falloff);
			FParse::Value(*Text, TEXT("Rain="), Goal.Rain);
			FParse::Value(*Text, TEXT("Gloom="), Goal.Gloom);
#if !UE_BUILD_SHIPPING
			// 調整雲的樣子用：Set=參數名稱:數值
			FString One, Key, Number;
			if (Cloud && FParse::Value(*Text, TEXT("Set="), One) && One.Split(TEXT(":"), &Key, &Number))
			{
				TArray<FString> V;
				Number.ParseIntoArray(V, TEXT("/"));
				if (V.Num() == 4)
				{
					Cloud->SetVectorParameterValue(FName(Key), FLinearColor(FCString::Atof(*V[0]), FCString::Atof(*V[1]), FCString::Atof(*V[2]), FCString::Atof(*V[3])));
				}
			}
#endif
			return true;
		}
	}
	return false;
}

void ATirSky::ChangeTo(int32 InKind, double InTakes)
{
	Kind = InKind;
	Old = Now;
	Goal = Kinds()[Kind].Air;
	Blend = 0;
	BlendTakes = FMath::Max(InTakes, 0.01);
	if (InTakes < 1)
	{
		Wet = Goal.Rain;  // 直接換好，不等路面慢慢變濕
	}
	UE_LOG(LogTirSky, Display, TEXT("TIR weather=%s seconds=%.0f"), Kinds()[Kind].Other, InTakes);
}

void ATirSky::Turn()
{
	FVector ToSun, ToMoon;
	FQuat Turned;
	Bodies(Clock(), ToSun, ToMoon, Turned);
	const FQuat Aim = Mode == EMode::Fixed ? Fixed.Quaternion() : (-ToSun).Rotation().Quaternion();
	const double Part = Takes > 0 ? FMath::Clamp((FPlatformTime::Seconds() - Began) / Takes, 0.0, 1.0) : 1;
	Shown = Part < 1 ? FQuat::Slerp(From, Aim, FMath::SmoothStep(0.0, 1.0, Part)) : Aim;
	if (Part >= 1)
	{
		Takes = 0;
	}
	Height = FMath::RadiansToDegrees(FMath::Asin(FMath::Clamp(-Shown.GetForwardVector().Z, -1.0, 1.0)));
	// 太陽一動，影子就要全部重畫，所以累積到看得出來才動
	if (Sun && (!bPlaced || Shown.AngularDistance(Placed) > FMath::DegreesToRadians(0.02)))
	{
		bPlaced = true;
		Placed = Shown;
		Sun->SetWorldRotation(FRotationMatrix::MakeFromX(Shown.GetForwardVector()).ToQuat());
		if (Moon)
		{
			// 月亮還沒升起時由高一點的地方照下來，代表夜空本身的微光
			FRotator Beam = (-ToMoon).Rotation();
			Beam.Pitch = FMath::Min(Beam.Pitch, -25.0);
			Moon->SetWorldRotation(Beam);
		}
		if (Sun->CastShadows != (Height > -1.5))
		{
			Sun->SetCastShadows(Height > -1.5);  // 太陽下山後只留天空的餘光
		}
	}
	// 夜空的微光要在太陽的餘光用完之前接上，否則日落後十幾分鐘會比深夜還暗
	const double Full = (1 - FMath::Cos(UE_DOUBLE_TWO_PI * MoonAge)) / 2;  // 0 新月、1 滿月
	const double Up = FMath::SmoothStep(-0.05, 0.15, ToMoon.Z), Late = 1 - FMath::SmoothStep(-4.0, -1.0, Height);
	if (Moon)
	{
		const double Bright = (NightGlow + MoonPower * Full * Up) * Late;
		if (Moon->IsVisible() != (Bright > 1e-5))
		{
			Moon->SetVisibility(Bright > 1e-5);
		}
		Moon->SetIntensity(Bright);
	}
	if (Disc)
	{
		const bool bSeen = ToMoon.Z > -0.02 && Height < 25;
		if (Disc->IsVisible() != bSeen)
		{
			Disc->SetVisibility(bSeen);
		}
		DiscLook->SetScalarParameterValue(TEXT("MoonAge"), MoonAge);
		Disc->SetWorldRotation((-ToMoon).Rotation());
		// 月亮看起來 0.52 度寬，平面本身是 1 m
		Disc->SetWorldScale3D(FVector(Vault * 0.95 * 2 * FMath::Tan(FMath::DegreesToRadians(0.26)) / 100));
		Disc->SetRelativeLocation(ToMoon * Vault * 0.95);
	}
	if (Stars)
	{
		const bool bSeen = Height < -5;
		if (Stars->IsVisible() != bSeen)
		{
			Stars->SetVisibility(bSeen);
		}
		if (bSeen)
		{
			Stars->SetWorldRotation(Turned);
		}
	}
}

double ATirSky::Dark() const
{
	// 太陽 4 度以上不需要開燈，0 度以下全亮。下雨、起霧或很陰的時候早一點開
	const double Early = 8.0 * Now.Gloom;
	return 1 - FMath::SmoothStep(Early, 4.0 + Early, Height);
}

void ATirSky::Step(double Seconds, const FVector& Eye, const FVector& Speed)
{
	if (!bWeather)
	{
		Turn();
		return;
	}
	const double Time = FPlatformTime::Seconds();
	if (bAuto && Time > NextChange)
	{
		const TArray<int32>& Next = Kinds()[Kind].Next;
		ChangeTo(Next[Dice.RandRange(0, Next.Num() - 1)], FMath::Min(240.0, Hold * 60 * 0.3));
		// 下雨與起霧比較短
		NextChange = Time + 60 * Hold * Dice.FRandRange(0.5f, 1.5f) * (Goal.Rain > 0 || Goal.Fog > 0.05f ? 0.5 : 1);
	}
	Blend = FMath::Min(1.0, Blend + Seconds / BlendTakes);
	const float Part = FMath::SmoothStep(0.0, 1.0, Blend);
	Now.Cover = Mix(Old.Cover, Goal.Cover, Part);
	Now.Density = Mix(Old.Density, Goal.Density, Part);
	Now.Storm = Mix(Old.Storm, Goal.Storm, Part);
	Now.Fog = Mix(Old.Fog, Goal.Fog, Part);
	Now.Falloff = Mix(Old.Falloff, Goal.Falloff, Part);
	Now.Gloom = Mix(Old.Gloom, Goal.Gloom, Part);
	// 雲先變厚才開始下雨，雨停了雲才散
	const float Late = Goal.Rain > Old.Rain ? FMath::SmoothStep(0.5f, 1.0f, float(Blend)) : FMath::SmoothStep(0.0f, 0.5f, float(Blend));
	Now.Rain = Mix(Old.Rain, Goal.Rain, Late);
	// 下雨約一分鐘路面就濕透，雨停後十幾分鐘才乾
	Wet = Now.Rain > Wet ? FMath::Min(double(Now.Rain), Wet + Seconds / 60) : FMath::Max(double(Now.Rain), Wet - Seconds / 900);
	Turn();
	Paint(Seconds, Eye, Speed);
}

void ATirSky::Paint(double Seconds, const FVector& Eye, const FVector& Speed)
{
	if (Cloud)
	{
		Cloud->SetScalarParameterValue(TEXT("Cloud_GlobalCoverage"), Now.Cover);
		Cloud->SetScalarParameterValue(TEXT("Cloud_GlobalDensity"), Now.Density);
		Cloud->SetScalarParameterValue(TEXT("StormClouds"), Now.Storm);
	}
	if (Air && FMath::Abs(Now.Gloom - Greyed) > 0.004f)
	{
		// 陰雨天的遠處是灰白色，不是藍色
		Greyed = Now.Gloom;
		Air->SetRayleighScatteringScale(Blue * (1 - 0.8f * Greyed));
	}
	if (Fog)
	{
		const bool bSeen = Now.Fog > 1e-4f, bDeep = Now.Fog > 0.012f;
		if (Fog->IsVisible() != bSeen)
		{
			Fog->SetVisibility(bSeen);
		}
		if (bSeen)
		{
			if (Fog->bEnableVolumetricFog != bDeep)
			{
				Fog->SetVolumetricFog(bDeep);  // 車燈與路燈在霧裡看得到光束，只在需要時計算
			}
			Fog->SetFogDensity(Now.Fog);
			Fog->SetFogHeightFalloff(Now.Falloff);
		}
	}
	for (int32 K = 0; K < Films.Num(); K++)
	{
		const bool bSeen = Wet > 0.01;
		if (Films[K]->IsVisible() != bSeen)
		{
			Films[K]->SetVisibility(bSeen);
		}
		if (bSeen)
		{
			Films[K]->SetWorldLocation(Eye);
			FilmLook[K]->SetScalarParameterValue(TEXT("Wet"), Wet);
			FilmLook[K]->SetScalarParameterValue(TEXT("Rain"), Now.Rain);
		}
	}
	// 雨絲順著雨滴相對於鏡頭的方向，騎得越快，看起來越是迎面而來
	const FVector Toward = Speed + FVector(60, 120, DropSpeed);
	Fall = FMath::Fmod(Fall + Toward.Size() * Seconds / 100, Loop);
	const FQuat Aim = FRotationMatrix::MakeFromZ(Toward).ToQuat();
	for (int32 K = 0; K < Veils.Num(); K++)
	{
		const bool bSeen = Now.Rain > 0.01;
		if (Veils[K]->IsVisible() != bSeen)
		{
			Veils[K]->SetVisibility(bSeen);
		}
		if (bSeen)
		{
			Veils[K]->SetWorldLocationAndRotation(Eye, Aim);
			VeilLook[K]->SetScalarParameterValue(TEXT("Fall"), Fall);
			VeilLook[K]->SetScalarParameterValue(TEXT("Rain"), Now.Rain);
		}
	}
}
