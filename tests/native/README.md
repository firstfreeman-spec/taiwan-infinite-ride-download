# CORE-001 原生工具鏈重現

在專案根目錄設定 UE_ROOT，使用未占用的本機埠。只複製測試原始碼到短路徑的新資料夾，不把 UE 自動產生的設定檔提交。

~~~powershell
$dir = Join-Path $env:TEMP ([guid]::NewGuid().ToString('N'))
Copy-Item tests/native $dir -Recurse
$p = Join-Path $dir RideProbe.uproject
$ue = Join-Path $env:UE_ROOT Engine
& "$ue/Build/BatchFiles/RunUAT.bat" Turnkey -command=VerifySdk -platform=Win64 -unattended
& "$ue/Build/BatchFiles/Build.bat" RideProbeEditor Win64 Development "-Project=$p" -WaitMutex -NoHotReloadFromIDE -MaxParallelActions=3
if ($LASTEXITCODE) { throw '編譯失敗' }
$log = Join-Path $dir probe.log
$proc = Start-Process "$ue/Binaries/Win64/UnrealEditor.exe" -ArgumentList ('"'+$p+'" -unattended -nosplash -nop4 -nosound -nullrhi -ModelContextProtocolPort=18081 -DisablePlugins=ModelContextProtocol,AndroidFileServer -ExecCmds="QUIT_EDITOR" -abslog="'+$log+'"') -WindowStyle Hidden -PassThru
$proc.WaitForExit()
if ($proc.ExitCode -or !(Select-String TIR_NATIVE_READY $log -Quiet) -or (Select-String ': Error:' $log -Quiet)) { throw "請檢查 $log" }
~~~

Turnkey 須顯示 Win64 Status=Valid。另核對 Build 日誌的工具鏈與 SDK 版本、測試日誌 TIR_NATIVE_READY 64 及正常結束。本測試只覆蓋獨立 Win64 編輯器模組，遊戲仍為純內容專案。
