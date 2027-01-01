#include "TirSound.h"

#include "AudioDevice.h"
#include "AudioMixerBlueprintLibrary.h"
#include "Components/AudioComponent.h"
#include "Engine/World.h"
#include "GameFramework/Actor.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Sound/SoundWave.h"
#include "SubmixEffects/AudioMixerSubmixEffectDynamicsProcessor.h"

DEFINE_LOG_CATEGORY_STATIC(LogTirSound, Log, All);

namespace
{
constexpr double LevelStep = 1000;        // 每 10 m 一筆
constexpr double Master = 1.2;             // 整體音量，平均約 -25 dB，留空間給直播的其他聲音
constexpr double RecordedTurns = 3414;    // 引擎錄音的轉速，由點火頻率 28.45 Hz 換算
constexpr double Ducked = 0.12;           // 車禍時環境音剩多少
constexpr double Return = 9;              // 演完後幾秒回到平靜

/** 漁港的中心與半徑（EPSG:3826，公尺），取自 OpenStreetMap 的港口範圍，與 island.py 的 basins 相同。 */
struct FPort
{
	double East, North, Radius;
};
const FPort PortList[] = {{186532, 2472757, 215}, {185563, 2470706, 235}, {187067, 2472178, 50}, {183804, 2469427, 45}, {184358, 2471480, 50}};

/** 一天之中的大小：依序為幾點、多大，中間照直線變化。 */
struct FPoint
{
	double Hour, Loud;
};
template <int32 N>
double Daily(const FPoint (&List)[N], double Hour)
{
	for (int32 K = 1; K < N; K++)
	{
		if (Hour <= List[K].Hour)
		{
			return FMath::GetMappedRangeValueClamped(FVector2D(List[K - 1].Hour, List[K].Hour), FVector2D(List[K - 1].Loud, List[K].Loud), Hour);
		}
	}
	return List[N - 1].Loud;
}
// 大略照生物的作息：清晨鳥叫最多，白天有蟬，黃昏換成蟲鳴。不求準確
const FPoint NightDay[] = {{0, 1}, {4.5, 1}, {6, 0}, {17.3, 0}, {19.3, 1}, {24, 1}};
const FPoint CicadaDay[] = {{0, 0}, {7.5, 0}, {10, 1}, {16, 1}, {18, 0}, {24, 0}};
const FPoint SparrowDay[] = {{0, 0}, {4.8, 0}, {5.6, 1}, {8, 1}, {10, 0.35}, {16.5, 0.35}, {18.2, 0}, {24, 0}};
const FPoint SwallowDay[] = {{0, 0}, {5, 0}, {6, 1}, {8, 1}, {9.5, 0}, {15.5, 0}, {16.8, 1}, {18, 1}, {18.8, 0}, {24, 0}};
}

void FTirSound::Load(const FString& From)
{
	if (!FFileHelper::LoadFileToArray(Levels, *From) || Levels.Num() % 5 != 0)
	{
		Levels.Reset();
		UE_LOG(LogTirSound, Warning, TEXT("TIR 沒有沿途環境音資料 %s"), *From);
	}
}

void FTirSound::Read(const FString& Folder)
{
	FString Text;
	FFileHelper::LoadFileToString(Text, *(Folder / File), FFileHelper::EHashOptions::None, FILEREAD_Silent);
	TArray<FString> Lines;
	Text.ParseIntoArrayLines(Lines);
	auto Value = [&Lines](const TCHAR* Name, double Usual, double Top)
	{
		for (const FString& Line : Lines)
		{
			TArray<FString> Words;
			Line.ParseIntoArrayWS(Words);
			if (Words.Num() > 1 && Words[0] == Name)
			{
				return FMath::Clamp(FCString::Atod(*Words[1]), 0.0, Top);
			}
		}
		return Usual;
	};
	const bool bWas = bOn;
	bOn = !Record.IsEmpty() || Value(TEXT("開關"), 0, 1) > 0.5;  // 錄音檢查時一定有聲音
	Whole = Value(TEXT("總音量"), 100, 150) / 100;
	for (int32 K = 0; K < GroupCount; K++)
	{
		Gain[K] = Value(Groups[K], 100, 200) / 100;
	}
	if (bOn != bWas)
	{
		UE_LOG(LogTirSound, Display, TEXT("TIR sound on=%d volume=%.2f"), bOn, Whole);
	}
}

void FTirSound::Start(AActor* Owner)
{
	FParse::Value(FCommandLine::Get(), TEXT("TirVolume="), Volume);
	Volume = FMath::Clamp(Volume, 0.0, 1.5);  // 再大聲，各軌的峰值疊加後可能破音
	if (!Owner->GetWorld()->GetAudioDeviceRaw())
	{
		return;
	}
	const TCHAR* Names[Count] = {TEXT("town"), TEXT("field"), TEXT("wood"), TEXT("sea"), TEXT("wind"), TEXT("engine"), TEXT("engine_echo"), TEXT("harbour"), TEXT("breeze"), TEXT("night")};
	const TCHAR* Shorts[OnceCount] = {TEXT("once_sparrow"), TEXT("once_swallow"), TEXT("once_horn"), TEXT("once_horn_long"), TEXT("once_hit"), TEXT("once_scrape"), TEXT("once_wail_a"), TEXT("once_wail_b"), TEXT("once_land"), TEXT("once_groan_a"), TEXT("once_groan_b")};
	for (int32 K = 0; K < Count; K++)
	{
		if (UAudioComponent* Part = Make(Owner, Names[K]))
		{
			Part->SetVolumeMultiplier(0.0001f);
			Part->Play(K < Wind || K > Echo ? FMath::FRand() * Part->Sound->GetDuration() * 0.9f : 0);
			Parts[K] = Part;
		}
	}
	for (int32 K = 0; K < OnceCount; K++)
	{
		Onces[K] = Make(Owner, Shorts[K]);
	}
	auto* Preset = NewObject<USubmixEffectDynamicsProcessorPreset>();
	Limit.Reset(Preset);
	FSubmixEffectDynamicsProcessorSettings Rule;
	Rule.DynamicsProcessorType = ESubmixEffectDynamicsProcessorType::Limiter;
	Rule.ThresholdDb = -4;
	Rule.KneeBandwidthDb = 3;
	Rule.LookAheadMsec = 5;
	Rule.AttackTimeMsec = 2;
	Rule.ReleaseTimeMsec = 180;
	Rule.InputGainDb = Rule.OutputGainDb = 0;
	Preset->SetSettings(Rule);
	UAudioMixerBlueprintLibrary::AddMasterSubmixEffect(Owner, Preset);
	if (FParse::Value(FCommandLine::Get(), TEXT("TirSound="), Record))
	{
		UAudioMixerBlueprintLibrary::StartRecordingOutput(Owner, 60);
	}
	UE_LOG(LogTirSound, Display, TEXT("TIR sound ready"));
}

UAudioComponent* FTirSound::Make(AActor* Owner, const TCHAR* Name)
{
	USoundWave* Wave = LoadObject<USoundWave>(nullptr, *FString::Printf(TEXT("/Game/Map/Sound/%s.%s"), Name, Name));
	if (!Wave)
	{
		UE_LOG(LogTirSound, Error, TEXT("TIR 缺少聲音 %s"), Name);
		return nullptr;
	}
	if (Wave->bLooping)
	{
		Wave->VirtualizationMode = EVirtualizationMode::PlayWhenSilent;  // 音量歸零後仍接著播，再出現時不從頭開始
	}
	auto* Part = NewObject<UAudioComponent>(Owner);
	Part->bAutoDestroy = false;
	Part->bAutoActivate = false;
	Part->bAllowSpatialization = false;
	Part->bIsUISound = true;  // 慢動作時不跟著變慢
	Part->SetSound(Wave);
	Part->RegisterComponent();
	return Part;
}

void FTirSound::Fire(EOnce Which, double Loud, double Pitch)
{
	const double Group = Which < Horn ? Gain[Life] : Gain[Bang];
	UAudioComponent* Part = Onces[Which].Get();
	if (Part && bOn && Group > 0)
	{
		Part->SetVolumeMultiplier(FMath::Max(float(Loud * Volume * Whole * Group), 0.0001f));
		Part->SetPitchMultiplier(Pitch);
		Part->Play();
	}
}

void FTirSound::Locate(double East, double North)
{
	Ports.Reset();
	for (const FPort& One : PortList)
	{
		Ports.Add(FVector((One.North - North) * 100, (One.East - East) * 100, One.Radius * 100));
	}
}

void FTirSound::Around(double InHour, const FVector& At)
{
	Hour = InHour;
	Near = 0;
	for (const FVector& One : Ports)
	{
		const double Away = FVector::Dist2D(One, At) - One.Z;
		Near = FMath::Max(Near, 1 - FMath::SmoothStep(3000.0, 15000.0, Away));
	}
}

/** 車禍的聲音。對撞：先長按喇叭，撞擊，滑行。自己摔車：滑行。撞上之後，只有當下真的有車開過來才按喇叭。
    人聲跟著畫面：飛出去時痛叫一聲，摔到地上時「噗」一聲，躺著不動時輕輕呻吟。 */
void FTirSound::Film(bool bInFilm, bool bStruck, bool bHeadOn, bool bLanded, bool bStill, bool bComing, bool bEnding, double Real)
{
	bFilm = bInFilm;
	if (bFilm && !bLast)
	{
		Since = Before = -1;
		if (bHeadOn)
		{
			Fire(HornLong, 0.75);
		}
	}
	bLast = bFilm;
	Calm = bFilm ? FMath::Max(Ducked, Calm - Real / 0.3) : FMath::Min(1.0, Calm + Real / Return);
	if (!bFilm || !bStruck)
	{
		return;
	}
	Before = Since;
	Since = Since < 0 ? 0 : Since + Real;
	auto Passed = [this](double At) { return Before < At && Since >= At; };
	if (Passed(0))
	{
		if (UAudioComponent* Part = Onces[HornLong].Get())
		{
			Part->FadeOut(0.25f, 0);
		}
		bWail = FMath::RandBool();  // 兩種叫聲輪流，都是同一個人
		bDown = bHonked = false;
		Moans = 0;
		Moan = -1;
		if (bHeadOn)
		{
			Fire(Hit, 0.9);
		}
	}
	if (Passed(bHeadOn ? 0.7 : 0.05))
	{
		Fire(Scrape, bHeadOn ? 0.45 : 0.7);
	}
	if (Passed(bHeadOn ? 0.45 : 0.3))
	{
		Fire(bWail ? WailA : WailB, 0.8);
	}
	if (bComing && !bHonked && Since > 1 && !bEnding)  // 一次車禍最多按一聲
	{
		bHonked = true;
		Fire(Horn, 0.4);
	}
	if (bLanded && !bDown)
	{
		bDown = true;
		if (UAudioComponent* Part = Onces[bWail ? WailA : WailB].Get())
		{
			Part->FadeOut(0.05f, 0);
		}
		Fire(Land, 0.9, FMath::FRandRange(0.95, 1.03));
	}
	if (bStill && Moan < 0)
	{
		Moan = Since + 0.5;
	}
	if (bStill && !bEnding && Since >= Moan)  // 鏡頭停留時輕輕呻吟，停得久就隔更久才一聲
	{
		Fire(Moans % 2 ? GroanB : GroanA, FMath::FRandRange(0.14, 0.18), FMath::FRandRange(0.94, 1.0));
		Moans++;
		Moan = Since + (Moans < 2 ? FMath::FRandRange(2.3, 2.8) : FMath::FRandRange(6.0, 9.0));
	}
	if (bEnding)
	{
		for (int32 K = Horn; K < OnceCount; K++)
		{
			UAudioComponent* Part = Onces[K].Get();
			if (Part && Part->IsPlaying() && Part->GetPlayState() != EAudioComponentPlayState::FadingOut)
			{
				Part->FadeOut(0.7f, 0);
			}
		}
	}
}

/** 鳥叫隔一段時間才出現一次，不連續重播。 */
void FTirSound::Birds(double Seconds)
{
	auto Visit = [&](EOnce Which, double Often, double& Next, double Shortest, double Longest, double Loud)
	{
		Next -= Seconds;
		if (Next > 0)
		{
			return;
		}
		Next = FMath::FRandRange(Shortest, Longest) / FMath::Max(Often, 0.25);
		if (Often > 0.05 && Calm > 0.9 && Heard[4] < 0.1)
		{
			Fire(Which, Loud * FMath::FRandRange(0.8, 1.2) * FMath::Sqrt(Often), FMath::FRandRange(0.95, 1.04));
		}
	};
	Visit(Sparrow, Daily(SparrowDay, Hour), NextSparrow, 15, 28, 0.28);  // 檔案長 13 秒，間隔要比它長
	Visit(Swallow, Daily(SwallowDay, Hour), NextSwallow, 22, 45, 0.20);
}

void FTirSound::Update(double Distance, double Speed, double Accel, double Climb, double Seconds)
{
	Clock += Seconds;
	const int32 Rows = Levels.Num() / 5;
	for (int32 K = 0; K < 5; K++)
	{
		const double Want = Rows ? Levels[(int64(Distance / LevelStep) % Rows) * 5 + K] / 255.0 : K == Field;
		Heard[K] = FMath::FInterpTo(Heard[K], Want, Seconds, K == 4 ? 3.0 : 0.8);
	}
	const double Tunnel = Heard[4];
	const double Open = 1 - 0.92 * Tunnel;
	// 無段變速：起步後轉速很快拉高，之後隨車速慢慢增加
	Load01 = FMath::FInterpTo(Load01, FMath::Clamp(0.35 + Accel * 0.5 + Climb * 6, 0.0, 1.0), Seconds, 1.5);
	const double Cruise = Speed < 3 ? 1700 : FMath::GetMappedRangeValueClamped(FVector2D(3, 14), FVector2D(2300, 3900), Speed) + FMath::Max(Speed - 14, 0.0) * 24;
	Turns = FMath::FInterpTo(Turns, Cruise + 900 * (Load01 - 0.35), Seconds, 1.8);
	const double Uneven = 1 + 0.006 * FMath::Sin(Clock * 0.83) + 0.004 * FMath::Sin(Clock * 2.17 + 1) + 0.003 * FMath::Sin(Clock * 5.3);
	const float Pitch = Turns / RecordedTurns * Uneven;
	const double Rush = FMath::Min(Speed / 60, 1.5);
	const double Motor = (0.32 + 0.24 * Load01) * (bFilm && Since >= 0 ? 0 : 1);
	// 時間跳動（例如改成固定時刻）時也慢慢變過去
	Dusk = FMath::FInterpTo(Dusk, Daily(NightDay, Hour), Seconds, 0.25);
	Cicada = FMath::FInterpTo(Cicada, Daily(CicadaDay, Hour), Seconds, 0.25);
	Birds(Seconds);
	double Loud[Count];
	for (int32 K = 0; K < 4; K++)
	{
		Loud[K] = Heard[K] * Open * (1 - 0.2 * FMath::Min(Rush, 1.0));
	}
	// 主次：海浪與風最大聲，蟲鳥其次，引擎依負責人要求，2026-12-29 起調成原本的兩倍
	const double Trees = FMath::Max(Heard[Wood], 0.35 * Heard[Field]) * Open;
	Loud[Town] *= 0.35 * (1 - 0.6 * Dusk);
	Loud[Field] *= 0.35 * (1 - Dusk);
	Loud[Wood] = (0.20 + 0.12 * Trees) * Cicada * Open;  // 街上也聽得到，樹多的地方大聲一點
	Loud[Sea] = FMath::Max(Loud[Sea], 0.25 * Open) * (1 - 0.6 * Near);
	Loud[Harbour] = 0.8 * Near * Open;
	Loud[Breeze] = (0.25 + 0.55 * Trees) * Open;
	Loud[Night] = (0.35 + 0.25 * Trees) * Dusk * Open;
	Loud[Wind] = 0.40 * FMath::Pow(Rush, 1.6) * (1 - 0.5 * Tunnel) * (1 + 0.12 * FMath::Sin(Clock * 0.31) + 0.08 * FMath::Sin(Clock * 0.73 + 2));
	Loud[Engine] = Motor * (1 - 0.35 * Tunnel);
	Loud[Echo] = Motor * 0.9 * Tunnel;
	Open01 = FMath::FInterpConstantTo(Open01, bOn ? 1.0 : 0.0, Seconds, 1.0);
	if (!bOn)
	{
		for (const TWeakObjectPtr<UAudioComponent>& One : Onces)
		{
			if (One.IsValid() && One->IsPlaying())
			{
				One->Stop();
			}
		}
	}
	for (const EPart K : {Sea, Harbour, Breeze, Wind})
	{
		Loud[K] *= Gain[SeaWind];
	}
	for (const EPart K : {Town, Field, Wood, Night})
	{
		Loud[K] *= Gain[Life];
	}
	Loud[Engine] *= Gain[Ride];
	Loud[Echo] *= Gain[Ride];
	const double Fade = FMath::Min(Clock / 2, 1.0) * Volume * Whole * Open01 * Master * Calm;  // 出發時淡入
	for (int32 K = 0; K < Count; K++)
	{
		if (UAudioComponent* Part = Parts[K].Get())
		{
			Part->SetVolumeMultiplier(FMath::Max(float(Loud[K] * Fade), 0.0001f));
			if (K == Engine || K == Echo)
			{
				Part->SetPitchMultiplier(Pitch);
			}
		}
	}
}

bool FTirSound::Finish(AActor* Owner)
{
	if (Record.IsEmpty() || !Parts[Engine].IsValid())
	{
		return false;
	}
	UAudioMixerBlueprintLibrary::StopRecordingOutputToAnyPath(Owner, EAudioRecordingExportType::WavFile, FPaths::GetBaseFilename(Record), FPaths::GetPath(Record));
	return true;
}
