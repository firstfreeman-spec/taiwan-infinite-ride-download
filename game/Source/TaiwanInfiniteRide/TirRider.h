#pragma once

#include "CoreMinimal.h"
#include "Camera/CameraTypes.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/Pawn.h"
#include "UObject/SoftObjectPath.h"
#include "TirSound.h"
#include "TirBeam.h"
#include "TirLook.h"
#include "TirPanel.h"
#include "TirRoute.h"
#include "TirRider.generated.h"

class AStaticMeshActor;
class UCameraShakeBase;
class UCineCameraComponent;
class ULensComponent;
class ULevelStreamingDynamic;
class UStaticMeshComponent;
struct FStreamableHandle;

/** 沿匯出的封閉路徑自動騎乘，並依距離載入、卸載地圖格與遠景。 */
UCLASS()
class TAIWANINFINITERIDE_API ATirRider : public APawn
{
	GENERATED_BODY()

public:
	ATirRider();
	virtual void BeginPlay() override;
	virtual void EndPlay(const EEndPlayReason::Type Reason) override;
	virtual void PossessedBy(AController* NewController) override;
	virtual void Tick(float Delta) override;

private:
	/** 遠景，或一格載入前代替用的簡化地形。 */
	struct FScenery
	{
		FSoftObjectPath Mesh;
		FVector At;
		FBox2D Area;
		double Range = 0;
		bool bStale = false;  // 有新版，等被遮住時再換
		TSharedPtr<FStreamableHandle> Load;
		TWeakObjectPtr<AStaticMeshActor> Actor;
	};

	struct FTile
	{
		FName Name;
		FBox2D Area;
		FString Root = TEXT("/Game/Map");
		FString Before;  // 新版載不出來時退回這一版
		TWeakObjectPtr<ULevelStreamingDynamic> Level;
		int32 Stand = INDEX_NONE;
		bool bWanted = false;
		bool bShown = false;
		TArray<FTransform> Lamps;   // 這一格的路燈
		TArray<FTransform> Floods;  // 這一格照地標的投射燈，X 軸是照射方向
		double Asked = 0;
		double Retry = 0;  // 這個時間之後才再試
		int32 Tries = 0;   // 連續失敗的次數
	};

	/** 車燈跟著天色亮起，前方有來車時切近燈。 */
	void Headlight(double Seconds);
	/** 天黑時讓路燈與一部分窗戶發光，並把少數幾盞真的光放在最近的路燈上。 */
	void Streetlight(double Seconds);
	void LightTile(FTile& Tile);
	void UseEngineLens(double Corner, float Bend);
	bool LoadRide();
	FVector4d Sample(double At) const;
	FVector Along(double At) const;
	const FTile* TileAt(double At) const;
	double Clear(double Need) const;
	void Place();
	void Stream();
	void Drop(FTile& Tile);
	bool Skip();
	/** 某一條線上，由 From 起連續已顯示的路程，最多查到 Need。 */
	double Clear(const TArray<FVector4d>& Line, double From, double Need) const;
	void Renew();
	void Renew(const FString& Folder, int32 Id);
	void Turn(FTile& Tile, const FString& Root);
	void Report(const TCHAR* Phase);
	int32 StreamScenery();
	int32 Growing() const;
	void Probe(double From, double To);
	void Record(double Interval);
	void Capture(int32 Width, int32 Height, const TArray<FColor>& Pixels);
	void Finish();
	void Loading(double Goal, const FString& Text);
	virtual void CalcCamera(float DeltaTime, FMinimalViewInfo& OutResult) override;
	TArray<double> Aloof;  // 檢查用的自由鏡頭（-TirView=右,前,高,轉向,俯仰）

	UPROPERTY()
	TObjectPtr<UCineCameraComponent> Camera;
	UPROPERTY()
	TObjectPtr<ULensComponent> Curve;  // 鏡頭彎曲

	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> Bike;

	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> Needle;
	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> Arms;  // 騎士的手與袖子，握著龍頭一起動
	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> Body;  // 龍頭下方的車身，不跟著轉向

	UPROPERTY()
	TObjectPtr<UStaticMeshComponent> Glass;  // 後照鏡鏡面，映出 OBS 送來的手機畫面

	UPROPERTY()
	TArray<TObjectPtr<class UMaterialInstanceDynamic>> Shines;  // 每面鏡子一份
	TArray<double> ShineWide;  // 每面鏡子的半寬

	UPROPERTY()
	TObjectPtr<class UMaterialInstanceDynamic> Lens;  // 廣角彎曲、邊緣失焦與近處的動態模糊

	void Lean(double Speed, double Seconds);
	void Mirrors();

	/** 可以騎或開的車。第 0 台是 plan.json 最外層寫的機車，其他的列在 seats。 */
	struct FSeat
	{
		FString Name, Mesh;
		bool bCar = false;
		double Side = 0, Height = 0;  // 汽車駕駛的眼睛離車道中線（往右為正）與離地幾公分
		FVector DialAt, DialOut, StemAt, StemUp;
		double DialTurn = 0;
		TArray<TArray<double>> Glass;  // 每面鏡子：中心、往外、往上與半寬
		FVector LampAt = FVector(95, 0, 98);
	};
	TArray<FSeat> Seats;
	int32 Seat = 0;
	int32 NextSeat = INDEX_NONE;  // 正在淡出，準備換成這一台
	double SeatAt = 0;
	FString SeatText;  // 上次讀到的車輛設定
	FQuat CarView = FQuat::Identity;  // 坐在車內時，視線相對於車身的方向
	UPROPERTY()
	TArray<TObjectPtr<class UStaticMesh>> SeatMeshes;  // 先全部載入，切換時才不會停頓
	UPROPERTY()
	TObjectPtr<class UPointLightComponent> CabinLamp;
	TArray<FString> SeatParts(const FSeat& One) const;
	void Board(int32 Which);
	void ReadSeat();
	void ChangeSeat();
	/** 「車速.txt」寫標準車速的百分比（30 到 150），「車流.txt」寫對向同時最多幾台（0 到 15）。沒有檔案就是預設。 */
	void ReadRoad(bool bFirst);
	void ShowPanel();

	/** 可以切換的路線。Ride、Length 與 Distance 永遠是現在這一條的，Routes[0] 是環島。
	    「路線.txt」寫路線名稱或編號；後面加「一次」為走完自動換回環島，加「馬上」為黑一下、直接到岔路口前。 */
	TArray<FTirRoute> Routes;
	int32 Route = 0;
	int32 NextRoute = INDEX_NONE;  // 已經決定要換，等騎到兩條線重合的地方
	FDateTime RouteStamp = FDateTime(0);  // 處理過的「路線.txt」。內容相同但重新寫過，也算新的一次
	int32 RouteHome = 0;           // 「一次」走完之後回到哪一條
	mutable FString RouteTold;     // 最後寫出的結果
	bool bRouteOnce = false;       // 走完一次就換回環島
	bool bRouteInside = false;     // 正在和環島不同的那一段
	double HopTo = -1;             // 「馬上」要出現在 NextRoute 的哪裡，負的為不跳
	double HopAt = 0;              // 開始等地圖的時間
	double HopDark = 0;            // 全黑之後，到這個時間才亮
	int32 HopStage = 0;            // 0 等地圖、1 正在變黑、2 已經換好，等草木長出來
	void ReadRoute(bool bFirst);
	void AskRoute(int32 Which, bool bNow);
	/** 遊戲自己改「路線.txt」，不當成新的要求。 */
	void SaveRoute(int32 Which);
	void RunRoute();
	void TakeRoute(int32 Which, double At);
	/** 寫進「路線結果.txt」，外部程式與面板由它得知進度。 */
	void TellRoute(const FString& Result) const;
	/** 現在的位置換成環島的里程，重開時由這裡接續。 */
	double MainAt() const;
	UPROPERTY()
	TArray<TObjectPtr<class UMaterialInstanceDynamic>> Signals;  // 紅綠燈的燈泡，順序同 SignalNames
	void LightSignals();
	FTirPanel Panel;
	double Pace = 1, PaceGoal = 1;  // 車速的倍數，慢慢變過去
	double Top = 1;  // 整圈最快的地方（cm/s）
	int32 Usual = 5;  // 對向車預設幾台

	/** 車禍：讀按鍵、「車禍.txt」與隨機的設定，演完後從原地附近繼續騎。 */
	void ReadCrash();
	/** bHeadOn 為對向車撞過來，否則自己摔車。現在不能演就回傳原因，可以演則為空。 */
	FString AskCrash(bool bHeadOn);
	/** 由檔案觸發的，把有沒有演寫進「車禍結果.txt」，外部程式才知道要不要重來或退款。 */
	void TellCrash(const FString& Result) const;
	void RunCrash(double Seconds, double Real);
	void EndCrash();
	FTransform OnRoad() const;
	UPROPERTY()
	TObjectPtr<class ATirCrash> Crash;
	bool bCrashAsked = false;   // 已經答應要演，還沒切鏡頭
	bool bCrashHeadOn = false;
	bool bCrashFile = false;    // 這一次由檔案觸發，演出時要回報
	double CrashClock = 0;      // 答應之後過了幾秒
	double Wobble = 0;          // 摔車前龍頭甩動幾度
	double Launch = 1;          // 重新起步，由 0 加到 1
	double CrashEvery = 0;      // 隨機發生，平均每幾分鐘一次，0 為關閉
	double NextCrash = 0;
	double NextCrashRead = 0;
	FDateTime CrashStamp = FDateTime(0);  // 處理過的「車禍.txt」
	/** 引擎的鏡頭晃動，一個用在龍頭與手，一個用在視線。 */
	UPROPERTY()
	TObjectPtr<UCameraShakeBase> GripShake;
	UPROPERTY()
	TObjectPtr<UCameraShakeBase> LookShake;
	FMinimalViewInfo Grip;
	FMinimalViewInfo Look;
	double SwayScale = 1;
	double Lower = 9;  // 攝影機掛在胸前：比眼睛低幾公分、往前幾公分、比眼睛的視線抬高幾度。照負責人 2026-12-26 的影片對準
	double Forth = 12;
	double Tilt = 3.5;
	FVector DialAt = FVector(65.5, -3, -23.5);  // 指針軸心與轉軸，預設與 bike.py 相同
	FVector DialOut = FVector(-1, 0, 1).GetSafeNormal();
	double DialTurn = 1.5;  // 每公里順時針轉幾度
	FString Phone = TEXT("Phone,Spout_OBS_Filter");  // OBS 送來手機畫面的 Spout 名稱，依序找，後者是 OBS 濾鏡的預設名稱。空字串為不接收
	int32 PhoneFlip = 0;            // 1 為左右相反，像真的鏡子
	bool bPhone = false;            // 後照鏡正映著手機畫面
	UPROPERTY()
	TObjectPtr<class ATirTraffic> Traffic;  // 對向來車
	TArray<TSharedPtr<class FJsonValue>> Vehicles;  // plan.json 列出的車款
	double Aside = 0;  // 檢查兩側景物用，向右轉幾度
	double Bank = 0;   // 過彎側傾
	double BankRate = 0;
	double Steer = 0;  // 車頭轉向
	double SteerRate = 0;
	FVector StemAt = FVector(60, 0, -52);  // 轉向柱通過的一點與方向，由 plan.json 的 steer_cm 指定
	FVector StemUp = FVector(-0.5, 0, 0.866).GetSafeNormal();

	TArray<FVector4d> Ride;  // 位置（cm）與速度（cm/s）
	TArray<FTile> Tiles;
	TMap<FIntPoint, int32> Grid;
	TArray<FScenery> Scenery;
	FString Way = TEXT("counterclockwise");
	double Step = 50;
	double Length = 0;
	double Distance = 0;
	double Travelled = 0;
	double Fast = 1;
	double Limit = 0;
	double Previous = 0;
	double Began = 0;
	double NextStream = 0;
	double Held = 0;
	double Checked = 0;
	double Opened = 0;  // 開始暖機的時間
	double Bare = 0;     // 從何時起只剩草木還在長
	double Settled = 0;  // 從何時起沒有任何待載入的東西
	double Told = 0;
	int32 LastWanting = 0;
	int32 LastPlants = 0;
	TSharedPtr<class SWidget> Screen;  // 啟動時的載入畫面
	FText Doing;
	double Done = 0;
	int32 MostShaders = 0;
	double Dial = 0;  // 儀表指針顯示的時速
	int32 Warm = 60;
	int32 Every = 1;   // 錄影時每幾格存一張
	int32 Shrink = 1;  // 錄影時寬高縮成幾分之一
	int32 Frames = 0;
	int32 Probes = 0;
	int32 OffRoad = 0;
	int32 Blocked = 0;
	int32 NotReady = 0;
	int32 Slow50 = 0;
	int32 Slow100 = 0;
	int32 Loads = 0;
	int32 Unloads = 0;
	int32 Retries = 0;
	int32 Skips = 0;
	double WorstFrame = 0;
	double WorstHeight = 0;
	double WorstLoad = 0;
	double PeakMemory = 0;
	FString LogFolder;
	FString Lines;
	TUniquePtr<FArchive> Video;
	FTirSound Sound;
	double LastSpeed = 0;
	int32 bSpout = 1;
	int32 bDlaa = 1;
	double NextSpout = 0;
	FString StateFile;  // 看守程式由這個檔案得知遊戲還活著、騎到哪裡
	double NextReport = 0;
	UPROPERTY()
	TObjectPtr<class ATirSky> Sky;  // 日夜與天氣
	UPROPERTY()
	FTirLook Style;
	UPROPERTY()
	FTirBeam Beam;
	UPROPERTY()
	TArray<TObjectPtr<class UMaterialInstanceDynamic>> Backlit;  // 儀表會亮的零件
	TArray<FLinearColor> BacklitColor;
	bool bBacklit = false;
	UPROPERTY()
	TArray<TObjectPtr<class USpotLightComponent>> Posts;
	TArray<FVector> PostAt;     // 每盞光現在放在哪一支路燈
	TArray<double> PostPart;    // 淡入淡出
	TArray<double> PostSize;    // 這盞燈的強弱，由燈具大小決定
	UPROPERTY()
	TArray<TObjectPtr<class UMaterialInstanceDynamic>> Lit;  // 順序同 LitNames
	double Night = 0;
	double NextPost = 0;
	float PostPower = 40;  // 路燈亮度（cd），-TirPost= 可以改
	float FloodPower = 14;  // 地標投射燈亮度（cd），-TirFlood= 可以改
	float CabinPower = 0.05f;  // 汽車車內微光（cd），-TirCabin= 可以改
	float DashPower = 0.02f;  // 機車儀表照在手和車頭上的微光（cd），-TirDash= 可以改
	bool bOwnShadow = true;  // 路上看得到自己和機車的影子，-TirOwnShadow=0 可以關掉
	bool bTown = false;  // 地圖現在是不是亮燈的樣子
	FString UpdateFolder;  // 直播中把新版地圖放進這裡，各格下次載入時換上
	TSet<int32> Updates;
	double NextUpdate = 0;
	FString BreakTile;  // 測試用：假裝這一格載不出來
	int32 BreakTimes = 0;
	FDelegateHandle Shot;
};

UCLASS()
class TAIWANINFINITERIDE_API ATirGameMode : public AGameModeBase
{
	GENERATED_BODY()

public:
	ATirGameMode();
};
