#Requires -Version 7.0
param([Parameter(Mandatory)][string]$EngineRoot,[Parameter(Mandatory)][string]$Python)
$ErrorActionPreference='Stop'
$ue=Join-Path $EngineRoot Engine
$root=(Resolve-Path "$PSScriptRoot/../..").Path
$env:PYTHONPATH="$root/world/gis/src"
$job=Join-Path $env:TEMP ("RideCheck-"+[guid]::NewGuid().ToString("N"))
$mat="$job/material"
$p="$job/runtime"
New-Item -Type Directory "$mat/Content","$p/Content/Routes" -Force | Out-Null
Copy-Item "$PSScriptRoot/RideCheck.uproject","$PSScriptRoot/material.py","$PSScriptRoot/Config" $mat -Recurse
Copy-Item "$PSScriptRoot/Source","$PSScriptRoot/Config" $p -Recurse
Copy-Item "$PSScriptRoot/Runtime.json" "$p/RideCheck.uproject"
foreach($sample in 'A','B'){
    $release=if($sample -eq 'A'){'sample-a'}else{'wuhe'}
    $folder="$job/$sample"
    & $Python "$root/tools/SampleA/prepare.py" "$root/world/tiles/$release-0.1.0.json" $folder
    if($LASTEXITCODE){throw "驗包失敗 $release"}
    $out=New-Item -Type Directory "$p/Content/Routes/$sample"
    Copy-Item "$folder/road.bin","$folder/tile0.r16","$folder/tile1.r16" $out.FullName
}
& "$ue/Binaries/Win64/UnrealEditor-Cmd.exe" "$mat/RideCheck.uproject" -run=pythonscript "-script=$mat/material.py" -unattended -nop4 -nullrhi -nosound -stdout
if($LASTEXITCODE -or !(Test-Path "$mat/Content/Check/RouteColor.uasset")){throw "材質產生失敗"}
Copy-Item "$mat/Content/Check" "$p/Content" -Recurse
& "$ue/Build/BatchFiles/RunUAT.bat" BuildCookRun "-project=$p/RideCheck.uproject" -noP4 -unattended -platform=Win64 -clientconfig=Development -build -cook -map=/Engine/Maps/Entry -stage -pak -package -archive "-archivedirectory=$p/Archive"
if($LASTEXITCODE){throw "Windows 封裝失敗"}
Write-Output "$p/Archive/Windows"
