# 用很輕的指令檢查慢速執行：核心與優先權有傳給子程式、會暫停與繼續、等太久會放棄、結果代碼正確。約 20 秒
$ErrorActionPreference = 'Stop'
$Gentle, $Cores, $FreeGB = $true, 3, 0
. (Join-Path $PSScriptRoot 'gentle.ps1')
$log = Join-Path ([IO.Path]::GetTempPath()) "tir-gentle-$PID.txt"
$shell = (Get-Process -Id $PID).Path
function Test-Same($Name, $Got, $Want) { if ($Got -ne $Want) { throw "$Name 應為 $Want，得到 $Got" }; "通過：$Name" }
try {
    # 由子程式再開一個子程式，確認整串都受限制
    $inner = '$p=Get-Process -Id $PID; [string]$p.PriorityClass; [Convert]::ToString([long]$p.ProcessorAffinity,2).Replace([string]0,[string]::Empty).Length; exit 7'
    $code = Invoke-Work $shell @('-NoProfile', '-EncodedCommand', [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes("& '$shell' -NoProfile -EncodedCommand $([Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($inner))); exit `$LASTEXITCODE"))) $log
    $seen = @(Get-Content $log | Where-Object { $_ })
    Test-Same '結果代碼' $code 7
    Test-Same '優先權' $seen[0] 'Idle'
    Test-Same '核心數' $seen[1] ([string][math]::Min(3, [Environment]::ProcessorCount))
    Test-Same '自己的優先權有還原' ((Get-Process -Id $PID).PriorityClass -ne 'Idle') $true
    # 假裝記憶體忽然不夠，再恢復
    $script:turn = 0
    function Get-FreeGB { $script:turn++; $script:turn -in 4, 5 ? 1 : 20 }
    $FreeGB = 5
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $text = Invoke-Work $shell @('-NoProfile', '-Command', 'Start-Sleep 7; exit 0') $log 6>&1
    Test-Same '暫停後有做完' $text[-1] 0
    Test-Same '暫停次數' ([regex]::Match("$text", '暫停 (\d+) 次').Groups[1].Value) '1'
    # 一直不夠就放棄，而且把自己開的程式結束掉
    $script:turn = 0
    function Get-FreeGB { $script:turn++; $script:turn -gt 1 ? 1 : 20 }
    $failed = $false
    try { $null = Invoke-Work $shell @('-NoProfile', '-Command', 'Start-Sleep 60 # tir-gentle-test') $log 3 } catch { $failed = "$_" -match '放棄' }
    Test-Same '記憶體一直不夠時放棄' $failed $true
    Test-Same '沒有留下程式' @(Get-CimInstance Win32_Process -Filter "CommandLine LIKE '%Start-Sleep 60 # tir-gentle-test%'" | Where-Object ProcessId -NE $PID).Count 0
}
finally { Remove-Item $log, "$log.err" -ErrorAction Ignore }
