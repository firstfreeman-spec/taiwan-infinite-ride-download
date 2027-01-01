#Requires -Version 7.0
<# 把 Build.ps1 -Player 的成品整理成可以交給玩家的資料夾與 zip。只複製名單上的東西，不上傳。
   ./tools/Game/Player.ps1 -Package <-Work>/PackagePlayer/Windows -Island <小島資料夾>/island.json -Out <新的資料夾> #>
param(
    [Parameter(Mandatory)][string]$Package,
    [Parameter(Mandatory)][string]$Island,  # 這一版遊戲用的 island.json，ODbL 要求一併提供
    [Parameter(Mandatory)][string]$Out
)
$ErrorActionPreference = 'Stop'
$texts = Join-Path $PSScriptRoot 'player'
if (!(Test-Path -LiteralPath (Join-Path $Package 'TaiwanInfiniteRide.exe'))) { throw '-Package 裡沒有 TaiwanInfiniteRide.exe' }
if (!(Test-Path -LiteralPath $Island -PathType Leaf)) { throw '找不到 -Island' }
if (Test-Path -LiteralPath $Out) { throw "-Out 已經存在，請換一個新的資料夾：$Out" }
if (Test-Path -LiteralPath "$Out.zip") { throw "已經有 $Out.zip" }
$credits = Get-Content -LiteralPath (Join-Path $PSScriptRoot '../../docs/CREDITS.md') -Raw
if ($credits -match '對外散布待確認') { throw 'docs/CREDITS.md 還有「對外散布待確認」的素材，確認後才能整理給玩家' }

$Package = (Resolve-Path -LiteralPath $Package).Path
$game = New-Item -ItemType Directory -Force (Join-Path $Out '遊戲')
foreach ($name in 'TaiwanInfiniteRide.exe', 'NOTICES.txt', 'Engine', 'TaiwanInfiniteRide') {
    $from = Join-Path $Package $name
    if (Test-Path -LiteralPath $from) { Copy-Item -LiteralPath $from -Destination $game -Recurse }
}
# 除錯檔、紀錄與存檔不給玩家
Get-ChildItem -LiteralPath $game -Recurse -File | Where-Object Extension -in '.pdb', '.log', '.dmp' | Remove-Item
$saved = Join-Path $game 'TaiwanInfiniteRide/Saved'
if (Test-Path -LiteralPath $saved) { Remove-Item -LiteralPath $saved -Recurse }

$update = New-Item -ItemType Directory (Join-Path $game '更新')
Copy-Item -LiteralPath (Join-Path $texts '聲音.txt') -Destination $update
foreach ($name in '開始.bat', '玩家說明.txt', '使用條款.txt', '素材署名.txt') { Copy-Item -LiteralPath (Join-Path $texts $name) -Destination $Out }
$map = New-Item -ItemType Directory (Join-Path $Out '地圖資料')
Copy-Item -LiteralPath $Island -Destination (Join-Path $map 'island.json')
Copy-Item -LiteralPath (Join-Path $texts '地圖資料說明.txt') -Destination (Join-Path $map '說明.txt')

$files = Get-ChildItem -LiteralPath $Out -Recurse -File
$bad = $files | Where-Object { $_.Name -match 'nvngx|金鑰|\.local\.|\.key$|\.pem$|^\.env|Streamer' }
if ($bad) { throw "不該給玩家的檔案：$($bad.FullName -join '、')" }
Compress-Archive -LiteralPath $Out -DestinationPath "$Out.zip"
$size = (Get-Item -LiteralPath "$Out.zip").Length
Write-Output ('完成 {0}.zip，{1:N0} MB，解壓後 {2:N0} MB' -f $Out, ($size / 1MB), (($files | Measure-Object Length -Sum).Sum / 1MB))
if ($size -gt 1GB) { Write-Warning '超過 itch.io 網頁上傳的 1 GB 上限' }
