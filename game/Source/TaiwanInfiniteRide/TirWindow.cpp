#include "TirWindow.h"

#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "GenericPlatform/GenericWindow.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"
#include "Widgets/SWindow.h"

#include "Windows/AllowWindowsPlatformTypes.h"
#include <windows.h>

DEFINE_LOG_CATEGORY_STATIC(LogTirWindow, Log, All);

namespace
{
HWND Handle = nullptr;
WNDPROC Original = nullptr;
bool bDragging = false;
bool bRight = false;  // 在畫面上按過右鍵
bool bFrame = false;  // -TirFrame=1 保留標題列
POINT Grip = {};  // 游標離視窗左上角多遠

/** 縮到最小會停止繪圖，直播就停在同一張。改為移到其他視窗後面，畫面照常輸出。 */
void Behind(HWND Window)
{
	SetWindowPos(Window, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
}

/** 自己移動視窗。交給 Windows 處理的話，按住時遊戲會停住。 */
void Grab(HWND Window)
{
	RECT Box;
	GetCursorPos(&Grip);
	GetWindowRect(Window, &Box);
	Grip = {Grip.x - Box.left, Grip.y - Box.top};
	bDragging = true;
	SetCapture(Window);
}

/** 拿掉外框，內容大小不變，放在螢幕可用範圍的正中間。 */
void Bare(HWND Window)
{
	RECT Inside;
	MONITORINFO Screen = {sizeof(Screen)};
	GetClientRect(Window, &Inside);
	GetMonitorInfoW(MonitorFromWindow(Window, MONITOR_DEFAULTTOPRIMARY), &Screen);
	const RECT& Room = Screen.rcWork;
	SetWindowLongPtrW(Window, GWL_STYLE, (GetWindowLongPtrW(Window, GWL_STYLE) & ~(WS_CAPTION | WS_THICKFRAME | WS_MAXIMIZEBOX)) | WS_POPUP);
	// 比螢幕大時靠左上角，至少看得到開頭
	SetWindowPos(Window, nullptr, FMath::Max(Room.left, (Room.left + Room.right - Inside.right) / 2), FMath::Max(Room.top, (Room.top + Room.bottom - Inside.bottom) / 2),
		Inside.right, Inside.bottom, SWP_FRAMECHANGED | SWP_NOZORDER | SWP_NOACTIVATE);
}

LRESULT CALLBACK Handler(HWND Window, UINT Message, WPARAM Wide, LPARAM Long)
{
	switch (Message)
	{
	case WM_NCLBUTTONDOWN:
		if (Wide == HTCAPTION)
		{
			Grab(Window);
			return 0;
		}
		if (Wide == HTCLOSE || Wide == HTMINBUTTON)
		{
			PostMessageW(Window, Wide == HTCLOSE ? WM_CLOSE : WM_SYSCOMMAND, Wide == HTCLOSE ? 0 : SC_MINIMIZE, 0);
			return 0;
		}
		return Wide == HTCLIENT ? CallWindowProcW(Original, Window, Message, Wide, Long) : 0;  // 不縮放，OBS 的畫面大小才不會變
	case WM_LBUTTONDOWN:
		if (!bFrame)
		{
			Grab(Window);  // 沒有標題列，按住畫面任何地方都能拖
			return 0;  // 傳給引擎的話，它會放開滑鼠，拖動就中斷
		}
		break;
	case WM_RBUTTONDOWN:
		return 0;
	case WM_RBUTTONUP:
		bRight = true;
		return 0;
	case WM_SYSKEYDOWN:
		if (Wide == VK_F4)
		{
			PostMessageW(Window, WM_CLOSE, 0, 0);  // 沒有 X 可按，Alt+F4 一定要有效
			return 0;
		}
		break;
	case WM_NCLBUTTONDBLCLK:
	case WM_NCRBUTTONDOWN:
	case WM_NCRBUTTONUP:
		return 0;
	case WM_SYSCOMMAND:
		switch (Wide & 0xFFF0)
		{
		case SC_MOVE:
		case SC_SIZE:
		case SC_MAXIMIZE:
		case SC_MOUSEMENU:
		case SC_KEYMENU:
			return 0;
		case SC_MINIMIZE:
			Behind(Window);
			return 0;
		}
		break;
	case WM_SIZE:
		if (Wide == SIZE_MINIMIZED)
		{
			// 「顯示桌面」等功能不經過上面的命令，直接縮小
			ShowWindowAsync(Window, SW_SHOWNOACTIVATE);
			Behind(Window);
			return 0;
		}
		break;
	case WM_MOUSEMOVE:
		if (bDragging)
		{
			POINT At;
			GetCursorPos(&At);
			SetWindowPos(Window, nullptr, At.x - Grip.x, At.y - Grip.y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
			return 0;
		}
		break;
	case WM_LBUTTONUP:
		if (bDragging)
		{
			bDragging = false;
			ReleaseCapture();
			return 0;
		}
		break;
	case WM_CAPTURECHANGED:
		bDragging = false;
		break;
	case WM_CANCELMODE:
		if (bDragging)
		{
			ReleaseCapture();
		}
		break;
	case WM_NCDESTROY:
		Handle = nullptr;
		bDragging = false;
		break;
	}
	return CallWindowProcW(Original, Window, Message, Wide, Long);
}
}

void TirWindow::Start()
{
	const TSharedPtr<SWindow> Window = GEngine && GEngine->GameViewport ? GEngine->GameViewport->GetWindow() : nullptr;
	const TSharedPtr<const FGenericWindow> Native = Window ? Window->GetNativeWindow() : nullptr;
	if (Handle || !Native)
	{
		return;
	}
	Handle = static_cast<HWND>(Native->GetOSWindowHandle());
	Original = reinterpret_cast<WNDPROC>(SetWindowLongPtrW(Handle, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(&Handler)));
	UE_LOG(LogTirWindow, Display, TEXT("TIR window handler=%d"), Original != nullptr);
	if (!Original)
	{
		Handle = nullptr;
		return;
	}
	FParse::Bool(FCommandLine::Get(), TEXT("TirFrame="), bFrame);
	if (!bFrame && Window->GetWindowMode() == EWindowMode::Windowed)
	{
		Bare(Handle);
	}
}

bool TirWindow::RightClicked()
{
	const bool bWas = bRight;
	bRight = false;
	return bWas;
}

void TirWindow::Quiet(void* Window)
{
	if (HWND Other = static_cast<HWND>(Window))
	{
		SetWindowLongPtrW(Other, GWL_EXSTYLE, GetWindowLongPtrW(Other, GWL_EXSTYLE) | WS_EX_NOACTIVATE);
	}
}

void TirWindow::Stop()
{
	if (Handle && IsWindow(Handle))
	{
		if (bDragging)
		{
			ReleaseCapture();
		}
		SetWindowLongPtrW(Handle, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(Original));
	}
	Handle = nullptr;
	bDragging = false;
}

#include "Windows/HideWindowsPlatformTypes.h"
