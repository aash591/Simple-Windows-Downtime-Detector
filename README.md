# Monitor Internet and Power Status on Windows

This project helps you watch basic system health on Windows.

It has 2 parts:
- Network monitor: checks internet connection and logs downtime.
- Power monitor: tracks startup, shutdown, crash, and power events.

## Main Files

- `Setup-NetworkMonitor.bat` installs the network monitor.
- `Setup-PowerMonitor.bat` installs the power monitor.
- `.env.example` is a sample config file.
- `.env` is your real config file.

## Quick Setup

1. Install Python 3.
2. Copy `.env.example` to `.env`.
3. Edit `.env` with your values.
4. Run `Setup-NetworkMonitor.bat` as Administrator.
5. Run `Setup-PowerMonitor.bat` as Administrator.
6. Restart the PC once.

## Where Output Is Saved

- Network logs: `C:\NetworkMonitor\network_monitor_log.txt`
- Network startup logs: `C:\NetworkMonitor\startup_logs`
- Power monitor files: `C:\PowerMonitor`
- Power logs: `C:\PowerMonitor\logs`

## Telegram (Optional)

If you want Telegram alerts, set these in `.env`:
- `TELEGRAM_ENABLED=true`
- `TELEGRAM_BOT_TOKEN=...`
- `TELEGRAM_CHAT_ID=...`

## Remove Setup

Open PowerShell as Administrator and run:

```powershell
Unregister-ScheduledTask -TaskName "NetworkMonitorStartup" -Confirm:$false
Unregister-ScheduledTask -TaskName "PowerMonitorStartup" -Confirm:$false
Remove-Item C:\NetworkMonitor -Recurse -Force
Remove-Item C:\PowerMonitor -Recurse -Force
```
