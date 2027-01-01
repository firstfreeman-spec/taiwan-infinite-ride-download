#include "TirLook.h"

#include "Camera/CameraComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/SkyAtmosphereComponent.h"
#include "Engine/Texture2D.h"
#include "HAL/PlatformTime.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "UObject/UObjectIterator.h"

DEFINE_LOG_CATEGORY_STATIC(LogTirLook, Log, All);

namespace
{
enum ELookItem { Bright, Lift, Vivid, Warm, Blur, Grain, Corner, Crisp, Dirt, Halo, Adapt, Haze };

struct FLookItem
{
	const TCHAR* Name;
	float Usual, Low, High;
};

// 次序同 ELookItem。預設值就是沒有這個檔案時的樣子
const FLookItem LookItems[FTirLook::Count] = {
	{TEXT("亮度"), 0, -3, 3},           // 加減幾級曝光
	{TEXT("暗部"), 0, 0, 1},            // 提亮暗處
	{TEXT("鮮豔"), 1, 0, 2},
	{TEXT("色溫"), 6500, 3000, 12000},  // 越大越暖
	{TEXT("模糊"), 0.5f, 0, 1.5f},      // 動態模糊，開場時改用 -TirBlur 的值
	{TEXT("雜訊"), 0, 0, 1},
	{TEXT("暗角"), 0.4f, 0, 1},
	{TEXT("銳利"), 0, 0, 3},
	{TEXT("灰塵"), 0, 0, 1},            // 鏡頭上的灰塵，亮光照到才看得到
	{TEXT("光暈"), 0.675f, 0, 3},
	{TEXT("適應"), 1, 0.1f, 5},         // 明暗變化時曝光跟上的快慢，越小越慢
	{TEXT("水氣"), 1, 0.2f, 40},        // 空氣裡的水氣與灰塵是引擎預設的幾倍，越大天空和遠處越白。只改大氣的參數，不是霧
};
}

bool FTirLook::Item(const FString& Name, float& Usual, float& Low, float& High)
{
	for (const FLookItem& One : LookItems)
	{
		if (Name == One.Name)
		{
			Usual = One.Usual;
			Low = One.Low;
			High = One.High;
			return true;
		}
	}
	return false;
}

void FTirLook::Open(UCameraComponent* InCamera)
{
	Camera = InCamera;
	for (int32 K = 0; K < Count; K++)
	{
		Usual[K] = LookItems[K].Usual;
	}
	if (Camera->PostProcessSettings.bOverride_MotionBlurAmount)
	{
		Usual[Blur] = Camera->PostProcessSettings.MotionBlurAmount;
	}
	for (TObjectIterator<USkyAtmosphereComponent> It; It; ++It)
	{
		if (It->GetWorld() == Camera->GetWorld())
		{
			Air = *It;
			Mist = Air->MieScatteringScale;
			Soot = Air->MieAbsorptionScale;
		}
	}
	for (int32 K = 0; K < Count; K++)
	{
		From[K] = Goal[K] = Now[K] = Usual[K];
	}
}

void FTirLook::Read(const FString& Folder, bool bFirst)
{
	FString New;
	FFileHelper::LoadFileToString(New, *(Folder / TEXT("鏡頭.txt")), FFileHelper::EHashOptions::None, FILEREAD_Silent);
	New.TrimStartAndEndInline();
	if (!Camera || New == Text)
	{
		return;
	}
	Text = New;
	float Next[Count];
	FMemory::Memcpy(Next, Usual, sizeof(Next));
	double Slow = 60;
	TArray<FString> Lines;
	Text.ParseIntoArrayLines(Lines);
	for (FString& Line : Lines)
	{
		int32 Note;
		if (Line.FindChar(TEXT('#'), Note))
		{
			Line.LeftInline(Note);
		}
		TArray<FString> Words;
		Line.ParseIntoArrayWS(Words);
		if (!Words.Num())
		{
			continue;
		}
		const bool bNumber = Words.Num() > 1 && Words[1].IsNumeric();
		if (bNumber && Words[0] == TEXT("過渡"))
		{
			Slow = FMath::Clamp(FCString::Atod(*Words[1]), 0.0, 3600.0);
			continue;
		}
		int32 K = 0;
		while (K < Count && Words[0] != LookItems[K].Name)
		{
			K++;
		}
		if (K == Count || !bNumber)
		{
			// 其他行照常使用
			UE_LOG(LogTirLook, Error, TEXT("TIR 鏡頭.txt 看不懂這一行：%s"), *Line);
			continue;
		}
		Next[K] = FMath::Clamp(FCString::Atof(*Words[1]), LookItems[K].Low, LookItems[K].High);
	}
	FMemory::Memcpy(From, Now, sizeof(From));
	FMemory::Memcpy(Goal, Next, sizeof(Goal));
	Began = FPlatformTime::Seconds();
	Takes = bFirst ? 0.001 : FMath::Max(Slow, 0.001);
	FString Said;
	for (int32 K = 0; K < Count; K++)
	{
		Said += FString::Printf(TEXT(" %s=%.3g"), LookItems[K].Name, Goal[K]);
	}
	UE_LOG(LogTirLook, Display, TEXT("TIR look seconds=%.0f%s"), bFirst ? 0 : Slow, *Said);
}

void FTirLook::Step()
{
	if (Takes <= 0 || !Camera)
	{
		return;
	}
	const double Part = FMath::Clamp((FPlatformTime::Seconds() - Began) / Takes, 0.0, 1.0);
	for (int32 K = 0; K < Count; K++)
	{
		Now[K] = Part < 1 ? FMath::Lerp(From[K], Goal[K], float(FMath::SmoothStep(0.0, 1.0, Part))) : Goal[K];
	}
	if (Part >= 1)
	{
		Takes = 0;
	}
	Apply();
}

void FTirLook::Apply()
{
	FPostProcessSettings& Post = Camera->PostProcessSettings;
	Post.bOverride_AutoExposureBias = true;
	Post.AutoExposureBias = -0.7f + Now[Bright];
	Post.bOverride_AutoExposureSpeedUp = Post.bOverride_AutoExposureSpeedDown = true;
	Post.AutoExposureSpeedUp = 3 * Now[Adapt];
	Post.AutoExposureSpeedDown = Now[Adapt];
	Post.bOverride_ColorGammaShadows = Post.bOverride_ColorSaturation = true;
	Post.ColorGammaShadows = FVector4(1, 1, 1, 1 + 0.6 * Now[Lift]);
	Post.ColorSaturation = FVector4(1, 1, 1, Now[Vivid]);
	Post.bOverride_WhiteTemp = true;
	Post.WhiteTemp = Now[Warm];
	if (Post.bOverride_MotionBlurAmount)  // 改用自寫的動態模糊時不動它
	{
		Post.MotionBlurAmount = Now[Blur];
	}
	Post.bOverride_FilmGrainIntensity = Post.bOverride_VignetteIntensity = Post.bOverride_Sharpen = Post.bOverride_BloomIntensity = true;
	Post.FilmGrainIntensity = Now[Grain];
	Post.VignetteIntensity = Now[Corner];
	Post.Sharpen = Now[Crisp];
	Post.BloomIntensity = Now[Halo];
	if (Air)
	{
		Air->SetMieScatteringScale(Mist * Now[Haze]);
		Air->SetMieAbsorptionScale(Soot * Now[Haze]);
	}
	if (Dust)
	{
		Post.bOverride_BloomDirtMask = Post.bOverride_BloomDirtMaskIntensity = Post.bOverride_BloomDirtMaskTint = true;
		Post.BloomDirtMask = Dust;
		Post.BloomDirtMaskIntensity = 20 * Now[Dirt];
		Post.BloomDirtMaskTint = FLinearColor(0.5f, 0.5f, 0.5f);
	}
}

void FTirLook::Sunset(UDirectionalLightComponent* Sun, double Height)
{
	if (!Sun)
	{
		return;
	}
	// 太陽中心在 -0.83 度時，看到的上緣剛好沒入海平面
	const double Part = FMath::SmoothStep(-0.85, 0.4, Height);
	const bool bLit = Part > 0.002, bFade = bLit && Part < 0.998;
	if (bool(Sun->LightingChannels.bChannel0) != bLit)
	{
		Sun->SetLightingChannels(bLit, false, false);  // 只關掉照在物件上的光
	}
	if (bFade && !bShade)
	{
		bShade = true;
		if (auto* Look = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Map/Material/M_SunFade.M_SunFade")))
		{
			Shade = UMaterialInstanceDynamic::Create(Look, Sun);
		}
		else
		{
			UE_LOG(LogTirLook, Warning, TEXT("TIR 沒有 M_SunFade，日落時陽光會直接熄掉"));
		}
	}
	if (Shade)
	{
		if (bFade)
		{
			Shade->SetScalarParameterValue(TEXT("Part"), Part);
		}
		UMaterialInterface* Want = bFade ? Shade.Get() : nullptr;
		if (Sun->LightFunctionMaterial != Want)
		{
			Sun->SetLightFunctionMaterial(Want);
		}
	}
}
