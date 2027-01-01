#pragma once

#include "Components/SpotLightComponent.h"
#include "CoreMinimal.h"
#include "TirBeam.generated.h"

/** 一盞車燈：近燈照近處的路面，遠燈再加一道照得遠的光。主角與來車共用。 */
USTRUCT()
struct FTirBeam
{
	GENERATED_BODY()

	UPROPERTY()
	TObjectPtr<USpotLightComponent> Low;
	UPROPERTY()
	TObjectPtr<USpotLightComponent> High;
	bool bHigh = false;
	double Part = 0;   // 0 為近燈，1 為遠燈
	double Clear = 0;  // 前方已經淨空幾秒

	static inline float LowPower = 60, HighPower = 220;  // 亮度（cd），-TirLow= 與 -TirHigh= 可以改
	static constexpr double Dip = 15000;  // 150 m 內有對向來車就切近燈

	void Make(AActor* Owner, USceneComponent* Parent)
	{
		Low = Lamp(Owner, Parent, FRotator(-8, 0, 0), 5, 27, 6000);
		High = Lamp(Owner, Parent, FRotator(-1.2, 0, 0), 3, 13, 16000);
	}

	/** Meet 為最近的對向車還有多遠，沒有就給很大的數。Night 為天色多暗，0 白天、1 晚上。 */
	void Update(double Meet, double Night, double Seconds, const FLinearColor& Color, double Power = 1)
	{
		// 有來車馬上切近燈；錯身之後淨空一秒才切回遠燈，不會閃來閃去
		Clear = Meet < Dip ? 0 : Clear + Seconds;
		bHigh = Clear > 1;
		Part = FMath::FInterpConstantTo(Part, bHigh ? 1.0 : 0.0, Seconds, 6.0);
		for (USpotLightComponent* One : {Low.Get(), High.Get()})
		{
			const double Bright = Night * Power * (One == Low ? LowPower : HighPower * Part);
			const bool bLit = Bright > 0.05;
			if (One->IsVisible() != bLit)
			{
				One->SetVisibility(bLit);
			}
			if (bLit)
			{
				One->SetLightColor(Color);
				One->SetIntensity(Bright);
			}
		}
	}

	void Put(const FVector& At)
	{
		Low->SetRelativeLocation(At);
		High->SetRelativeLocation(At);
	}

private:
	static USpotLightComponent* Lamp(AActor* Owner, USceneComponent* Parent, const FRotator& Aim, double Inner, double Outer, double Reach)
	{
		USpotLightComponent* New = NewObject<USpotLightComponent>(Owner);
		New->SetMobility(EComponentMobility::Movable);
		New->SetupAttachment(Parent);
		New->SetRelativeRotation(Aim);
		New->IntensityUnits = ELightUnits::Candelas;
		New->SetInnerConeAngle(Inner);
		New->SetOuterConeAngle(Outer);
		New->SetAttenuationRadius(Reach);
		New->SetSourceRadius(6);
		New->SetSpecularScale(0.4f);
		New->SetCastShadows(false);  // 燈一直在動，有影子的話每一格都要重畫
		New->SetVisibility(false);
		New->RegisterComponent();
		Owner->AddInstanceComponent(New);
		return New;
	}
};
