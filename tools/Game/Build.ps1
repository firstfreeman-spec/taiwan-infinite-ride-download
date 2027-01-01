#Requires -Version 7.0
<# 由已發布的地圖產生可直接開啟的 Windows 遊戲。
   先用 export.py 產生資料夾，再執行本檔。工作副本與成品都在 -Work，不會寫入 game/。 #>
param(
    [Parameter(Mandatory)][string]$Data,
    [Parameter(Mandatory)][string]$Work,
    [string]$EngineRoot = $env:UE_ROOT,
    [ValidateSet('All', 'Compile', 'Import', 'Package')][string]$Step = 'All',
    [string]$Dlss,  # NVIDIA DLSS 外掛解壓後的 Plugins 資料夾；不指定時沿用工作副本裡的，都沒有就用 TSR
    [switch]$Live,  # 直播用的正式版，沒有除錯連線與紀錄檔，另存在 PackageLive
    [switch]$Player,  # 給玩家的正式版，不含 DLSS 與除錯檔，附 Windows 執行元件，另存在 PackagePlayer。之後用 Player.ps1 整理
    [int]$Batch = 30,
    [int]$From = 0,  # 中斷後由這一格接著匯入，不重做模型
    [int]$Importers = 2,  # 同時匯入的程序，每格約累積 0.2 GB，一批 30 格約需 7 GB
    [int]$Cookers = 3  # 同時處理的打包程序，每個約需 6 GB
)
$ErrorActionPreference = 'Stop'
$engine = Join-Path $EngineRoot 'Engine'
$cmd = Join-Path $engine 'Binaries/Win64/UnrealEditor-Cmd.exe'
if (!(Test-Path -LiteralPath $cmd)) { throw '請用 -EngineRoot 或 UE_ROOT 指定 UE 5.9' }
if (!(Test-Path -LiteralPath (Join-Path $Data 'plan.json'))) { throw '-Data 不是 export.py 的輸出' }
$Data = (Resolve-Path -LiteralPath $Data).Path
New-Item -ItemType Directory -Force $Work | Out-Null
$Work = (Resolve-Path -LiteralPath $Work).Path
$project = Join-Path $Work 'TaiwanInfiniteRide.uproject'
$source = Join-Path $PSScriptRoot '../../game'
foreach ($name in 'TaiwanInfiniteRide.uproject', 'Config', 'Source') {
    Copy-Item -LiteralPath (Join-Path $source $name) -Destination $Work -Recurse -Force
}
if ($Dlss) {
    # 附的執行檔只能配特定的引擎版本，所以只取原始碼重新編譯
    foreach ($name in 'DLSS', 'StreamlineNGXCommon') {
        $plugin = (Resolve-Path -LiteralPath (Join-Path $Dlss $name)).Path
        $to = Join-Path $Work "Plugins/$name"
        robocopy $plugin $to /E /XD Intermediate WinArm64 /XF UnrealEditor*.dll UnrealEditor*.pdb UnrealEditor.modules /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "無法複製外掛 $name" }
        $file = Join-Path $to "$name.uplugin"
        (Get-Content -LiteralPath $file -Raw) -replace '"Installed":\s*true', '"Installed": false' | Set-Content -LiteralPath $file -NoNewline
    }
}
if ($Live -and $Player) { throw '-Live 與 -Player 只能選一個' }
if ($Player) {
    # 上面剛複製過專案檔，所以只影響這一次。下次不加 -Player 就會恢復
    $json = Get-Content -LiteralPath $project -Raw | ConvertFrom-Json
    foreach ($item in $json.Plugins | Where-Object Name -in 'DLSS', 'StreamlineNGXCommon') { $item.Enabled = $false }
    $json | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $project
}
if ($Step -in 'All', 'Compile') {
    & "$engine/Build/BatchFiles/Build.bat" TaiwanInfiniteRideEditor Win64 Development "-Project=$project" -WaitMutex -NoHotReloadFromIDE
    if ($LASTEXITCODE) { throw '編譯失敗' }
}
if ($Step -in 'All', 'Import') {
    if (!$From) { foreach ($name in 'Map', 'Ride') {
        $old = Join-Path $Work "Content/$name"
        if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
    } }
    # 先做模型，再分批做地形。每批開新的程序，顯示記憶體才會釋放
    $count = (Get-Content -LiteralPath (Join-Path $Data 'plan.json') -Raw | ConvertFrom-Json).tiles.Count
    $runs = @(, @()) + @(for ($k = $From; $k -lt $count; $k += $Batch) { , @("-TirFrom=$k", "-TirCount=$Batch") })
    if ($From) { $runs = @($runs | Select-Object -Skip 1) }
    # 匯入時不分級載入貼圖，否則每張分布圖都要等上十幾毫秒
    $one = {
        param($run, $cmd, $project, $Data, $Work)
        $log = Join-Path $Work "Import$($run[0] -replace '\D').log"
        & $cmd $project -run=TirImport "-TirData=$Data" @run -AllowCommandletRendering -notexturestreaming -unattended -nop4 -nosplash "-abslog=$log" | Out-Null
        if ($LASTEXITCODE -or !(Select-String -LiteralPath $log -Pattern 'TIR import complete' -Quiet)) { return "匯入失敗，請看 $log" }
        if (Select-String -LiteralPath $log -Pattern 'Failed to compile Material' -Quiet) { return "材質無法編譯，請看 $log" }
    }
    # 模型與第一批地形會建立共用的素材，要先單獨做完；其餘各批互不相關
    $first = if ($From) { 1 } else { 2 }
    foreach ($run in $runs | Select-Object -First $first) {
        $bad = & $one $run $cmd $project $Data $Work
        if ($bad) { throw $bad }
    }
    $text = $one.ToString()
    $bad = $runs | Select-Object -Skip $first | ForEach-Object -ThrottleLimit $Importers -Parallel {
        & ([scriptblock]::Create($using:text)) $_ $using:cmd $using:project $using:Data $using:Work
    }
    if ($bad) { throw ($bad -join "`n") }
    $ride = New-Item -ItemType Directory -Force (Join-Path $Work 'Content/Ride')
    Copy-Item -Path (Join-Path $Data 'ride_*.bin'), (Join-Path $Data 'ride_*.sound'), (Join-Path $Data 'plan.json') -Destination $ride
}
if ($Step -in 'All', 'Package') {
    # 每格關卡只在執行時以名稱載入，要列進打包清單。用設定檔，格數再多也不會超過命令列長度
    $tiles = (Get-Content -LiteralPath (Join-Path $Data 'plan.json') -Raw | ConvertFrom-Json).tiles.tile
    $maps = @('/Game/Map/Main') + ($tiles | ForEach-Object { "/Game/Map/Tiles/$_" }) | ForEach-Object { "+MapsToCook=(FilePath=`"$_`")" }
    Add-Content -LiteralPath (Join-Path $Work 'Config/DefaultGame.ini') -Value $maps
    $config, $folder = $Player ? @('Shipping', 'PackagePlayer') : $Live ? @('Shipping', 'PackageLive') : @('Development', 'Package')
    $more = $Player ? @('-nodebuginfo', '-prereqs') : @()
    & "$engine/Build/BatchFiles/RunUAT.bat" BuildCookRun "-project=$project" -noP4 -unattended -nocompileeditor -platform=Win64 "-clientconfig=$config" -build -cook -stage -pak -iostore -package -archive @more "-AdditionalCookerOptions=-CookProcessCount=$Cookers" "-archivedirectory=$Work/$folder"
    if ($LASTEXITCODE) { throw "打包失敗 $LASTEXITCODE" }
    $exe = Join-Path $Work "$folder/Windows/TaiwanInfiniteRide.exe"
    if (!(Test-Path -LiteralPath $exe)) { throw '找不到打包後的執行檔' }
    Write-Output "完成 $exe"
}
