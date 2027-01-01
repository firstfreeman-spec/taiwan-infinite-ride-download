#Requires -Version 7.0
$ErrorActionPreference='Stop'
$tools = Join-Path $PSScriptRoot '../tools/Phase1A.ps1'
$temp = New-Item -Type Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
try {
    $build=New-Item -Type Directory -Path "$temp/Engine/Build" -Force
    foreach($major in 4,5) {
        @{MajorVersion=$major;MinorVersion=0;PatchVersion=0} | ConvertTo-Json | Set-Content "$build/Build.version"
        $expected=if($major -eq 4){'僅支援 UE5'}else{'UnrealEditor.exe.*RunUAT.bat'}
        try {
            & $tools -EngineRoot $temp.FullName -Mode Check
            throw '不完整引擎未被攔截'
        } catch {
            if ($_.Exception.Message -notmatch $expected) { throw }
        }
    }
    Write-Output '通過：拒絕錯誤版本及缺少執行檔的引擎。'
} finally {
    Remove-Item -LiteralPath $temp.FullName -Recurse -Force
}
