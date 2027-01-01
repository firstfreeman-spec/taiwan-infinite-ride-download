#pragma once

#include "CoreMinimal.h"

class SWidget;
class SWindow;

/** 用滑鼠操作的控制面板。它是疊在遊戲上的另一個視窗，不畫進遊戲畫面，所以 Spout（直播）看不到。
    每個按鈕只改「更新」資料夾裡的檔案，和手動改檔案、觀眾觸發走同一條路；檔案留著，重開後設定也留著。 */
class FTirPanel
{
public:
	~FTirPanel() { Close(); }
	/** InCars 為車名，InRoutes 為路線，第一條是環島。InChanged 在寫好檔案後呼叫，讓遊戲馬上重讀。 */
	void Open(const FString& InFolder, const TArray<FString>& InCars, const TArray<FString>& InRoutes, int32 InTraffic, TFunction<void()>&& InChanged);
	/** 每格叫一次。InNow 為顯示在最上面的現況。 */
	void Step(bool bToggle, const FString& InNow);
	void Close();
	bool Shown() const;

private:
	/** 可以拖拉的數值。File 只有一個數字時 Name 為空，否則為檔案裡的一行，例如「鏡頭.txt」「聲音.txt」。 */
	struct FKnob
	{
		FString File, Name;
		float Low = 0, High = 1, Usual = 0;
		float On = 0;  // 特效由關到開時用的值
		float Value = 0;
		bool bHeld = false;  // 正在拖，先不要被檔案的值蓋掉
	};
	struct FChoice
	{
		FString Label, Text;
	};

	void Toggle();
	void Refresh();
	FString Load(const FString& File) const;
	void Save(const FString& File, const FString& Text);
	void Tune(const FKnob& Knob);
	void Plain();
	TSharedRef<SWidget> Build();
	TSharedRef<SWidget> Head(const FString& Text) const;
	TSharedRef<SWidget> Button(const FString& Label, TFunction<bool()>&& Lit, TFunction<void()>&& Do) const;
	TSharedRef<SWidget> Choices(const FString& File, const TArray<FChoice>& List);
	TSharedRef<SWidget> Slider(int32 Which, const FString& Label, int32 Digits, const FString& Unit, bool bSwitch);
	int32 Add(const FString& File, const FString& Name, float Low, float High, float Usual, float On = 0);

	FString Folder, Live, Now, Result;
	TArray<FString> Cars, Routes;
	int32 Traffic = 5;
	TFunction<void()> Changed;
	TMap<FString, FString> Texts;  // 各檔案現在的內容
	TArray<FKnob> Knobs;
	bool bLive = false, bViewers = false;
	double NextLook = 0;
	FVector2D GameAt = FVector2D::ZeroVector;
	TSharedPtr<SWindow> Window;
};
