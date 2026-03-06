@echo off
setlocal disabledelayedexpansion

:: ============================================================
::  Network Monitor Setup
::  Creates C:\NetworkMonitor, generates the monitor script,
::  creates a startup scheduled task, and starts it now.
:: ============================================================

:: Check for admin rights because setup writes to C:\ and creates a task
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator privileges...
    powershell -ExecutionPolicy Bypass -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

title Network Monitor Setup
color 0A

set "PYTHON_EXE="
for /f "usebackq delims=" %%I in (`python -c "import sys; print(sys.executable)" 2^>nul`) do if not defined PYTHON_EXE set "PYTHON_EXE=%%I"
if not defined PYTHON_EXE (
    for /f "usebackq delims=" %%I in (`py -3 -c "import sys; print(sys.executable)" 2^>nul`) do if not defined PYTHON_EXE set "PYTHON_EXE=%%I"
)
if not defined PYTHON_EXE (
    echo ERROR: Python 3 was not found.
    pause
    exit /b 1
)

set "TARGET_DIR=C:\NetworkMonitor"
set "ENV_FILE=%TARGET_DIR%\.env"
set "GENERATED_SCRIPT=%TARGET_DIR%\network_monitor.py"
set "STARTUP_SCRIPT=%TARGET_DIR%\network_startup.py"
set "TASK_NAME=NetworkMonitorStartup"

echo.
echo =====================================================
echo   Network Monitor Setup
echo =====================================================
echo.
echo   Python : %PYTHON_EXE%
echo   Source : %~dp0nm_generator.py
echo   Target : %GENERATED_SCRIPT%
echo   Startup: %STARTUP_SCRIPT%
echo.
echo   This will:
echo   1. Create C:\NetworkMonitor
echo   2. Copy or create .env
echo   3. Generate network_monitor.py and network_startup.py
echo   4. Create a startup scheduled task
echo   5. Start the monitor now
echo.

echo [1/5] Creating C:\NetworkMonitor...
if not exist "%TARGET_DIR%\" mkdir "%TARGET_DIR%\"
echo   Folder ready.

echo.
echo [2/5] Copying .env config...
if exist "%~dp0.env" (
    copy /Y "%~dp0.env" "%ENV_FILE%" >nul 2>&1
    echo   .env copied.
) else (
    echo   No .env found next to this installer. Creating default .env...
    >"%ENV_FILE%" echo # Network Monitor Config
    >>"%ENV_FILE%" echo HOST_NAME=
    >>"%ENV_FILE%" echo PING_TARGET=8.8.8.8
    >>"%ENV_FILE%" echo PING_INTERVAL_SECONDS=60
    >>"%ENV_FILE%" echo PING_TIMEOUT_SECONDS=3
    >>"%ENV_FILE%" echo PING_RETRIES=1
    >>"%ENV_FILE%" echo PING_COUNT=0
    >>"%ENV_FILE%" echo PING_LOG_FILE=network_monitor_log.txt
    >>"%ENV_FILE%" echo PING_LOG_KEEP=10
    >>"%ENV_FILE%" echo TELEGRAM_ENABLED=false
    >>"%ENV_FILE%" echo TELEGRAM_BOT_TOKEN=
    >>"%ENV_FILE%" echo TELEGRAM_CHAT_ID=
    >>"%ENV_FILE%" echo TELEGRAM_TIMEOUT_SECONDS=10
    >>"%ENV_FILE%" echo TELEGRAM_RETRY_COUNT=10
    >>"%ENV_FILE%" echo TELEGRAM_RETRY_INTERVEL=6
    >>"%ENV_FILE%" echo TELEGRAM_DISABLE_AUTO_PROXY=false
    >>"%ENV_FILE%" echo TELEGRAM_CA_FILE=
    >>"%ENV_FILE%" echo TELEGRAM_START_MESSAGE=
    >>"%ENV_FILE%" echo TELEGRAM_RESTORE_MESSAGE=
    echo   Default .env created.
)

echo.
echo [3/5] Generating scripts...
"%PYTHON_EXE%" "%~dp0nm_generator.py"
if %ERRORLEVEL% neq 0 (
    echo ERROR: nm_generator.py failed.
    pause
    exit /b 1
)

echo.
echo   Verifying generated script...
if exist "%GENERATED_SCRIPT%" (
    echo   network_monitor.py created successfully.
) else (
    echo ERROR: %GENERATED_SCRIPT% was not created.
    pause
    exit /b 1
)
if exist "%STARTUP_SCRIPT%" (
    echo   network_startup.py created successfully.
) else (
    echo ERROR: %STARTUP_SCRIPT% was not created.
    pause
    exit /b 1
)

echo.
echo [4/5] Creating scheduled task...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$taskName = '%TASK_NAME%'; " ^
  "$python = '%PYTHON_EXE%'; " ^
  "$script = '%STARTUP_SCRIPT%'; " ^
  "$existing = Get-ScheduledTask -TaskName $taskName -EA 0; " ^
  "if ($existing) { " ^
  "  try { Stop-ScheduledTask -TaskName $taskName -EA 0 | Out-Null } catch {} ; " ^
  "  Unregister-ScheduledTask $taskName -Confirm:$false; " ^
  "  Write-Host '  Removed existing task.' -ForegroundColor Yellow " ^
  "}; " ^
  "$action = New-ScheduledTaskAction -Execute $python -Argument ('\"' + $script + '\"'); " ^
  "$trigger = New-ScheduledTaskTrigger -AtStartup; " ^
  "$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest; " ^
  "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew; " ^
  "$settings.ExecutionTimeLimit = 'PT0S'; " ^
  "$task = New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Network Monitor: ping target and log connection loss/restore'; " ^
  "Register-ScheduledTask $taskName -InputObject $task -Force | Out-Null; " ^
  "Write-Host '  Task created: %TASK_NAME%' -ForegroundColor Green"

if %ERRORLEVEL% neq 0 (
    echo ERROR: Failed to create scheduled task.
    pause
    exit /b 1
)

echo.
echo [5/5] Starting network monitor now...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Start-ScheduledTask -TaskName '%TASK_NAME%'; " ^
  "Start-Sleep -Seconds 5; " ^
  "Write-Host '  Task started.' -ForegroundColor Green"

if %ERRORLEVEL% neq 0 (
    echo ERROR: Failed to start scheduled task.
    pause
    exit /b 1
)

echo.
echo =====================================================
echo   Verification
echo =====================================================
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Write-Host 'Files:' -ForegroundColor Cyan; " ^
  "foreach ($f in @('network_monitor.py','network_startup.py','.env','network_monitor_log.txt')) { " ^
  "  $p = Join-Path '%TARGET_DIR%' $f; " ^
  "  $ok = Test-Path $p; " ^
  "  $color = if ($ok) {'Green'} else {'Yellow'}; " ^
  "  $status = if ($ok) {'OK'} else {'NOT YET'}; " ^
  "  Write-Host ('  ' + $f + ': ' + $status) -ForegroundColor $color " ^
  "}; " ^
  "$startupDir = Join-Path '%TARGET_DIR%' 'startup_logs'; " ^
  "$startupOk = Test-Path $startupDir; " ^
  "$startupColor = if ($startupOk) {'Green'} else {'Yellow'}; " ^
  "$startupStatus = if ($startupOk) {'OK'} else {'NOT YET'}; " ^
  "Write-Host ('  startup_logs: ' + $startupStatus) -ForegroundColor $startupColor; " ^
  "Write-Host ''; " ^
  "Write-Host 'Scheduled Task:' -ForegroundColor Cyan; " ^
  "$t = Get-ScheduledTask -TaskName '%TASK_NAME%' -EA 0; " ^
  "if ($t) { " ^
  "  $info = Get-ScheduledTaskInfo -TaskName '%TASK_NAME%'; " ^
  "  Write-Host ('  %TASK_NAME%: ' + $info.State) -ForegroundColor Green " ^
  "} else { " ^
  "  Write-Host '  %TASK_NAME%: NOT FOUND' -ForegroundColor Red " ^
  "}"

echo.
echo =====================================================
echo   Setup Complete
echo =====================================================
echo.
echo   Folder : %TARGET_DIR%
echo   Script : %GENERATED_SCRIPT%
echo   Startup: %STARTUP_SCRIPT%
echo   Task   : %TASK_NAME% (runs at boot as SYSTEM)
echo   Log    : %TARGET_DIR%\network_monitor_log.txt
echo   Start  : %TARGET_DIR%\startup_logs
echo.
echo   The monitor has been started now and will also start on every boot.
echo.
echo   To remove:
echo     Unregister-ScheduledTask -TaskName '%TASK_NAME%' -Confirm:$false
echo     Remove-Item %TARGET_DIR% -Recurse -Force
echo.
echo Press any key to exit...
pause >nul
