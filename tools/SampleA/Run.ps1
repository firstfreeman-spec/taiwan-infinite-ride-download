#Requires -Version 7.0
param(
    [Parameter(Mandatory)][string]$Tiles,
    [Parameter(Mandatory)][string]$Python,
    [string]$EngineRoot = $env:UE_ROOT,
    [switch]$Wuhe,
    [switch]$Scene,
    [switch]$Ride,
    [switch]$MeasureOnly,
    [switch]$Continuous,
    [int]$Port = 18081
)
$ErrorActionPreference='Stop'
$engine=Join-Path $EngineRoot Engine
$job=Join-Path $env:TEMP ('TIR-'+[guid]::NewGuid().ToString('N'))
$data=Join-Path $job Data
New-Item -ItemType Directory -Path $job | Out-Null
Write-Output "驗證目錄 $job"
if($Scene){$Wuhe=$true}
$release=if($Scene){'wuhe-0.2.0.json'}elseif($Wuhe){'wuhe-0.1.0.json'}else{'sample-a-0.1.0.json'}
& $Python "$PSScriptRoot/prepare.py" (Join-Path $Tiles $release) $data
if($LASTEXITCODE){throw '候選未通過，停止匯入'}
foreach($name in 'RideMap.uproject','Config','Content','Source'){
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $job -Recurse
}
$project=Join-Path $job RideMap.uproject
& "$engine/Build/BatchFiles/Build.bat" RideMapEditor Win64 Development "-Project=$project" -WaitMutex -NoHotReloadFromIDE -MaxParallelActions=3
if($LASTEXITCODE){throw '編譯失敗'}
$log=Join-Path $job RideMap.log
$argsUE='"'+$project+'" -unattended -nosplash -nop4 -nosound -NoRestoreOpenAssets -ModelContextProtocolPort='+$Port+' -TIRData="'+$data+'" -abslog="'+$log+'"'
if($Scene){$argsUE+=" -WuheScene"}
if($Wuhe){$argsUE+=" -Wuhe"}
if($Continuous){$argsUE+=" -TIRContinuous -TIRRide"}
if($MeasureOnly){$argsUE+=" -TIRMeasureOnly -TIRRide"}
if($Ride){$argsUE+=" -TIRRide"}
$p=Start-Process "$engine/Binaries/Win64/UnrealEditor.exe" -ArgumentList $argsUE -PassThru -WindowStyle Hidden
if($Continuous){Write-Output "持續行駛 UE PID $($p.Id)"; return}
$timer=[Diagnostics.Stopwatch]::StartNew()
while(!$p.WaitForExit(950)){
    if ($timer.Elapsed.TotalMinutes -gt 15){throw "驗證逾時，請檢查 $log（PID $($p.Id)）"}
    if(Get-Command nvidia-smi -ErrorAction SilentlyContinue){
        nvidia-smi --query-gpu=timestamp,memory.used,utilization.gpu --format=csv,noheader,nounits | Add-Content "$data/gpu.csv"
    }
}
if($p.ExitCode -or !(Select-String 'TIR capture complete' $log -Quiet) -or
   (Select-String ': Error:|Failed to compile Material|Ensure condition failed' $log -Quiet)){
    throw "驗證未通過，請檢查 $log"
}
if($Scene -and !(Select-String 'TIR scene objects=19126 cells=79' $log -Quiet)){throw '舞鶴場景載入不完整'}
Select-String 'TIR ' $log | ForEach-Object Line
if(!(Select-String 'TIR failures=0' $log -Quiet)){throw "碰撞或剖面驗證失敗，請檢查 $log"}
& $Python "$PSScriptRoot/passage.py" $data
if($LASTEXITCODE){throw '通行證據檢查失敗'}
$views=if($Wuhe){'north','south'}else{'east','west'}
foreach($name in ($views + @('near','far','return','control'))){
    Get-FileHash (Join-Path $data "$name.png")
}
if($Ride -or $MeasureOnly){
    & $Python "$PSScriptRoot/ride_check.py" $data $MeasureOnly.IsPresent
    if($LASTEXITCODE){throw '合成 A 騎乘證據不完整'}
}
