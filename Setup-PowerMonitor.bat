@echo off
setlocal disabledelayedexpansion

:: ============================================================
::  Power Monitor Setup
::  Creates C:\PowerMonitor with all scripts and scheduled task
::  Double-click this file to run - FULLY SELF-CONTAINED
:: ============================================================

:: Check for admin rights
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo Requesting Administrator privileges...
    powershell -ExecutionPolicy Bypass -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

title Power Monitor Setup
color 0B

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

echo.
echo =====================================================
echo   Power Monitor Setup
echo =====================================================
echo.
echo   Python : %PYTHON_EXE%
echo.
echo   This will:
echo   1. Create C:\PowerMonitor
echo   2. Generate all Python scripts
echo   3. Copy .env config
echo   4. Create a startup scheduled task
echo.

:: ============================================================
:: Step 1: Create folder
:: ============================================================
echo [1/4] Creating C:\PowerMonitor...
if not exist "C:\PowerMonitor\" mkdir "C:\PowerMonitor\"
if not exist "C:\PowerMonitor\logs\" mkdir "C:\PowerMonitor\logs\"
echo   Folder ready.

:: ============================================================
:: Step 2: Copy .env from current directory
:: ============================================================
echo.
echo [2/4] Copying .env config...
if exist "%~dp0.env" (
    copy /Y "%~dp0.env" "C:\PowerMonitor\.env" >nul 2>&1
    echo   .env copied.
) else (
    echo   WARNING: No .env found in %~dp0
    echo   Creating default .env...
    >"C:\PowerMonitor\.env" echo # Power Monitor Config
    >>"C:\PowerMonitor\.env" echo HOST_NAME=
    >>"C:\PowerMonitor\.env" echo HEARTBEAT_INTERVAL_SECONDS=1
    >>"C:\PowerMonitor\.env" echo POWER_LOG_DAYS=7
    >>"C:\PowerMonitor\.env" echo POWER_LOG_EVENT_COUNT=20
    >>"C:\PowerMonitor\.env" echo POWER_LOG_KEEP=10
    >>"C:\PowerMonitor\.env" echo POWER_LOG_AUTO_OPEN=false
    >>"C:\PowerMonitor\.env" echo POWER_LOG_TELEGRAM=false
    >>"C:\PowerMonitor\.env" echo TELEGRAM_BOT_TOKEN=
    >>"C:\PowerMonitor\.env" echo TELEGRAM_CHAT_ID=
    >>"C:\PowerMonitor\.env" echo TELEGRAM_TIMEOUT_SECONDS=10
    >>"C:\PowerMonitor\.env" echo TELEGRAM_RETRY_COUNT=10
    >>"C:\PowerMonitor\.env" echo TELEGRAM_RETRY_INTERVEL=6
    >>"C:\PowerMonitor\.env" echo TELEGRAM_DISABLE_AUTO_PROXY=false
    >>"C:\PowerMonitor\.env" echo TELEGRAM_CA_FILE=
    echo   Default .env created.
)

:: ============================================================
:: Step 3: Generate all Python scripts from embedded generator
:: ============================================================
echo.
echo [3/4] Generating scripts...
"%PYTHON_EXE%" "%~dp0pm_generator.py"

if %ERRORLEVEL% neq 0 (
    echo ERROR: Script generation failed
    pause
    exit /b 1
)

:: ============================================================
:: Step 4: Create scheduled task
:: ============================================================
echo.
echo [4/4] Creating scheduled task...

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$taskName = 'PowerMonitorStartup'; " ^
  "$python = '%PYTHON_EXE%'; " ^
  "$script = 'C:\PowerMonitor\power_startup.py'; " ^
  "$existing = Get-ScheduledTask -TaskName $taskName -EA 0; " ^
  "if ($existing) { Unregister-ScheduledTask $taskName -Confirm:$false; Write-Host '  Removed existing task.' -ForegroundColor Yellow }; " ^
  "$action = New-ScheduledTaskAction -Execute $python -Argument ('\"' + $script + '\"'); " ^
  "$trigger = New-ScheduledTaskTrigger -AtStartup; " ^
  "$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest; " ^
  "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew; " ^
  "$settings.ExecutionTimeLimit = 'PT0S'; " ^
  "$task = New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Power Monitor: report + telegram + heartbeat at boot'; " ^
  "Register-ScheduledTask $taskName -InputObject $task -Force | Out-Null; " ^
  "Write-Host '  Task created: PowerMonitorStartup' -ForegroundColor Green"

if %ERRORLEVEL% neq 0 (
    echo ERROR: Failed to create scheduled task
    pause
    exit /b 1
)

:: ============================================================
:: Verification
:: ============================================================
echo.
echo =====================================================
echo   Verification
echo =====================================================
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Write-Host 'Files:' -ForegroundColor Cyan; " ^
  "foreach ($f in @('power_startup.py','power_report.py','power_heartbeat.py','send_telegram.py','.env')) { " ^
  "  $p = Join-Path 'C:\PowerMonitor' $f; " ^
  "  $ok = Test-Path $p; " ^
  "  $color = if ($ok) {'Green'} else {'Red'}; " ^
  "  $status = if ($ok) {'OK'} else {'MISSING'}; " ^
  "  Write-Host ('  ' + $f + ': ' + $status) -ForegroundColor $color " ^
  "}; " ^
  "Write-Host ''; " ^
  "Write-Host 'Scheduled Task:' -ForegroundColor Cyan; " ^
  "$t = Get-ScheduledTask 'PowerMonitorStartup' -EA 0; " ^
  "if ($t) { Write-Host ('  PowerMonitorStartup: ' + $t.State) -ForegroundColor Green } " ^
  "else { Write-Host '  PowerMonitorStartup: NOT FOUND' -ForegroundColor Red }"

echo.
echo =====================================================
echo   Setup Complete!
echo =====================================================
echo.
echo   Location : C:\PowerMonitor
echo   Task     : PowerMonitorStartup (runs at boot as SYSTEM)
echo.
echo   On every startup:
echo     1. Copies heartbeat.txt - last_heartbeat.txt
echo     2. Generates power report
echo     3. Sends report to Telegram (if enabled)
echo     4. Starts heartbeat loop
echo.
echo   To remove:
echo     Unregister-ScheduledTask -TaskName 'PowerMonitorStartup' -Confirm:$false
echo     Remove-Item C:\PowerMonitor -Recurse -Force
echo.
echo Press any key to exit...
pause >nul
