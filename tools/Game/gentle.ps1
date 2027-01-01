<# 供 Update.ps1 使用。執行外部程式，$Gentle 時只用少數核心與最低優先權。
   剩餘記憶體低於 $FreeGB 時整組暫停，回升後繼續；暫停太久就結束並回報失敗，不影響正在執行的遊戲。 #>
Add-Type -Namespace Tir -Name Native -MemberDefinition @'
[DllImport("ntdll.dll")] public static extern int NtSuspendProcess(IntPtr handle);
[DllImport("ntdll.dll")] public static extern int NtResumeProcess(IntPtr handle);
'@ -ErrorAction Ignore

function Get-FreeGB { (Get-CimInstance Win32_OperatingSystem -Property FreePhysicalMemory).FreePhysicalMemory / 1MB }

function Get-Family([int]$Root) {
    # 只找這次啟動的程式與它的子程式
    $all = Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, CreationDate
    $born = ($all | Where-Object ProcessId -EQ $Root).CreationDate
    $ids = [Collections.Generic.List[int]]@($Root)
    for ($k = 0; $k -lt $ids.Count; $k++) {
        $all | Where-Object { $_.ParentProcessId -eq $ids[$k] -and $_.ProcessId -notin $ids -and $_.CreationDate -ge $born } | ForEach-Object { $ids.Add([int]$_.ProcessId) }
    }
    $ids | ForEach-Object { Get-Process -Id $_ -ErrorAction Ignore }
}

function Invoke-Work([string]$File, [string[]]$Arguments, [string]$Log, [double]$Patience = 300) {
    if (!$Gentle) {
        & $File @Arguments *> $Log
        return $LASTEXITCODE
    }
    $mask = 0L
    $most = [Environment]::ProcessorCount
    foreach ($k in 1..([math]::Min($Cores, $most))) { $mask = $mask -bor (1L -shl ($most - $k)) }  # 用編號最後的幾個核心
    $wait = [Diagnostics.Stopwatch]::StartNew()
    while ((Get-FreeGB) -lt $FreeGB + 2) {
        if ($wait.Elapsed.TotalSeconds -gt $Patience) { throw "記憶體不足 $($FreeGB + 2) GB，這次先不做" }
        Start-Sleep 5
    }
    # 優先權與核心限制會傳給子程式，所以先套在自己身上，啟動後再還原
    $me = [Diagnostics.Process]::GetCurrentProcess()
    $class, $before = $me.PriorityClass, $me.ProcessorAffinity
    try {
        $me.PriorityClass = 'Idle'
        $me.ProcessorAffinity = [IntPtr]$mask
        $quoted = $Arguments | ForEach-Object { $_ -match '\s' ? "`"$_`"" : $_ }
        $work = Start-Process -FilePath $File -ArgumentList $quoted -RedirectStandardOutput $Log -RedirectStandardError "$Log.err" -WindowStyle Hidden -PassThru
        $null = $work.Handle  # 先取得，結束後才讀得到結果代碼
    }
    finally { $me.PriorityClass = $class; $me.ProcessorAffinity = $before }
    $held, $pauses, $least = @(), 0, (Get-FreeGB)
    $stopped = [Diagnostics.Stopwatch]::new()
    while (!$work.WaitForExit(2000)) {
        $free = Get-FreeGB
        $least = [math]::Min($least, $free)
        if (!$held -and $free -lt $FreeGB) {
            $held = @(Get-Family $work.Id)
            $held | ForEach-Object { $null = [Tir.Native]::NtSuspendProcess($_.Handle) }
            $pauses++
            $stopped.Restart()
        }
        elseif ($held -and $free -gt $FreeGB + 1) {
            $held | Where-Object { !$_.HasExited } | ForEach-Object { $null = [Tir.Native]::NtResumeProcess($_.Handle) }
            $held = @()
            $stopped.Reset()
        }
        elseif ($held -and $stopped.Elapsed.TotalSeconds -gt $Patience) {
            $held | Where-Object { !$_.HasExited } | Stop-Process -Force
            throw "記憶體一直不夠，這次更新先放棄"
        }
    }
    Write-Host "慢速執行 $([IO.Path]::GetFileName($File))：$([int]((Get-Date) - $work.StartTime).TotalSeconds) 秒，暫停 $pauses 次，記憶體最少剩 $([math]::Round($least, 1)) GB"
    $work.ExitCode
}
