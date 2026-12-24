@echo off
setlocal
REM Starts the 3 services, each in its own window:
REM   Poster Generator SLM  http://127.0.0.1:5000
REM   Offer Video SLM       http://127.0.0.1:5050
REM   Vendor SLM (dev)      http://localhost:8000
REM Any old copy (an earlier window, or whatever still listens on 5000 / 5050 / 8000) is stopped first.
REM Close a window (or press Ctrl+C in it) to stop that service.

set POSTER_DIR=D:\SLM
set VIDEO_DIR=D:\agent\restaurant_cinimatic_ads_handover\restaurant_cinimatic_ads
set SLM_DIR=D:\vendor_slm

echo Stopping old services...
REM 1) the windows this script opened last time (and everything running in them)
for %%T in ("Poster SLM :5000" "Video SLM :5050" "Vendor SLM :8000") do (
  taskkill /F /T /FI "WINDOWTITLE eq %%~T*" >nul 2>&1
)
REM 2) whatever still listens on the ports, with its parent when that is the same script
REM    (Flask's auto-reloader keeps a parent process that would otherwise be left behind)
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ports = 5000,5050,8000;" ^
  "foreach ($port in $ports) {" ^
  "  $pids = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique;" ^
  "  foreach ($p in $pids) {" ^
  "    $proc = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $p) -ErrorAction SilentlyContinue;" ^
  "    if (-not $proc) { continue }" ^
  "    $parent = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $proc.ParentProcessId) -ErrorAction SilentlyContinue;" ^
  "    if ($parent -and $parent.Name -eq 'python.exe' -and $parent.CommandLine -match '(run_server|app|web)\.py') { & taskkill /F /T /PID $parent.ProcessId 2>&1 | Out-Null }" ^
  "    & taskkill /F /T /PID $p 2>&1 | Out-Null;" ^
  "    Write-Host ('  stopped old process on port ' + $port + ' (pid ' + $p + ')')" ^
  "  }" ^
  "}" ^
  "$deadline = (Get-Date).AddSeconds(15);" ^
  "while ((Get-NetTCPConnection -State Listen -LocalPort $ports -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 300 }" ^
  "$busy = Get-NetTCPConnection -State Listen -LocalPort $ports -ErrorAction SilentlyContinue | Select-Object -ExpandProperty LocalPort -Unique;" ^
  "if ($busy) { Write-Host ('  WARNING: still in use: ' + ($busy -join ', ') + ' - that service may fail to start.') } else { Write-Host '  ports 5000, 5050, 8000 are free.' }"

echo Starting Poster server (port 5000)...
start "Poster SLM :5000" /D "%POSTER_DIR%" cmd /k python run_server.py

echo Starting Video server (port 5050)...
start "Video SLM :5050" /D "%VIDEO_DIR%" cmd /k "set FLASK_PORT=5050&& python app.py"

REM give the two generators a moment before the chat server starts
ping -n 6 127.0.0.1 >nul

echo Starting Vendor SLM (port 8000, dev test page)...
start "Vendor SLM :8000" /D "%SLM_DIR%" cmd /k python web.py --dev

echo.
echo All 3 started. Test page: http://localhost:8000
endlocal
