#include "TirRoute.h"

#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Misc/SecureHash.h"

DEFINE_LOG_CATEGORY_STATIC(LogTirRoute, Log, All);

namespace
{
/** 頭段與尾段各自等比例換算，兩條線的取樣間距差一點點也不會累積。 */
bool Carry(double At, double A, double B, double All, double C, double D, double Total, double& There)
{
	At = FMath::Fmod(FMath::Fmod(At, All) + All, All);
	if (At > A && At < B)
	{
		return false;
	}
	There = At <= A ? At * C / A : D + (At - B) * (Total - D) / (All - B);
	There = FMath::Fmod(There, Total);
	return true;
}
}

bool FTirFork::Enter(double At, double& There) const
{
	return Carry(At, Leave, Join, Main, Out, Back, Length, There);
}

bool FTirFork::Exit(double At, double& There) const
{
	return Carry(At, Out, Back, Length, Leave, Join, Main, There);
}

bool TirRoute::Line(const FString& File, TArray<FVector4d>& Out, FString* Hash)
{
	TArray<uint8> Bytes;
	if (!FFileHelper::LoadFileToArray(Bytes, *File, FILEREAD_Silent) || Bytes.IsEmpty() || Bytes.Num() % sizeof(FVector4d))
	{
		return false;
	}
	if (Hash)
	{
		*Hash = FMD5::HashBytes(Bytes.GetData(), Bytes.Num());
	}
	Out.SetNumUninitialized(Bytes.Num() / sizeof(FVector4d));
	FMemory::Memcpy(Out.GetData(), Bytes.GetData(), Bytes.Num());
	return true;
}

void TirRoute::Load(const TSharedPtr<FJsonObject>& Plan, const FString& Folder, const FString& Way, TArray<FTirRoute>& Routes)
{
	const FString Against = Way == TEXT("clockwise") ? TEXT("counterclockwise") : TEXT("clockwise");
	FTirRoute& Main = Routes.AddDefaulted_GetRef();
	Main.Name = TEXT("環島");
	Main.SoundFile = Folder / FString::Printf(TEXT("ride_%s.sound"), *Way);
	Line(Folder / FString::Printf(TEXT("ride_%s.bin"), *Way), Main.Ride, &Main.Hash);
	Line(Folder / FString::Printf(TEXT("ride_%s.bin"), *Against), Main.Other);
	const TArray<TSharedPtr<FJsonValue>>* List = nullptr;
	if (!Plan->TryGetArrayField(TEXT("routes"), List))
	{
		return;
	}
	const double Step = Plan->GetNumberField(TEXT("step_cm"));
	for (const TSharedPtr<FJsonValue>& Value : *List)
	{
		const TSharedPtr<FJsonObject> Item = Value->AsObject();
		const FString Key = Item->GetStringField(TEXT("key"));
		const TSharedPtr<FJsonObject> Ways = Item->GetObjectField(TEXT("ways"));
		FTirRoute One;
		One.Name = Item->GetStringField(TEXT("name"));
		One.SoundFile = Folder / FString::Printf(TEXT("ride_%s_%s.sound"), *Way, *Key);
		auto Read = [&](const FString& Which, TArray<FVector4d>& Out, FTirFork& Fork, double Around, FString* Hash)
		{
			const TSharedPtr<FJsonObject>* Data = nullptr;
			if (Around <= 0 || !Ways->TryGetObjectField(Which, Data) || !Line(Folder / FString::Printf(TEXT("ride_%s_%s.bin"), *Which, *Key), Out, Hash) || Out.Num() != int32((*Data)->GetNumberField(TEXT("samples"))))
			{
				return false;
			}
			Fork.Leave = (*Data)->GetNumberField(TEXT("leave_cm"));
			Fork.Join = (*Data)->GetNumberField(TEXT("join_cm"));
			Fork.Out = (*Data)->GetNumberField(TEXT("out_cm"));
			Fork.Back = (*Data)->GetNumberField(TEXT("back_cm"));
			Fork.Main = Around;
			Fork.Length = Out.Num() * Step;
			if (Hash)
			{
				One.bGreenA = (*Data)->GetStringField(TEXT("green")) != TEXT("B");
			}
			return Fork.Leave > 0 && Fork.Out > 0 && Fork.Join > Fork.Leave && Fork.Back > Fork.Out && Fork.Join < Fork.Main && Fork.Back < Fork.Length;
		};
		// 用到 Main 的長度，所以先算好，Routes 增加後參照會失效
		const double Ours = Routes[0].Ride.Num() * Step, Theirs = Routes[0].Other.Num() * Step;
		if (!Read(Way, One.Ride, One.Fork, Ours, &One.Hash) || !Read(Against, One.Other, One.OtherFork, Theirs, nullptr))
		{
			UE_LOG(LogTirRoute, Error, TEXT("TIR 路線 %s 的資料不完整，不能使用"), *One.Name);
			continue;
		}
		UE_LOG(LogTirRoute, Display, TEXT("TIR route %d %s length_m=%.0f leave_m=%.0f join_m=%.0f green=%s"), Routes.Num(), *One.Name, One.Fork.Length / 100, One.Fork.Leave / 100, One.Fork.Join / 100, One.bGreenA ? TEXT("A") : TEXT("B"));
		Routes.Add(MoveTemp(One));
	}
}

bool TirRoute::Shift(const TArray<FTirRoute>& Routes, int32 From, int32 To, bool bOther, double At, double& There)
{
	auto Fork = [&](int32 K) -> const FTirFork& { return bOther ? Routes[K].OtherFork : Routes[K].Fork; };
	double Main = At;
	There = At;
	return From == To || ((From == 0 || Fork(From).Exit(At, Main)) && (To == 0 ? (There = Main, true) : Fork(To).Enter(Main, There)));
}

FVector4d TirRoute::Sample(const TArray<FVector4d>& Ride, double Step, double At)
{
	const double Length = Step * Ride.Num();
	const double Where = FMath::Fmod(FMath::Fmod(At, Length) + Length, Length) / Step;
	const int32 I = FMath::Min(int32(Where), Ride.Num() - 1);
	const FVector4d& A = Ride[I];
	const FVector4d& B = Ride[(I + 1) % Ride.Num()];
	return A + (B - A) * (Where - I);
}
