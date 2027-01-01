#Requires -Version 7.0
param(
    [string]$EngineRoot = $env:UE_ROOT,
    [ValidateSet('Check','Editor','Package')][string]$Mode = 'Check'
)
$ErrorActionPreference = 'Stop'
$game = Join-Path $PSScriptRoot '../game'
$project = (Resolve-Path "$game/TaiwanInfiniteRide.uproject").Path
$descriptor = Get-Content $project -Raw | ConvertFrom-Json
if ($descriptor.FileVersion -ne 3 -or 'Windows' -notin $descriptor.TargetPlatforms) {
    throw '專案描述檔錯誤'
}
$missing = @()
if (!$EngineRoot) { $missing += '指定 -EngineRoot 或 UE_ROOT' }
else {
    $engine = Join-Path $EngineRoot 'Engine'
    $editor = "$engine/Binaries/Win64/UnrealEditor.exe"
    $uat = "$engine/Build/BatchFiles/RunUAT.bat"
    $build = "$engine/Build/Build.version"
    foreach ($file in $editor,$uat,$build) {
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) { $missing += $file }
    }
    if (Test-Path -LiteralPath $build -PathType Leaf) {
        $v = Get-Content -LiteralPath $build -Raw | ConvertFrom-Json
        if ($v.MajorVersion -ne 5) { throw '僅支援 UE5' }
        Write-Output "UE $($v.MajorVersion).$($v.MinorVersion).$($v.PatchVersion)"
    }
}
if ($missing.Count) { throw "缺少必要工具：$($missing -join '、')" }
$vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio/Installer/vswhere.exe'
$vs = if (Test-Path $vswhere) {
    & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
$cl = if ($vs) {
    Get-ChildItem "$vs/VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe" | Sort-Object FullName -Descending | Select-Object -First 1
}
if (!$cl) { $missing += 'MSVC x64' } else { Write-Output "MSVC $($cl.VersionInfo.FileVersion)" }
$kits = Get-ItemPropertyValue 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots' KitsRoot10 -ErrorAction SilentlyContinue
$sdk = if ($kits) {
    Get-ChildItem "$kits/Include" -Directory -Filter '10.*' | Where-Object {
        (Test-Path "$_/um/Windows.h") -and (Test-Path "$kits/Lib/$($_.Name)/um/x64/kernel32.lib") -and
        (Test-Path "$kits/bin/$($_.Name)/x64/rc.exe")
    } | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
}
if (!$sdk) { $missing += 'Windows SDK x64' } else { Write-Output "SDK $($sdk.Name)" }
if ($missing.Count) {
    if ($Mode -eq 'Check' -or $descriptor.Modules) { throw "缺少必要工具：$($missing -join '、')" }
    Write-Warning "未找到 $($missing -join '、')。只嘗試純內容專案，原生編譯尚未通過。"
}
if ($Mode -eq 'Editor') {
    Start-Process -FilePath $editor -ArgumentList ('"'+$project+'"')
}
if ($Mode -eq 'Package') {
    $archive = Join-Path $game ('Saved/Phase1A/'+[guid]::NewGuid())
    & $uat BuildCookRun "-project=$project" -noP4 -unattended -platform=Win64 -clientconfig=Development -build -cook -map=/Engine/Maps/Entry -stage -pak -package -archive "-archivedirectory=$archive"
    if ($LASTEXITCODE -ne 0) { throw "RunUAT 失敗 $LASTEXITCODE" }
    $exe = Get-ChildItem $archive -Filter 'TaiwanInfiniteRide.exe' -File -Recurse | Select-Object -First 1
    if (!$exe) { throw '找不到打包執行檔' }
    Write-Output "待啟動驗收 $($exe.FullName)"
}
