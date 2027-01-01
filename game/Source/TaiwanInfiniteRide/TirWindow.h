#pragma once

/** 拖動、縮放或按住標題列時，Windows 會讓程式停在自己的迴圈裡，畫面跟著停。這裡改由遊戲處理。 */
namespace TirWindow
{
void Start();
void Stop();
/** 剛才在遊戲畫面上按過右鍵，問過就算處理了。 */
bool RightClicked();
/** 點這個視窗時不搶走遊戲的焦點。 */
void Quiet(void* Window);
}
