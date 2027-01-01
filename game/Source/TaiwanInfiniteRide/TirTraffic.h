#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "TirBeam.h"
#include "TirTraffic.generated.h"

class UStaticMesh;
class UStaticMeshComponent;
class UMaterialInstanceDynamic;

/** 對向來車：沿著另一個方向的行駛線騎過來，錯身之後移到前方遠處再來一次。車款列在 plan.json 的 traffic，沒有就不出現。 */
UCLASS()
class ATirTraffic : public AActor
{
	GENERATED_BODY()

public:
	ATirTraffic();
	/** Listed 為 plan.json 的 traffic。Line 為對向的行駛線，位置（cm）與速度（cm/s）。回傳可用的車款數。 */
	int32 Open(const TArray<TSharedPtr<class FJsonValue>>& Listed, TArray<FVector4d>&& Line, double InStep, int32 Count);
	/** 前方同時最多幾台（0 到 15），越多排得越密。減少時，看得到的先騎完，遠處的直接拿掉。 */
	void Crowd(int32 Count);
	int32 Crowd() const { return Most; }
	/** Shown 回答某個位置的地圖是否已經顯示。Fast 為檢查用的加速倍數。 */
	void Advance(const FVector& Me, double Seconds, double Fast, TFunctionRef<bool(const FVector&)> Shown);
	/** 主角換路線時，對向的行駛線跟著換。Shift 把舊線的里程換成新線的，換不過去的車拿掉。 */
	void Reroute(const TArray<FVector4d>& Line, TFunctionRef<bool(double, double&)> Shift);
	/** 換線會不會讓看得到的車突然消失。 */
	bool Stranded(TFunctionRef<bool(double, double&)> Shift) const;
	double Meet = MAX_dbl;  // 前方最近一台來車還有多遠（cm）
	double Night = 0;       // 天色多暗，決定車燈亮不亮
	int32 Passed = 0;

	/** 演車禍用：自己這台機車從旁邊看的樣子，與來車的機車相同。 */
	bool Scooter(TArray<TPair<UStaticMesh*, FTransform>>& Parts) const;
	/** 挑一台前方 Near 到 Far 之間、看得到的來車，讓它轉進主角的車道。bCarOnly 為只挑汽車。 */
	bool Grab(double Near, double Far, bool bCarOnly);
	/** 挑中的車已經撞上，開始煞停。 */
	void Struck() { bStruck = true; }
	/** 演完了，挑中的車離開畫面。 */
	void Release();
	/** 讓附近的車先離開，趁切換鏡頭時呼叫。 */
	void Empty(double Range);
	/** 演車禍時，除了撞上的那台，還有沒有看得到的車正往這裡開過來，而且已經在 Range（cm）以內。 */
	bool Coming(double Range) const;
	double Halt = 0;  // 演車禍時，來車在主角前方幾公分停下來等，0 為不用停
	USceneComponent* Aimed() const { return Aim == INDEX_NONE ? nullptr : Rides[Aim].Frame; }
	FVector AimedSize() const;
	bool AimedCar() const { return Aim != INDEX_NONE && !Kinds[Rides[Aim].Kind].bLean; }
	double AimGap = MAX_dbl;  // 挑中的車還有多遠（cm）
	double Nearby = MAX_dbl;  // 前後兩台車身之間最近曾到多少（cm），檢查有沒有撞在一起

private:
	struct FWheel
	{
		UStaticMesh* Mesh = nullptr;
		FVector At = FVector::ZeroVector;
		double Radius = 21;
		bool bSteer = false;
		bool bFlip = false;  // 左右共用同一個車輪模型時，另一邊轉半圈
	};
	struct FKind
	{
		UStaticMesh* Body = nullptr;
		UStaticMesh* Rider = nullptr;
		TArray<FWheel> Wheels;
		double Long = 190;      // 車長
		double Base = 133;      // 軸距
		double Share = 1;       // 出現的比重
		FVector2D Pace = FVector2D(0.85, 1.12);  // 比標準車速快或慢多少
		FVector2D Side = FVector2D(-20, 55);     // 靠路邊多少（cm）
		FVector Lamp = FVector::ZeroVector;      // 頭燈的位置
		bool bLean = true;      // 機車往內傾，汽車的車身往外側一點
	};
	struct FRide
	{
		USceneComponent* Frame = nullptr;       // 著地的底，車輪掛在這裡
		UStaticMeshComponent* Body = nullptr;
		UStaticMeshComponent* Rider = nullptr;
		TArray<UStaticMeshComponent*> Wheels;
		TArray<TPair<UMaterialInstanceDynamic*, bool>> Glows;  // 會發光的零件，true 為頭燈
		int32 Kind = 0;
		double At = -1;  // 在對向行駛線上的位置，小於 0 為還沒安排
		double Room = -1;  // 要與最遠一台相隔多少，小於 0 為還沒決定
		double Pace = 1;
		double Side = 0;
		double Speed = 0;
		double Spin = 0;  // 走過的距離，換算成各輪的轉角
		double Bank = 0;
		double BankRate = 0;
		double Nod = 0;
		double NodRate = 0;
		double Gap = MAX_dbl;  // 還有多遠才錯身
	};
	int32 Aim = INDEX_NONE;
	bool bStruck = false;
	double AimSide = 0;
	double AimYaw = 0;
	double AimRise = 0;
	FVector4d Sample(double At) const;
	UStaticMeshComponent* Part(USceneComponent* Parent);
	void AddRide();
	void Dress(FRide& Ride);
	void Shine(FRide& Ride, double Gap, bool bSeen, double Seconds);

	UPROPERTY()
	TArray<TObjectPtr<UStaticMesh>> Kept;  // 換車款時才不會被回收
	UPROPERTY()
	TArray<FTirBeam> Beams;  // 與 Rides 相同順序
	UPROPERTY()
	TObjectPtr<class UMaterialInterface> HeadGlow;
	UPROPERTY()
	TObjectPtr<class UMaterialInterface> TailGlow;
	TArray<FKind> Kinds;
	TArray<FRide> Rides;
	TArray<FVector4d> Way;
	int32 Most = 0;    // 同時最多幾台
	int32 Wheels = 0;  // 輪子最多的車款有幾個
	double Step = 50;
	double Length = 0;
	FRandomStream Dice;
};
