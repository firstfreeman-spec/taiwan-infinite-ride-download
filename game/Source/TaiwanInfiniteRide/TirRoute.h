#pragma once

#include "CoreMinimal.h"

/** 一條可以切換的路線和環島公路在哪裡分開、在哪裡重合（cm），由 routes.py 算好。兩段重合的路上位置與速度都相同。 */
struct FTirFork
{
	double Leave = 0, Join = 0, Main = 0;   // 在環島上的里程與全長
	double Out = 0, Back = 0, Length = 0;   // 在這條路線上的里程與全長

	/** 環島的里程換成這條路線的里程。不在重合的路上就回傳 false。 */
	bool Enter(double At, double& There) const;
	/** 這條路線的里程換回環島。 */
	bool Exit(double At, double& There) const;
};

/** 可以騎的一條路線。第 0 條是環島，其他的列在 plan.json 的 routes。 */
struct FTirRoute
{
	FString Name;
	TArray<FVector4d> Ride, Other;  // 自己與對向的行駛線：位置（cm）與速度（cm/s）
	FTirFork Fork, OtherFork;       // 環島不使用
	FString SoundFile, Hash;
	bool bGreenA = true;            // 經過紅綠燈時，A 組還是 B 組亮綠燈
};

namespace TirRoute
{
	/** 讀出 plan.json 列出的路線。讀不到的略過，環島一定在。 */
	void Load(const TSharedPtr<class FJsonObject>& Plan, const FString& Folder, const FString& Way, TArray<FTirRoute>& Routes);
	bool Line(const FString& File, TArray<FVector4d>& Out, FString* Hash = nullptr);
	/** From 路線上的里程換成 To 路線的里程。bOther 為對向。 */
	bool Shift(const TArray<FTirRoute>& Routes, int32 From, int32 To, bool bOther, double At, double& There);
	/** 線上某個里程的位置與速度。 */
	FVector4d Sample(const TArray<FVector4d>& Ride, double Step, double At);
}
