#include "TirPanel.h"
#include "TirLook.h"
#include "TirSky.h"
#include "TirSound.h"
#include "TirWindow.h"

#include "AudioDevice.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Framework/Application/SlateApplication.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformTime.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Styling/CoreStyle.h"
#include "Widgets/Images/SImage.h"
#include "Widgets/Input/SButton.h"
#include "Widgets/Input/SCheckBox.h"
#include "Widgets/Input/SSlider.h"
#include "Widgets/Layout/SBox.h"
#include "Widgets/Layout/SScrollBox.h"
#include "Widgets/Layout/SWrapBox.h"
#include "Widgets/SBoxPanel.h"
#include "Widgets/SOverlay.h"
#include "Widgets/SWindow.h"
#include "Widgets/Text/STextBlock.h"

DEFINE_LOG_CATEGORY_STATIC(LogTirPanel, Log, All);

namespace
{
constexpr float PanelWide = 400, PanelHigh = 860;
const FLinearColor PanelBack(0.010f, 0.013f, 0.017f), PanelTeal(0.03f, 0.42f, 0.36f), PanelGray(0.10f, 0.11f, 0.12f), PanelPale(0.45f, 0.48f, 0.50f);
const TCHAR* const LensFile = TEXT("鏡頭.txt");
const TCHAR* const PaceFile = TEXT("車速.txt");
const TCHAR* const CrowdFile = TEXT("車流.txt");
const TCHAR* const CrashFile = TEXT("車禍結果.txt");
const TCHAR* const RouteFile = TEXT("路線.txt");
const TCHAR* const RoutedFile = TEXT("路線結果.txt");

FSlateFontInfo PanelFont(int32 Size)
{
	return FCoreStyle::GetDefaultFontStyle("Regular", Size);
}

FString FirstWord(const FString& Line)
{
	TArray<FString> Words;
	Line.ParseIntoArrayWS(Words);
	return Words.Num() ? Words[0] : FString();
}

TSharedPtr<SWindow> GameWindow()
{
	return GEngine && GEngine->GameViewport ? GEngine->GameViewport->GetWindow() : nullptr;
}
}

int32 FTirPanel::Add(const FString& File, const FString& Name, float Low, float High, float Usual, float On)
{
	return Knobs.Add({File, Name, Low, High, Usual, On, Usual});
}

void FTirPanel::Open(const FString& InFolder, const TArray<FString>& InCars, const TArray<FString>& InRoutes, int32 InTraffic, TFunction<void()>&& InChanged)
{
	Folder = InFolder;
	Cars = InCars;
	Routes = InRoutes;
	Traffic = InTraffic;
	Changed = MoveTemp(InChanged);
	// 更新 → 遊戲 → 第4階段 → 試玩版 → TaiwanInfiniteRide
	Live = Folder / TEXT("../../../../直播互動");
	FParse::Value(FCommandLine::Get(), TEXT("TirLive="), Live);
	FPaths::CollapseRelativeDirectories(Live);
}

bool FTirPanel::Shown() const
{
	return Window && Window->IsVisible();
}

FString FTirPanel::Load(const FString& File) const
{
	FString Text;
	FFileHelper::LoadFileToString(Text, *(Folder / File), FFileHelper::EHashOptions::None, FILEREAD_Silent);
	return Text;
}

void FTirPanel::Save(const FString& File, const FString& Text)
{
	// 先寫到旁邊再改名，別的程式才不會讀到一半
	const FString To = Folder / File, Part = To + TEXT(".panel.tmp");
	IFileManager::Get().MakeDirectory(*Folder, true);
	const bool bOk = FFileHelper::SaveStringToFile(Text, *Part, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM) && IFileManager::Get().Move(*To, *Part, true, true);
	UE_LOG(LogTirPanel, Display, TEXT("TIR panel %s=%s ok=%d"), *File, *Text.Replace(TEXT("\n"), TEXT(" | ")), bOk);
	Result = bOk ? FString() : FString::Printf(TEXT("寫不進 %s，設定沒有改變"), *File);
	Changed();
	NextLook = 0;
}

/** 只改自己那一行，其他內容與說明保留。 */
void FTirPanel::Tune(const FKnob& Knob)
{
	if (Knob.Name.IsEmpty())
	{
		Save(Knob.File, FString::FromInt(FMath::RoundToInt(Knob.Value)));
		return;
	}
	TArray<FString> Lines;
	Load(Knob.File).ParseIntoArrayLines(Lines, false);
	auto Put = [&Lines](const FString& Name, const FString& Number)
	{
		const FString Line = Name + TEXT(" ") + Number;
		for (FString& One : Lines)
		{
			if (FirstWord(One) == Name)
			{
				int32 Note;
				One = One.FindChar(TEXT('#'), Note) ? Line + TEXT("  ") + One.Mid(Note) : Line;
				return;
			}
		}
		Lines.Add(Line);
	};
	if (Knob.File == LensFile)
	{
		Put(TEXT("過渡"), TEXT("2"));  // 用滑鼠調整時要馬上看到
	}
	Put(Knob.Name, FString::Printf(TEXT("%.*f"), Knob.High > 1000 ? 0 : 3, Knob.Value));
	Save(Knob.File, FString::Join(Lines, TEXT("\n")));
}

/** 鏡頭與特效回到預設，說明文字留著。 */
void FTirPanel::Plain()
{
	TArray<FString> Lines;
	Load(LensFile).ParseIntoArrayLines(Lines, false);
	Lines.RemoveAll([this](const FString& Line)
	{
		const FString Word = FirstWord(Line);
		return Knobs.ContainsByPredicate([&Word](const FKnob& One) { return !One.Name.IsEmpty() && One.File == LensFile && One.Name == Word; });
	});
	Save(LensFile, FString::Join(Lines, TEXT("\n")));
}

/** 檔案可能由觀眾觸發、按鍵或記事本改過，面板顯示的以檔案為準。 */
void FTirPanel::Refresh()
{
	Texts.Reset();
	for (const TCHAR* File : {TEXT("天氣.txt"), TEXT("天色.txt"), TEXT("車輛.txt"), LensFile, PaceFile, CrowdFile, CrashFile, RouteFile, RoutedFile, FTirSound::File})
	{
		Texts.Add(File, Load(File).TrimStartAndEnd());
	}
	for (FKnob& Knob : Knobs)
	{
		if (Knob.bHeld)
		{
			continue;
		}
		FString Number = Texts[Knob.File];
		if (!Knob.Name.IsEmpty())
		{
			TArray<FString> Lines;
			Number.ParseIntoArrayLines(Lines);
			Number.Reset();
			for (const FString& Line : Lines)
			{
				TArray<FString> Words;
				Line.ParseIntoArrayWS(Words);
				Number = Words.Num() > 1 && Words[0] == Knob.Name ? Words[1] : Number;
			}
		}
		Knob.Value = Number.IsEmpty() ? Knob.Usual : FMath::Clamp(FCString::Atof(*Number), Knob.Low, Knob.High);
	}
	bLive = IFileManager::Get().DirectoryExists(*Live);
	bViewers = bLive && !IFileManager::Get().FileExists(*(Live / TEXT("stop.txt")));
}

TSharedRef<SWidget> FTirPanel::Head(const FString& Text) const
{
	return SNew(SBox).Padding(FMargin(0, 12, 0, 4))
	[
		SNew(STextBlock).Font(PanelFont(11)).ColorAndOpacity(FLinearColor(0.35f, 0.85f, 0.75f)).Text(FText::FromString(Text))
	];
}

TSharedRef<SWidget> FTirPanel::Button(const FString& Label, TFunction<bool()>&& Lit, TFunction<void()>&& Do) const
{
	return SNew(SButton)
		.IsFocusable(false)
		.ContentPadding(FMargin(10, 5))
		.ButtonColorAndOpacity_Lambda([Lit = MoveTemp(Lit)] { return FSlateColor(Lit() ? PanelTeal * 2.2f : PanelGray * 3); })
		.OnClicked_Lambda([Do = MoveTemp(Do)] { Do(); return FReply::Handled(); })
		[
			SNew(STextBlock).Font(PanelFont(10)).ColorAndOpacity(FLinearColor::White).Text(FText::FromString(Label))
		];
}

/** 一排按鈕，和檔案的第一個字相同的那個亮起來。 */
TSharedRef<SWidget> FTirPanel::Choices(const FString& File, const TArray<FChoice>& List)
{
	TSharedRef<SWrapBox> Row = SNew(SWrapBox).UseAllottedSize(true).InnerSlotPadding(FVector2D(5, 5));
	for (const FChoice& One : List)
	{
		Row->AddSlot()
		[
			Button(One.Label, [this, File, Word = FirstWord(One.Text)] { const FString* Text = Texts.Find(File); return Text && FirstWord(*Text) == Word; },
				[this, File, Text = One.Text] { Save(File, Text); })
		];
	}
	return Row;
}

/** 名稱、拉桿、數字；bSwitch 時前面多一個開關。放開滑鼠才寫檔。 */
TSharedRef<SWidget> FTirPanel::Slider(int32 Which, const FString& Label, int32 Digits, const FString& Unit, bool bSwitch)
{
	TSharedRef<SHorizontalBox> Row = SNew(SHorizontalBox);
	if (bSwitch)
	{
		Row->AddSlot().AutoWidth().VAlign(VAlign_Center).Padding(0, 0, 6, 0)
		[
			SNew(SCheckBox).IsFocusable(false)
			.IsChecked_Lambda([this, Which] { return Knobs[Which].Value > 0.001f ? ECheckBoxState::Checked : ECheckBoxState::Unchecked; })
			.OnCheckStateChanged_Lambda([this, Which](ECheckBoxState State)
			{
				FKnob& Knob = Knobs[Which];
				if (State != ECheckBoxState::Checked)
				{
					Knob.On = Knob.Value;  // 再打開時回到原本的程度
				}
				Knob.Value = State == ECheckBoxState::Checked ? Knob.On : 0;
				Tune(Knob);
			})
		];
	}
	Row->AddSlot().AutoWidth().VAlign(VAlign_Center)
	[
		SNew(SBox).WidthOverride(bSwitch ? 64 : 86)[SNew(STextBlock).Font(PanelFont(10)).Text(FText::FromString(Label))]
	];
	Row->AddSlot().FillWidth(1).VAlign(VAlign_Center)
	[
		SNew(SSlider).IsFocusable(false).PreventThrottling(true)
		.MinValue(Knobs[Which].Low).MaxValue(Knobs[Which].High)
		.Value_Lambda([this, Which] { return Knobs[Which].Value; })
		.OnMouseCaptureBegin_Lambda([this, Which] { Knobs[Which].bHeld = true; })
		.OnValueChanged_Lambda([this, Which](float Value) { Knobs[Which].Value = Value; })
		.OnMouseCaptureEnd_Lambda([this, Which] { Knobs[Which].bHeld = false; Tune(Knobs[Which]); })
	];
	Row->AddSlot().AutoWidth().VAlign(VAlign_Center).Padding(8, 0, 0, 0)
	[
		SNew(SBox).WidthOverride(58)
		[
			SNew(STextBlock).Font(PanelFont(10)).ColorAndOpacity(PanelPale)
			.Text_Lambda([this, Which, Digits, Unit] { return FText::FromString(FString::Printf(TEXT("%.*f%s"), Digits, Knobs[Which].Value, *Unit)); })
		]
	];
	return SNew(SBox).Padding(FMargin(0, 3))[Row];
}

TSharedRef<SWidget> FTirPanel::Build()
{
	TSharedRef<SScrollBox> List = SNew(SScrollBox);
	auto Put = [&List](const TSharedRef<SWidget>& One) { List->AddSlot()[One]; };
	auto Note = [this](TFunction<FString()>&& Say)
	{
		return SNew(STextBlock).Font(PanelFont(9)).ColorAndOpacity(PanelPale).AutoWrapText(true).Text_Lambda([Say = MoveTemp(Say)] { return FText::FromString(Say()); });
	};
	Knobs.Reset();

	Put(Note([this] { return Now; }));

	if (ATirSky::HasWeather())
	{
		Put(Head(TEXT("天氣")));
		Put(Choices(TEXT("天氣.txt"), {{TEXT("自動"), TEXT("自動 30")}, {TEXT("晴"), TEXT("晴 20")}, {TEXT("多雲"), TEXT("多雲 20")}, {TEXT("陰"), TEXT("陰 20")}, {TEXT("雨"), TEXT("雨 20")}, {TEXT("霧"), TEXT("霧 20")}}));
	}

	Put(Head(TEXT("時間")));
	Put(Choices(TEXT("天色.txt"), {{TEXT("真實時間"), TEXT("真實 20")}, {TEXT("一小時一天"), TEXT("加速 60 20")}, {TEXT("清晨"), TEXT("dawn 20")}, {TEXT("上午"), TEXT("9:00 20")}, {TEXT("中午"), TEXT("12:00 20")},
		{TEXT("下午"), TEXT("15:30 20")}, {TEXT("黃昏"), TEXT("dusk 20")}, {TEXT("晚上"), TEXT("21:00 20")}}));

	Put(Head(TEXT("車輛")));
	TArray<FChoice> Seats;
	for (const FString& Car : Cars)
	{
		Seats.Add({Car, Car});
	}
	Put(Choices(TEXT("車輛.txt"), Seats));

	if (Routes.Num() > 1)
	{
		Put(Head(TEXT("路線")));
		TSharedRef<SWrapBox> Row = SNew(SWrapBox).UseAllottedSize(true).InnerSlotPadding(FVector2D(5, 5));
		auto Pick = [&](const FString& Label, const FString& Text)
		{
			Row->AddSlot()[Button(Label, [this, Text] { const FString* Said = Texts.Find(RouteFile); return Said && (Said->IsEmpty() ? Routes[0] : *Said) == Text; }, [this, Text] { Save(RouteFile, Text); })];
		};
		Pick(Routes[0], Routes[0]);
		for (int32 K = 1; K < Routes.Num(); K++)
		{
			Pick(Routes[K] + TEXT("：每圈都去"), Routes[K]);
			Pick(Routes[K] + TEXT("：下次經過去一次"), Routes[K] + TEXT(" 一次"));
			Pick(Routes[K] + TEXT("：馬上去一次"), Routes[K] + TEXT(" 一次 馬上"));
		}
		Put(Row);
		Put(Note([this] { const FString* Said = Texts.Find(RoutedFile); return Said && !Said->IsEmpty() ? TEXT("路線：") + *Said : FString(TEXT("騎到岔路口會直接轉進去，畫面不中斷")); }));
	}

	Put(Head(TEXT("行駛")));
	Put(Slider(Add(PaceFile, FString(), 30, 150, 100), TEXT("行駛速度"), 0, TEXT(" %"), false));
	Put(Slider(Add(CrowdFile, FString(), 0, 15, Traffic), TEXT("對向車數量"), 0, TEXT(" 台"), false));

	Put(Head(TEXT("聲音")));
	const int32 Main = Add(FTirSound::File, TEXT("開關"), 0, 1, 0, 1);
	Put(SNew(SCheckBox).IsFocusable(false)
		.IsChecked_Lambda([this, Main] { return Knobs[Main].Value > 0.5f ? ECheckBoxState::Checked : ECheckBoxState::Unchecked; })
		.OnCheckStateChanged_Lambda([this, Main](ECheckBoxState State) { Knobs[Main].Value = State == ECheckBoxState::Checked ? 1 : 0; Tune(Knobs[Main]); })
		[
			SNew(STextBlock).Font(PanelFont(10)).Text_Lambda([this, Main] { return Knobs[Main].Value > 0.5f ? INVTEXT("遊戲聲音：開（直播也聽得到）") : INVTEXT("遊戲聲音：關"); })
		]);
	Put(Slider(Add(FTirSound::File, TEXT("總音量"), 0, 150, 100), TEXT("總音量"), 0, TEXT(" %"), false));
	for (const TCHAR* Name : FTirSound::Groups)
	{
		Put(Slider(Add(FTirSound::File, Name, 0, 200, 100, 100), Name, 0, TEXT(" %"), true));
	}
	Put(Note([] { return GEngine && GEngine->GetMainAudioDeviceRaw() ? FString() : FString(TEXT("這次啟動時加了 -nosound，要拿掉後重開遊戲才會有聲音")); }));

	Put(Head(TEXT("手動觸發")));
	TSharedRef<SWrapBox> Acts = SNew(SWrapBox).UseAllottedSize(true).InnerSlotPadding(FVector2D(5, 5));
	for (const TCHAR* Act : {TEXT("摔車"), TEXT("對撞")})
	{
		Acts->AddSlot()[Button(Act, [] { return false; }, [this, Act]
		{
			IFileManager::Get().Delete(*(Folder / CrashFile), false, true, true);  // 只顯示這一次的結果
			Save(TEXT("車禍.txt"), Act);
		})];
	}
	Put(Acts);
	Put(Note([this] { const FString* Said = Texts.Find(CrashFile); return Said && !Said->IsEmpty() ? TEXT("車禍：") + *Said : FString(TEXT("車禍只有騎機車時會演出")); }));

	Put(Head(TEXT("觀眾觸發")));
	Put(SNew(SCheckBox).IsFocusable(false)
		.IsEnabled_Lambda([this] { return bLive; })
		.IsChecked_Lambda([this] { return bViewers ? ECheckBoxState::Checked : ECheckBoxState::Unchecked; })
		.OnCheckStateChanged_Lambda([this](ECheckBoxState State)
		{
			// 和「全部停用.bat」「恢復.bat」相同
			const FString Stop = Live / TEXT("stop.txt");
			const bool bOk = State == ECheckBoxState::Checked ? IFileManager::Get().Delete(*Stop, false, true, true) : FFileHelper::SaveStringToFile(FString(), *Stop);
			Result = bOk ? FString() : FString(TEXT("觀眾觸發的開關沒有改成功"));
			UE_LOG(LogTirPanel, Display, TEXT("TIR panel viewers=%d ok=%d"), State == ECheckBoxState::Checked, bOk);
			NextLook = 0;
		})
		[
			SNew(STextBlock).Font(PanelFont(10)).Text_Lambda([this] { return !bLive ? INVTEXT("找不到「直播互動」資料夾") : bViewers ? INVTEXT("允許觀眾用點數和斗內觸發") : INVTEXT("已停用全部觀眾觸發"); })
		]);

	// 名稱、範圍與預設都由 TirLook 提供，兩邊不會不同
	auto Look = [this](const TCHAR* Name, float On)
	{
		float Usual = 0, Low = 0, Top = 1;
		ensure(FTirLook::Item(Name, Usual, Low, Top));
		return Add(LensFile, Name, Low, Top, Usual, Usual > 0 ? Usual : On);
	};
	Put(Head(TEXT("特效開關")));
	const TPair<const TCHAR*, float> Effects[] = {{TEXT("模糊"), 0.5f}, {TEXT("光暈"), 0.5f}, {TEXT("暗角"), 0.5f}, {TEXT("雜訊"), 0.3f}, {TEXT("銳利"), 0.5f}, {TEXT("灰塵"), 0.3f}};
	for (const TPair<const TCHAR*, float>& One : Effects)
	{
		Put(Slider(Look(One.Key, One.Value), One.Key, 2, FString(), true));
	}
	Put(Head(TEXT("鏡頭")));
	for (const TCHAR* Name : {TEXT("亮度"), TEXT("暗部"), TEXT("鮮豔"), TEXT("色溫"), TEXT("水氣"), TEXT("適應")})
	{
		Put(Slider(Look(Name, 0), Name, FString(Name) == TEXT("色溫") ? 0 : 2, FString(), false));
	}
	Put(SNew(SBox).HAlign(HAlign_Left).Padding(FMargin(0, 6))[Button(TEXT("特效和鏡頭回到預設"), [] { return false; }, [this] { Plain(); })]);

	Put(SNew(STextBlock).Font(PanelFont(10)).ColorAndOpacity(FLinearColor(1, 0.35f, 0.25f)).AutoWrapText(true).Text_Lambda([this] { return FText::FromString(Result); }));
	Put(Note([] { return FString(TEXT("按 P 或在遊戲畫面上按右鍵，打開或收起。觀眾看不到這個面板。")); }));

	return SNew(SOverlay)
		+ SOverlay::Slot()[SNew(SImage).Image(FCoreStyle::Get().GetBrush("GenericWhiteBox")).ColorAndOpacity(PanelBack)]
		+ SOverlay::Slot().Padding(FMargin(14, 8))[List];
}

void FTirPanel::Toggle()
{
	const TSharedPtr<SWindow> Game = GameWindow();
	if (Shown())
	{
		Window->HideWindow();
		for (FKnob& Knob : Knobs)
		{
			Knob.bHeld = false;
		}
		UE_LOG(LogTirPanel, Display, TEXT("TIR panel shown=0"));
		return;
	}
	if (!Game || !Game->GetNativeWindow())
	{
		return;
	}
	NextLook = 0;
	if (!Window)
	{
		const FSlateRect Room = FSlateApplication::Get().GetWorkArea(Game->GetRectInScreen());
		const float Scale = FMath::Max(Game->GetDPIScaleFactor(), 1.0f);
		const FVector2D Size(PanelWide, FMath::Min(PanelHigh, (Room.Bottom - Room.Top) / Scale - 40));
		Window = SNew(SWindow)
			.Title(INVTEXT("控制面板（觀眾看不到）"))
			.ClientSize(Size)
			.AutoCenter(EAutoCenter::None)
			.SizingRule(ESizingRule::FixedSize)
			.SupportsMaximize(false)
			.SupportsMinimize(false)
			.FocusWhenFirstShown(false)
			.ActivationPolicy(EWindowActivationPolicy::Never)
			[Build()];
		Window->SetRequestDestroyWindowOverride(FRequestDestroyWindowOverride::CreateLambda([this](const TSharedRef<SWindow>&) { if (Shown()) { Toggle(); } }));
		FSlateApplication::Get().AddWindowAsNativeChild(Window.ToSharedRef(), Game.ToSharedRef(), false);
		TirWindow::Quiet(Window->GetNativeWindow()->GetOSWindowHandle());
	}
	// 每次打開都放在遊戲畫面右上角，超出螢幕時往回移
	const FSlateRect Box = Game->GetClientRectInScreen(), Room = FSlateApplication::Get().GetWorkArea(Box);
	const FVector2D Size = Window->GetSizeInScreen();
	Window->MoveWindowTo(FVector2D(FMath::Clamp(Box.Right - Size.X - 12, Room.Left, FMath::Max(Room.Left, Room.Right - Size.X)),
		FMath::Clamp(Box.Top + 12, Room.Top, FMath::Max(Room.Top, Room.Bottom - Size.Y))));
	GameAt = Game->GetPositionInScreen();
	Refresh();
	Window->ShowWindow();
	UE_LOG(LogTirPanel, Display, TEXT("TIR panel shown=1"));
}

void FTirPanel::Step(bool bToggle, const FString& InNow)
{
	if (bToggle)
	{
		Toggle();
	}
	if (!Shown())
	{
		return;
	}
	Now = InNow;
	const double Time = FPlatformTime::Seconds();
	if (Time >= NextLook)
	{
		NextLook = Time + 1;
		Refresh();
	}
	const TSharedPtr<SWindow> Game = GameWindow();
	if (!Game)
	{
		return;
	}
	// 拖動遊戲時面板跟著走
	const FVector2D At = Game->GetPositionInScreen();
	if (At != GameAt)
	{
		Window->MoveWindowTo(FVector2D(Window->GetPositionInScreen()) + At - GameAt);
		GameAt = At;
	}
	// 點過面板後把按鍵還給遊戲，V、C、X、P 才繼續有效
	FSlateApplication& Slate = FSlateApplication::Get();
	const TSharedPtr<SWidget> Focused = Slate.GetKeyboardFocusedWidget();
	if (Focused && Slate.GetPressedMouseButtons().IsEmpty() && Slate.FindWidgetWindow(Focused.ToSharedRef()) == Window)
	{
		Slate.SetAllUserFocusToGameViewport();
	}
}

void FTirPanel::Close()
{
	if (Window && FSlateApplication::IsInitialized())
	{
		Window->SetRequestDestroyWindowOverride(FRequestDestroyWindowOverride());
		FSlateApplication::Get().DestroyWindowImmediately(Window.ToSharedRef());
	}
	Window.Reset();
}
