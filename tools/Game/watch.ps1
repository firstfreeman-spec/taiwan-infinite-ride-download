# 看守遊戲：當掉、卡住或停在原地時，自動重開並從原地繼續。Windows 內建的 PowerShell 就能執行。
# 放在「遊戲」資料夾裡，由啟動檔呼叫，收到的參數全部原樣交給遊戲。
# 自己按遊戲右上角的 X 關閉時不會重開。紀錄寫在上一層的「紀錄」資料夾。
$ErrorActionPreference = 'Stop'
$StartSeconds = 300    # 程式啟動後，最久多久要有第一次回報
$LoadSeconds = 180     # 載入中，最久多久要回報一次
$RideSeconds = 45      # 騎乘中，最久多久要回報一次
$StillSeconds = 300    # 有回報但里程一直不變
$bin = Join-Path $PSScriptRoot 'TaiwanInfiniteRide\Binaries\Win64'
$exe = Get-ChildItem -LiteralPath $bin -Filter 'TaiwanInfiniteRide*.exe' | Select-Object -First 1
$folder = Join-Path (Split-Path $PSScriptRoot) '紀錄'
New-Item -ItemType Directory -Force $folder | Out-Null
$state = Join-Path $folder "狀態-$PID.txt"
$log = Join-Path $folder '看守紀錄.txt'
$start = ($args | Where-Object { $_ -like '-TirStart=*' } | Select-Object -Last 1) -replace '^-TirStart=', ''
$rest = @($args | Where-Object { $_ -notlike '-TirStart=*' })
$recent = New-Object 'System.Collections.Generic.List[datetime]'

function Note([string]$text) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $text"
    Write-Host $line
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
}

$Host.UI.RawUI.WindowTitle = '無限環島 看守中（關閉這個視窗就不再自動重開）'
while ($true) {
    Remove-Item -LiteralPath $state -ErrorAction SilentlyContinue
    $line = $rest + "-TirState=`"$state`"" + '-unattended'
    if ($start) { $line += "-TirStart=$start" }
    $game = Start-Process -FilePath $exe.FullName -ArgumentList $line -PassThru
    $null = $game.Handle  # 先取得代號，結束後才讀得到結束碼
    $began = $moved = Get-Date
    $rode = $null
    $phase = ''
    $at = $start
    Note "遊戲啟動，由 $(if ($start) { $start } else { 0 }) 公尺出發"
    $why = ''
    while (!$why) {
        Start-Sleep -Seconds 2
        $ended = $game.HasExited  # 先看有沒有結束再讀狀態，才不會漏掉最後一次回報
        $now = Get-Date
        $seen = $began
        $limit = $StartSeconds
        try {
            $file = Get-Item -LiteralPath $state
            $words = (Get-Content -LiteralPath $state -Raw).Split(' ')
            if ($words.Count -eq 2) {
                if ($words[0] -eq 'riding' -and !$rode) { $rode = $moved = $now; Note "開始騎乘，載入 $([int]($now - $began).TotalSeconds) 秒" }
                if ($words[1] -ne $at -or $words[0] -ne 'riding') { $moved = $now }
                $phase, $at = $words
            }
            $seen = $file.LastWriteTime
            $limit = if ($phase -eq 'riding') { $RideSeconds } else { $LoadSeconds }
        } catch { }  # 還沒寫出，或剛好正在寫入
        if ($phase -eq 'closed') {
            if (!$game.WaitForExit(30000)) { Stop-Process -Id $game.Id -Force -ErrorAction SilentlyContinue }
            Remove-Item -LiteralPath $state -ErrorAction SilentlyContinue
            Note '遊戲正常關閉，結束看守'
            exit 0
        }
        if ($ended) { $why = "遊戲意外結束，代碼 $($game.ExitCode)" }
        elseif (($now - $seen).TotalSeconds -gt $limit) { $why = "遊戲 $limit 秒沒有回應" }
        elseif ($phase -eq 'riding' -and ($now - $moved).TotalSeconds -gt $StillSeconds) { $why = "遊戲停在原地 $StillSeconds 秒" }
    }
    if (!$game.HasExited) {
        Stop-Process -Id $game.Id -Force -ErrorAction SilentlyContinue
        $null = $game.WaitForExit(30000)
    }
    # 剛重開就又出事，可能是這個地點有問題，往前 1 公里再開始
    if ($rode -and $at) { $start = if (((Get-Date) - $rode).TotalSeconds -lt 120 -and $recent.Count) { [int]$at + 1000 } else { [int]$at } }
    elseif ($recent.Count -and !$rode) { $start = [int]$start + 1000 }  # 連載入都過不去
    $recent.Add((Get-Date))
    $often = @($recent | Where-Object { ((Get-Date) - $_).TotalMinutes -lt 10 }).Count
    # 連續出事時，最可能的原因是最近放進去的地圖更新。改名停用，要恢復就把名稱改回編號
    $update = Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot '更新') -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^\d+$' } | Sort-Object { [int]$_.Name } | Select-Object -Last 1
    if ($often % 3 -eq 0 -and $update) {
        try { Rename-Item -LiteralPath $update.FullName -NewName "停用-$($update.Name)"; Note "已停用地圖更新 $($update.Name)" } catch { Note "無法停用地圖更新 $($update.Name)" }
    }
    $wait = if ($often -ge 5) { 60 } else { 3 }
    Note "$why，$wait 秒後重開（10 分鐘內第 $often 次）"
    Start-Sleep -Seconds $wait
}
