#pragma once

#include "CoreMinimal.h"

class UTextureRenderTarget2D;

/** 把畫面交給 OBS 的 Spout 來源。只在顯示卡內複製一次，不經過主記憶體。 */
namespace TirSpout
{
void Start();
void Stop();
/** 只送這個視窗的畫面。控制面板是另一個視窗，永遠不會送出去。 */
void Only(const class SWindow* Window);

/** 接收另一個程式（OBS）以 Name 送出的畫面，多個名稱以逗號分開。每格呼叫一次。沒有人送，或畫面全空時回傳 nullptr。 */
UTextureRenderTarget2D* Look(const FString& Name);
void Blind();
}
