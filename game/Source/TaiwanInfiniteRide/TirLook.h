#pragma once

#include "CoreMinimal.h"
#include "TirLook.generated.h"

class UCameraComponent;
class UDirectionalLightComponent;
class UMaterialInstanceDynamic;
class USkyAtmosphereComponent;
class UTexture2D;

/** 鏡頭的樣子。直播中寫「更新」資料夾的「鏡頭.txt」就會慢慢變過去，不必重開。
    每行一項「名稱 數值」，沒寫的維持預設，刪掉檔案就回到預設。 */
USTRUCT()
struct FTirLook
{
	GENERATED_BODY()

	static constexpr int32 Count = 12;

	/** 查一項的預設與範圍，控制面板用。 */
	static bool Item(const FString& Name, float& Usual, float& Low, float& High);
	/** 開場叫一次。畫面設定都已經放好之後才叫，現在的動態模糊就是預設值。 */
	void Open(UCameraComponent* InCamera);
	/** 重讀設定檔，每隔幾秒叫一次就好。 */
	void Read(const FString& Folder, bool bFirst = false);
	/** 每格叫一次，沒有在變化時不做事。 */
	void Step();

	/** 太陽在地平線下時不再直接照到地面。Height 為太陽高度（度）。
	    引擎算大氣透光時沒有扣掉地球本身，日落後仍有很紅的光由地面下照上來。天空與雲不受影響。 */
	void Sunset(UDirectionalLightComponent* Sun, double Height);

	/** 鏡頭髒污的圖，用引擎附的，由 TirRider 指定。 */
	UPROPERTY()
	TObjectPtr<UTexture2D> Dust;

private:
	void Apply();

	UPROPERTY()
	TObjectPtr<UCameraComponent> Camera;
	UPROPERTY()
	TObjectPtr<USkyAtmosphereComponent> Air;
	float Mist = 0, Soot = 0;  // 引擎預設的水氣散射與吸收
	UPROPERTY()
	TObjectPtr<UMaterialInstanceDynamic> Shade;
	bool bShade = false;  // 已經找過材質
	FString Text;
	float Usual[Count] = {}, From[Count] = {}, Goal[Count] = {}, Now[Count] = {};
	double Began = 0, Takes = 0;  // Takes 為 0 表示沒有在變化
};
