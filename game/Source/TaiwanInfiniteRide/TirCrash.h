#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "TirCrash.generated.h"

class ACineCameraActor;
class ATirTraffic;
class UBoxComponent;
class USkeletalMeshComponent;
class UStaticMeshComponent;

/** 車禍的電影鏡頭。騎士用引擎的布娃娃，慢動作用引擎的時間縮放，鏡頭用引擎的電影攝影機。由 TirRider 決定何時開始，演完再接回騎乘。 */
UCLASS()
class ATirCrash : public AActor
{
	GENERATED_BODY()

public:
	ATirCrash();
	/** 準備騎士與整車的模型。缺少任何一項就回傳 false，不能演車禍。 */
	bool Open(const ATirTraffic& Traffic);
	/** 切到電影鏡頭。Path 給出前方幾公分的路面位置，bHeadOn 為對撞，這時還要呼叫 Follow 直到撞上。 */
	void Begin(TFunction<FVector(double)>&& InPath, const FTransform& Bike, double InSpeed, bool bInHeadOn, const struct FPostProcessSettings& Look);
	/** 撞上之前，車子照原本的路線前進。 */
	void Follow(const FTransform& Bike, double InSpeed);
	/** 撞上或摔倒：車與人交給物理。Struck 為撞過來的車，自己摔車時為空。 */
	void Hit(USceneComponent* Struck, const FVector& Size, bool bCar);
	/** 每一格呼叫一次，Seconds 為沒有放慢的時間，Night 為天色多暗。畫面全黑、可以收場時回傳 true。 */
	bool Advance(double Seconds, double Night);
	/** 收掉人車與鏡頭，時間恢復正常。 */
	void Close();
	/** 平常騎車時，同一組人車跟著走，只留影子。用引擎的第一人稱功能：自己的鏡頭看不到，影子也不會落在自己的手和車頭上。
	    這個物件的 Owner 必須是鏡頭所在的 TirRider。沒有在騎機車時 bShow 為 false。 */
	void Shade(bool bShow, const FTransform& Bike);
	bool Playing() const { return bPlaying; }
	bool Struck() const { return bHit; }
	bool HeadOn() const { return bHeadOn; }
	bool Ending() const { return bFading; }  // 畫面正在變黑
	bool Landed() const { return bLanded; }  // 人已經摔到地上
	bool Still() const { return StillAt >= 0; }  // 人已經躺著不動，鏡頭再停留 Linger 秒才變黑
	double Linger = 4.5;  // 人不動之後，鏡頭多停留幾秒
	double Reach() const;  // 人離摔車的地方多遠（cm）
	FTransform Bike() const;
	FVector View() const;  // 鏡頭的位置，雨與霧要圍著它

private:
	UStaticMeshComponent* Part(USceneComponent* Parent);
	void Shoot(int32 Which);
	bool Sees(const FVector& From, const FVector& To, FVector& Best) const;
	FVector Subject() const;
	void Bars(bool bShow);
	void Release(const FVector& Speed, const FVector& Turn);
	void Mount();
	void Veil(bool bOn);

	UPROPERTY()
	TObjectPtr<UBoxComponent> Frame;  // 機車的物理外形，車身與車輪掛在上面
	UPROPERTY()
	TObjectPtr<USkeletalMeshComponent> Rider;
	UPROPERTY()
	TArray<TObjectPtr<UBoxComponent>> Walls;  // 撞過來的車的外形
	UPROPERTY()
	TObjectPtr<class UAnimSequence> Sit;
	UPROPERTY()
	TObjectPtr<ACineCameraActor> Eye;
	UPROPERTY()
	TObjectPtr<class UPointLightComponent> Fill;  // 夜裡補一點光，沒有路燈的地方才看得到人
	TSharedPtr<class SWidget> Black;  // 上下黑邊
	TFunction<FVector(double)> Path;
	bool bFalling = false, bLanded = false;
	bool bShade = false;  // 現在只當影子用
	double ShadeLead = 0;  // 影子往前移幾公分，騎士的頭才會在鏡頭的位置
	FTransform Seat;      // 騎士相對於車子的位置
	FTransform Origin;    // 切鏡頭時車子的位置
	FVector Aim = FVector::ZeroVector;
	FVector Stand = FVector::ZeroVector;  // 這個鏡頭的位置
	FVector Was = FVector::ZeroVector;    // 上一格人在哪裡
	double Speed = 0;
	double Clock = 0;     // 切鏡頭之後過了幾秒
	double HitAt = -1;
	double Resting = 0;   // 人連續幾秒沒有動
	double StillAt = -1;  // 撞上之後幾秒躺著不動，負的為還在動
	double Side = 1;      // 往哪一側摔
	int32 Shot = INDEX_NONE;
	bool bPlaying = false;
	bool bHeadOn = false;
	bool bHit = false;
	bool bFading = false;
};
