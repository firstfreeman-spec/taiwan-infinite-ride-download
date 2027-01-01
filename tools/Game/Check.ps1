#Requires -Version 7.0
<# 啟動打包後的遊戲，跑完指定距離後檢查結果，或錄成影片。
   -Fast 是加速倍率，只適合檢查路面與載入；停頓與效能要用 1 倍量。 #>
param(
    [Parameter(Mandatory)][string]$Exe,
    [Parameter(Mandatory)][string]$Out,
    [double]$Start = 0,
    [Parameter(Mandatory)][double]$Meters,
    [double]$Fast = 1,
    [ValidateSet('counterclockwise', 'clockwise')][string]$Way = 'counterclockwise',
    [string]$Ffmpeg
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path -LiteralPath $Out).Path
$raw = Join-Path $Out 'ride.bgra'
$list = @('-ResX=1280', '-ResY=720', '-windowed', '-ForceRes', '-unattended', '-nosound', "-TirStart=$Start", "-TirMeters=$Meters", "-TirFast=$Fast", "-TirWay=$Way", "-TirFps=$(if ($Fast -gt 1) { 60 } else { 30 })", "-TirLog=`"$Out`"", "-abslog=`"$Out/game.log`"")
if ($Ffmpeg) { $list += "-TirVideo=`"$raw`"" }
$result = Join-Path $Out 'result.json'
Remove-Item -Path $result, (Join-Path $Out 'frames.csv') -ErrorAction Ignore
$game = Start-Process -FilePath $Exe -ArgumentList $list -PassThru
$gpu = @()
$limit = [Diagnostics.Stopwatch]::StartNew()
while (!$game.WaitForExit(5000)) {
    if ($limit.Elapsed.TotalSeconds -gt 300 + $Meters / 4 / [math]::Max(1, $Fast)) { $game.Kill($true); throw '逾時' }
    $value = nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits
    if ($value) { $gpu += [int]"$value".Trim() }
}
if (!(Test-Path -LiteralPath $result)) { throw "遊戲沒有跑完（結束碼 $($game.ExitCode)），請看 $Out/game.log" }
$r = Get-Content -LiteralPath $result -Raw | ConvertFrom-Json
# 路況有問題時結束碼為 2，由最後的判斷說明原因；其他不是 0 的代表沒有正常結束
if ($game.ExitCode -notin 0, 2) { throw "遊戲沒有正常結束，結束碼 $($game.ExitCode)" }
if ($r.meters -lt $Meters) { throw "只騎了 $($r.meters) m" }
Write-Output ($r | Format-List | Out-String).Trim()
if ($gpu) { Write-Output "整張顯示卡的記憶體最高 $(($gpu | Measure-Object -Maximum).Maximum) MiB（含其他程式）" }
if (!$Ffmpeg) {
    $rows = Import-Csv -LiteralPath (Join-Path $Out 'frames.csv') | Select-Object -Skip 30
    foreach ($name in 'frame_ms', 'game_ms', 'render_ms', 'gpu_ms') {
        $v = [double[]]($rows.$name) | Sort-Object
        Write-Output ("{0}: 中位 {1:n1}  99% {2:n1}  99.9% {3:n1}  最大 {4:n1}" -f $name, $v[$v.Count * 0.5], $v[$v.Count * 0.99], $v[$v.Count * 0.999], $v[-1])
    }
}
$rows = Import-Csv -LiteralPath (Join-Path $Out 'frames.csv') | Select-Object -Skip 30
if (!$rows) { throw '紀錄太少，無法判斷有沒有停車' }
if ($null -in $r.off_road, $r.blocked, $r.not_ready) { throw '結果缺少路況欄位' }
else {
    # 實際車速，不是路線的目標車速
    $slowest = ($rows.speed_kmh | ForEach-Object { [double]$_ } | Measure-Object -Minimum).Minimum
    Write-Output "最低時速 $slowest"
    if ($slowest -le 0) { throw '中途停車' }
}
if ($Ffmpeg) {
    & $Ffmpeg -v error -y -f rawvideo -pix_fmt bgra -s 1280x720 -r 30 -i $raw -c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -movflags +faststart (Join-Path $Out 'ride.mp4')
    if ($LASTEXITCODE) { throw '影片編碼失敗' }
    Remove-Item -LiteralPath $raw
}
if ($r.off_road -or $r.blocked -or $r.not_ready) { throw "未通過：離開路面 $($r.off_road) 次、前方被擋住 $($r.blocked) 次、地圖未及時載入 $($r.not_ready) 次" }
Write-Output '通過：全程在路面上，前方地圖都及時載入'
