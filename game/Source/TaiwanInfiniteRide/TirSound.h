#pragma once

#include "CoreMinimal.h"
#include "UObject/StrongObjectPtr.h"

class AActor;
class UAudioComponent;

/** 引擎、風聲、沿途環境音與車禍的聲音。平常以海浪和風為主、聽了平靜，車禍時才大聲。
    沒有音效裝置（例如 -nosound）時什麼都不做。 */
class FTirSound
{
public:
	/** 「更新」資料夾裡的設定檔，每行一個名稱與數字：開關 0 或 1，其他為百分比。沒有這個檔時是關的。 */
	static constexpr const TCHAR* File = TEXT("聲音.txt");
	static constexpr const TCHAR* Groups[] = {TEXT("海浪和風"), TEXT("蟲鳴鳥叫"), TEXT("車輛"), TEXT("車禍音效")};
	void Read(const FString& Folder);
	/** 沿路每 10 m 的環境音大小，由 export.py 產生。 */
	void Load(const FString& From);
	void Start(AActor* Owner);
	/** 地圖原點的東距與北距（公尺），用來找出漁港的位置。 */
	void Locate(double East, double North);
	/** 遊戲裡的時間（0 到 24 時）與車子的位置，決定聽得到哪些蟲鳥、離漁港多近。 */
	void Around(double InHour, const FVector& At);
	/** 每一格呼叫一次，在 Update 之前。bStill 為人已經躺著不動，Real 為沒有放慢的秒數。 */
	void Film(bool bInFilm, bool bStruck, bool bHeadOn, bool bLanded, bool bStill, bool bComing, bool bEnding, double Real);
	/** 里程（cm）、時速（km/h）、加速度（m/s²）、坡度（上坡為正）。 */
	void Update(double Distance, double Speed, double Accel, double Climb, double Seconds);
	/** 正在錄音時存檔並回傳 true。 */
	bool Finish(AActor* Owner);

private:
	enum EPart { Town, Field, Wood, Sea, Wind, Engine, Echo, Harbour, Breeze, Night, Count };
	enum EOnce { Sparrow, Swallow, Horn, HornLong, Hit, Scrape, WailA, WailB, Land, GroanA, GroanB, OnceCount };
	UAudioComponent* Make(AActor* Owner, const TCHAR* Name);
	void Fire(EOnce Which, double Loud, double Pitch = 1);
	void Birds(double Seconds);

	enum EGroup { SeaWind, Life, Ride, Bang, GroupCount };
	double Gain[GroupCount] = {1, 1, 1, 1};
	double Whole = 1;      // 面板的總音量
	bool bOn = false;      // 面板的開關
	double Open01 = 0;     // 開關慢慢變過去的程度

	TWeakObjectPtr<UAudioComponent> Parts[Count], Onces[OnceCount];
	TStrongObjectPtr<UObject> Limit;  // 限制最大音量，直播才不會破音
	TArray<FVector> Ports;  // 漁港中心（cm），Z 為半徑
	TArray<uint8> Levels;
	double Heard[5] = {};  // 目前聽到的環境音大小，跟著路段慢慢改變
	double Turns = 1700;   // 引擎每分鐘轉速
	double Load01 = 0;
	double Clock = 0;
	double Hour = 12;
	double Near = 0, Dusk = 0, Cicada = 0;  // 漁港、夜晚蟲鳴與蟬聲現在的大小
	double NextSparrow = 8, NextSwallow = 14;
	double Calm = 1;       // 環境音的大小，車禍時壓低，之後慢慢回來
	double Since = -1;     // 撞上之後幾秒（沒有放慢的時間），-1 為還沒撞上
	double Before = -1;    // 上一格的 Since
	bool bFilm = false, bLast = false, bWail = false, bDown = false, bHonked = false;
	double Moan = 0;       // Since 到這個時間就輕輕呻吟一聲
	int32 Moans = 0;       // 這次車禍呻吟了幾聲
	double Volume = 1;
	FString Record;
};
