#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "TirSky.generated.h"

class UDirectionalLightComponent;
class UExponentialHeightFogComponent;
class UInstancedStaticMeshComponent;
class UMaterialInstanceDynamic;
class UStaticMeshComponent;

/** 日夜與天氣。太陽、月亮與星星依小琉球的位置和時間計算（引擎的 CelestialVault），
    天氣改變立體雲、霧、雨和路面的濕度。直播中寫「天色.txt」與「天氣.txt」就能改，不必重開。
    天氣很耗效能，預設關閉、固定為晴：啟動時有寫 -TirWeather= 才會打開。 */
UCLASS(NotPlaceable)
class ATirSky : public AActor
{
	GENERATED_BODY()

public:
	/** 一種天氣的樣子，換天氣時每一項都慢慢變過去。 */
	struct FAir
	{
		float Cover = -0.2f;     // 雲量
		float Density = 0.008f;  // 雲的厚實程度
		float Storm = 0;         // 雲底變暗
		float Fog = 0;           // 霧的濃度，0.1 約能看到 400 m
		float Falloff = 0.2f;    // 霧隨高度變淡的速度
		float Rain = 0;          // 雨勢，0 到 1
		float Gloom = 0;         // 陰暗程度，越高越早開燈
	};

	/** 有沒有打開天氣。 */
	static bool HasWeather();

	void Open(const FString& Folder);
	/** 重讀兩個設定檔，每隔幾秒叫一次就好。 */
	void Read();
	/** Eye 為鏡頭位置，Speed 為車子的速度（cm/s）。 */
	void Step(double Seconds, const FVector& Eye, const FVector& Speed);
	/** 該開燈的程度，0 白天、1 晚上。 */
	double Dark() const;

	/** 台灣時間。 */
	FDateTime Clock() const;

	double Height = 0;  // 太陽的高度（度）
	UDirectionalLightComponent* Light() const { return Sun; }

private:
	enum class EMode : uint8 { Fixed, Real, Cycle, Clock };

	bool ReadTime(const FString& Text, bool bFirst);
	bool ReadWeather(const FString& Text, bool bFirst);
	void ChangeTo(int32 Kind, double Takes);
	void Turn();
	void Paint(double Seconds, const FVector& Eye, const FVector& Speed);
	void MakeStars();
	void Bodies(const FDateTime& Local, FVector& ToSun, FVector& ToMoon, FQuat& Stars);

	FString Folder, TimeText, WeatherText;
	EMode Mode = EMode::Real;
	FRotator Fixed = FRotator::ZeroRotator;
	double FixedHour = 7;
	double DayMinutes = 60;  // 加速時幾分鐘過完一天
	FDateTime Anchor;        // 加速是從遊戲裡的這個時間開始
	double AnchorAt = 0;
	FQuat Shown = FQuat::Identity, From = FQuat::Identity;  // 光線的方向
	double Began = 0, Takes = 0;  // Takes 為 0 表示已經跟上目標
	FQuat Placed = FQuat::Identity;
	bool bPlaced = false;

	double BodyDay = 0;  // 上次算太陽與月亮位置的時間
	double SunRa = 0, SunDec = 0, MoonRa = 0, MoonDec = 0, MoonAge = 0;

	FAir Now, Old, Goal;
	int32 Kind = 0;
	double Blend = 1, BlendTakes = 1;
	bool bWeather = false;
	bool bAuto = true;
	double Hold = 30;       // 自動換天氣時，每種平均維持幾分鐘
	double NextChange = 0;
	double Wet = 0;         // 雨停之後慢慢乾
	float MoonPower = 0.04f;  // 滿月照在地上的亮度，-TirMoon= 可以改
	float NightGlow = 0.012f;  // 沒有月亮時夜空的微光，-TirGlow= 可以改
	double Fall = 0;        // 雨滴落下的距離（m）
	FRandomStream Dice;

	UPROPERTY()
	TObjectPtr<UDirectionalLightComponent> Sun;
	UPROPERTY()
	TObjectPtr<UDirectionalLightComponent> Moon;
	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> Disc;
	UPROPERTY()
	TObjectPtr<UMaterialInstanceDynamic> DiscLook;
	UPROPERTY()
	TObjectPtr<UInstancedStaticMeshComponent> Stars;
	UPROPERTY()
	TObjectPtr<UExponentialHeightFogComponent> Fog;
	UPROPERTY()
	TObjectPtr<class USkyAtmosphereComponent> Air;
	float Blue = 0;     // 原本天空的藍
	float Greyed = 0;  // 上次設定時的陰暗程度
	UPROPERTY()
	TObjectPtr<UMaterialInstanceDynamic> Cloud;
	UPROPERTY()
	TArray<TObjectPtr<class UDecalComponent>> Films;  // 濕掉的路面：一層變深，一層變亮
	UPROPERTY()
	TArray<TObjectPtr<UMaterialInstanceDynamic>> FilmLook;
	UPROPERTY()
	TArray<TObjectPtr<UStaticMeshComponent>> Veils;  // 雨絲，由近到遠幾層圓筒
	UPROPERTY()
	TArray<TObjectPtr<UMaterialInstanceDynamic>> VeilLook;
};
