#Requires -Version 7.0
param([Parameter(Mandatory)][string]$Windows,[Parameter(Mandatory)][string]$Evidence)
$ErrorActionPreference='Stop'
$exe=(Resolve-Path "$Windows/RideCheck.exe").Path
$folder=(New-Item -ItemType Directory -Force $Evidence).FullName
foreach($sample in 'A','B'){
    $log="$folder/$sample.log"
    $options='-windowed -ResX=1280 -ResY=720 -nosound -unattended -nosplash -CheckExit -abslog="'+$log+'"'
    if($sample -eq 'B'){$options+=' -Wuhe'}
    $start=Get-Date
    $process=Start-Process $exe -ArgumentList $options -WindowStyle Hidden -PassThru
    if(!$process.WaitForExit(120000)){throw "驗收逾時 $sample"}
    $image=Get-ChildItem "$Windows/RideCheck/Saved/Screenshots" -Filter "$sample.png" -Recurse |
        Where-Object LastWriteTime -ge $start | Select-Object -First 1
    if($process.ExitCode -or !$image -or !(Select-String "TIR PACKAGE PASS sample=$sample" $log -Quiet) -or
        (Select-String "Fatal error|Ensure condition failed|: Error:" $log -Quiet)){
        throw "封裝驗證失敗，見 $log"
    }
    Copy-Item $image.FullName "$folder/$sample.png"
    Select-String "TIR PACKAGE PASS" $log | ForEach-Object Line
}
