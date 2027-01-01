#Requires -Version 7.0
<# 做出直播中可以換上的地圖更新。遊戲不必關閉，各格下次載入時就是新版。
   路線（ride_*.bin）必須和正在執行的遊戲相同，否則遊戲會拒絕套用。
   直播中執行請加 -Gentle：只用少數 CPU 核心與最低優先權，記憶體不夠就暫停，太久就放棄。
   例：Update.ps1 -Data 新資料 -Base 遊戲的工作資料夾 -Out 更新成品 -Tiles tw121_184_2470,tw121_184_2471 -To 遊戲\更新 #>
param(
    [Parameter(Mandatory)][string]$Data,     # export.py 的輸出
    [Parameter(Mandatory)][string]$Base,     # Build.ps1 的 -Work，借用已編譯好的程式
    [Parameter(Mandatory)][string]$Out,      # 工作副本與成品，每個編號一個資料夾
    [Parameter(Mandatory)][string[]]$Tiles,  # 要更新的格，或 all
    [string]$To,                             # 直接放進遊戲的「更新」資料夾
    [int]$Id = 0,                            # 不指定時接著已有的編號
    [switch]$Gentle,                         # 直播中慢慢做
    [int]$Cores = 4,                         # -Gentle 時最多用幾個邏輯核心
    [double]$FreeGB = 5,                     # -Gentle 時至少留給遊戲與 OBS 多少記憶體
    [string]$EngineRoot = $env:UE_ROOT
)
$ErrorActionPreference = 'Stop'
$engine = Join-Path $EngineRoot 'Engine'
. (Join-Path $PSScriptRoot 'gentle.ps1')
$cmd = Join-Path $engine 'Binaries/Win64/UnrealEditor-Cmd.exe'
if (!(Test-Path -LiteralPath $cmd)) { throw '請用 -EngineRoot 或 UE_ROOT 指定 UE 5.9' }
$Data = (Resolve-Path -LiteralPath $Data).Path
$Base = (Resolve-Path -LiteralPath $Base).Path
$plan = Get-Content -LiteralPath (Join-Path $Data 'plan.json') -Raw | ConvertFrom-Json
if ($Tiles -contains 'all') { $Tiles = $plan.tiles.tile }
$Tiles = @($Tiles | Select-Object -Unique)
$missing = $Tiles | Where-Object { $_ -notin $plan.tiles.tile }
if ($missing) { throw "資料裡沒有 $missing" }
$lost = $plan.tiles | Where-Object { $_.tile -in $Tiles -and ($null -eq $_.x_cm -or $null -eq $_.y_cm) }
if ($lost) { throw "plan.json 沒有這些格的位置：$($lost.tile)" }
if (@($plan.tiles | ForEach-Object { "$($_.x_cm),$($_.y_cm)" } | Select-Object -Unique).Count -ne $plan.tiles.Count) { throw 'plan.json 有不同的格放在同一個位置' }
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path -LiteralPath $Out).Path
if (!$Id) {
    # 編號不能重複使用，停用的也算在內
    $used = @($Out, $To) | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | ForEach-Object { Get-ChildItem -LiteralPath $_ -Directory } |
        ForEach-Object { if ($_.Name -match '(\d+)$') { [int]$Matches[1] } }
    $Id = [math]::Max(100, [int]($used | Measure-Object -Maximum).Maximum) + 1
}
$work = Join-Path $Out $Id
if (Test-Path -LiteralPath $work) { throw "$work 已經存在，請換一個編號" }
New-Item -ItemType Directory $work | Out-Null
foreach ($name in 'TaiwanInfiniteRide.uproject', 'Config', 'Source', 'Binaries') {
    Copy-Item -LiteralPath (Join-Path $Base $name) -Destination $work -Recurse
}
if (Test-Path -LiteralPath (Join-Path $Base 'Plugins')) { Copy-Item -LiteralPath (Join-Path $Base 'Plugins') -Destination $work -Recurse }
$project = Join-Path $work 'TaiwanInfiniteRide.uproject'
$ini = Join-Path $work 'Config/DefaultEngine.ini'
(Get-Content -LiteralPath $ini -Raw) -replace '/Game/Map/Main', '/Engine/Maps/Entry' | Set-Content -LiteralPath $ini -NoNewline
$lines = @('[/Script/EngineSettings.GeneralProjectSettings]', 'ProjectName=Taiwan Infinite Ride', '', '[/Script/UnrealEd.ProjectPackagingSettings]',
    'bGenerateChunks=True', "+DirectoriesToAlwaysCook=(Path=`"/Game/Map$Id`")") + ($Tiles | ForEach-Object { "+MapsToCook=(FilePath=`"/Game/Map$Id/Tiles/$_`")" })
Set-Content -LiteralPath (Join-Path $work 'Config/DefaultGame.ini') -Value $lines

foreach ($run in @(, @()) + @(for ($k = 0; $k -lt $Tiles.Count; $k += 30) { , @("-TirFrom=$k", '-TirCount=30') })) {
    $log = Join-Path $work "Import$($run[0] -replace '\D').log"
    $code = Invoke-Work $cmd (@($project, '-run=TirImport', "-TirData=$Data", "-TirChunk=$Id", "-TirOnly=$($Tiles -join '+')") + $run + @('-AllowCommandletRendering', '-notexturestreaming', '-unattended', '-nop4', '-nosplash', "-abslog=$log")) (Join-Path $work 'Import-output.txt')
    if ($code -or !(Select-String -LiteralPath $log -Pattern 'TIR import complete' -Quiet)) { throw "匯入失敗，請看 $log" }
    if (Select-String -LiteralPath $log -Pattern 'Failed to compile Material' -Quiet) { throw "材質無法編譯，請看 $log" }
}
$code = Invoke-Work "$engine/Build/BatchFiles/RunUAT.bat" @('BuildCookRun', "-project=$project", '-noP4', '-unattended', '-nocompileeditor', '-platform=Win64', '-clientconfig=Development', '-skipbuild', '-cook', '-stage', '-pak', '-iostore') (Join-Path $work 'Package.log')
if ($code) { throw "打包失敗，請看 $work\Package.log" }
$files = @(Get-ChildItem -LiteralPath (Join-Path $work 'Saved/StagedBuilds') -Recurse -File -Filter "pakchunk$Id-Windows.*")
if ($files.Count -ne 3) { throw "應有 pak、ucas、utoc 三個檔案，找到 $($files.Count) 個" }
$done = New-Item -ItemType Directory (Join-Path $work '成品')
$files | Copy-Item -Destination $done
$rides = [ordered]@{}
foreach ($file in Get-ChildItem -LiteralPath $Data -Filter 'ride_*.bin') {
    $rides[$file.BaseName.Substring(5)] = (Get-FileHash -LiteralPath $file.FullName -Algorithm MD5).Hash.ToLower()
}
[ordered]@{ id = $Id; root = "/Game/Map$Id"; rides = $rides; tiles = $Tiles } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $done 'update.json')
if ($To) {
    # 先用別的名稱複製完再改名，遊戲不會讀到一半的檔案
    New-Item -ItemType Directory -Force $To | Out-Null
    Copy-Item -LiteralPath $done -Destination (Join-Path $To "複製中-$Id") -Recurse
    Rename-Item -LiteralPath (Join-Path $To "複製中-$Id") -NewName "$Id"
}
Write-Output "完成更新 $Id，$($Tiles.Count) 格，$([math]::Round(($files | Measure-Object Length -Sum).Sum / 1MB)) MB"
