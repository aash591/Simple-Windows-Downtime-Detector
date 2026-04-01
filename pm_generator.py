import os
import sys

def create_files():
    dir_path = r'C:\PowerMonitor'
    os.makedirs(dir_path, exist_ok=True)

    # ============================================================
    # 1. power_report.py
    # ============================================================
    report_content = r'''import subprocess
import csv
import os
import tempfile
import datetime
import argparse
import re

def load_env(env_file):
    settings = {}
    if not os.path.exists(env_file):
        return settings

    try:
        with open(env_file, 'r', encoding='utf-8') as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                    value = value[1:-1]
                settings[key.strip()] = value
    except Exception:
        return settings
    return settings

def resolve_host_name(env_settings):
    for key in ('HOST_NAME', 'MONITOR_HOST_NAME'):
        value = env_settings.get(key) or os.environ.get(key)
        if value and value.strip():
            return value.strip()
    return (os.environ.get('COMPUTERNAME') or 'UNKNOWN').strip() or 'UNKNOWN'

def clean_event_value(value):
    return value.strip().strip('.').strip('"').strip("'")

def extract_shutdown_user(message):
    patterns = [
        r'on behalf of user\s+(.+?)\s+for the following reason:',
        r'behalf of user\s+(.+?)\s+for the following reason:',
        r'user\s+(.+?)\s+for the following reason:'
    ]
    for pattern in patterns:
        match = re.search(pattern, message, re.IGNORECASE)
        if match:
            user_name = clean_event_value(match.group(1))
            if user_name:
                return user_name
    return 'Unknown'

def extract_shutdown_process(message):
    match = re.search(r'process\s+(.+?)\s*\(', message, re.IGNORECASE)
    if not match:
        return 'Unknown'
    process_name = clean_event_value(match.group(1))
    return process_name or 'Unknown'

def parse_events(days):
    with tempfile.NamedTemporaryFile(suffix='.csv', delete=False) as tf:
        tf.close()
        tmp_csv = tf.name
    
    ps_cmd = f"""
$start = (Get-Date).AddDays(-{days})
$events = Get-WinEvent -FilterHashtable @{{
    LogName = @('System', 'Application')
    Id = @(1, 12, 13, 41, 42, 1001, 1074, 6006, 6008)
    StartTime = $start
}} -ErrorAction SilentlyContinue | Where-Object {{
    $_.Id -in 12, 13, 41, 42, 1074, 6006, 6008 -or
    ($_.Id -eq 1 -and $_.ProviderName -eq 'Microsoft-Windows-Power-Troubleshooter') -or
    ($_.Id -eq 1001 -and $_.ProviderName -eq 'Windows Error Reporting' -and $_.Message -match 'BugCheck|BlueScreen')
}}
$events | Select-Object Id, ProviderName, @{{N='TimeCreated';E={{$_.TimeCreated.ToString('o')}}}}, @{{N='Message';E={{$_.Message -replace "`r", "" -replace "`n", "    "}}}} | Export-Csv -Path '{tmp_csv}' -NoTypeInformation -Encoding UTF8
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    
    events = []
    if os.path.exists(tmp_csv):
        with open(tmp_csv, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    parsed = datetime.datetime.fromisoformat(row['TimeCreated'].replace('Z', '+00:00'))
                    row['TimeCreated'] = parsed.replace(tzinfo=None) if parsed.tzinfo else parsed
                except Exception:
                    try:
                        row['TimeCreated'] = datetime.datetime.fromisoformat(row['TimeCreated'][:19])
                    except Exception:
                        continue
                events.append(row)
        try: os.remove(tmp_csv)
        except: pass
    return events

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('-Days', type=int, default=7)
    parser.add_argument('-MaxEvents', type=int, default=20)
    parser.add_argument('-OutFile', type=str, required=True)
    args = parser.parse_args()

    dir_path = os.path.dirname(os.path.abspath(__file__))
    env_settings = load_env(os.path.join(dir_path, '.env'))
    host_name = resolve_host_name(env_settings)
    now = datetime.datetime.now()
    gen_date = now.strftime('%d-%m-%Y  %I:%M:%S %p')
    raw_events = parse_events(args.Days)
    
    processed_events = []
    # Identify fast start/wake and process msgs
    for e in raw_events:
        eid = int(e['Id'])
        provider = e['ProviderName']
        msg = e['Message']
        time = e['TimeCreated']
        
        detail = ''
        etype = 'Unknown'
        icon = ' ? '
        label = 'UNKNOWN'
        severity = 'INFO'
        recognized = False
        
        if eid == 41 and provider == 'Microsoft-Windows-Kernel-Power':
            recognized = True
            etype, icon, label, severity = 'CRASH', '!!!', 'UNEXPECTED SHUTDOWN / CRASH', 'CRITICAL'
        elif eid == 1074 and provider == 'User32':
            recognized = True
            action = 'Restart' if 'restart' in msg.lower() else 'Shutdown'
            who = extract_shutdown_user(msg)
            
            process = extract_shutdown_process(msg)
            proc_name = os.path.basename(process)
            
            fp = proc_name
            if 'StartMenuExperienceHost' in proc_name: fp = 'Start Menu'
            elif 'shutdown.exe' in proc_name.lower(): fp = 'Shutdown cmd'
            elif 'wininit.exe' in proc_name.lower(): fp = 'Windows Update'
            elif 'svchost.exe' in proc_name.lower(): fp = 'Windows Service'
            
            detail = f"User: {who} | Source: {fp}"
            icon = ' R ' if action == 'Restart' else 'OFF'
            label = 'RESTART INITIATED' if action == 'Restart' else 'SHUTDOWN INITIATED'
            etype = action
        elif eid == 12 and provider == 'Microsoft-Windows-Kernel-General':
            recognized = True
            etype, icon, label = 'Startup', ' ON', 'PC TURNED ON (Cold Boot)'
        elif eid == 42 and provider == 'Microsoft-Windows-Kernel-Power':
            recognized = True
            # check fast startup
            is_fast = False
            for sd in raw_events:
                if sd['Id'] == '1074' and sd['ProviderName'] == 'User32':
                    diff = (time - sd['TimeCreated']).total_seconds()
                    if 0 <= diff <= 10:
                        is_fast = True
                        break
            if is_fast:
                etype, icon, label, severity = 'FastStartup', 'ZZZ', 'FAST STARTUP HIBERNATE', 'NOTE'
            else:
                etype, icon, label = 'Sleep', 'ZZZ', 'PC WENT TO SLEEP'
        elif eid == 1 and provider == 'Microsoft-Windows-Power-Troubleshooter':
            recognized = True
            is_fw = False
            for sd in raw_events:
                if sd['Id'] == '1074' and sd['ProviderName'] == 'User32' and 'restart' not in sd['Message'].lower():
                    diff = (time - sd['TimeCreated']).total_seconds()
                    if 0 <= diff <= 120:
                        is_fw = True
                        break
            if is_fw:
                etype, icon, label = 'FastWake', ' ON', 'PC TURNED ON (Fast Startup)'
            else:
                etype, icon, label = 'Wake', '>>>', 'PC WOKE UP FROM SLEEP'
        elif eid == 1001 and provider == 'Windows Error Reporting':
            recognized = True
            etype, icon, label, severity = 'BSOD', '!!!', 'BLUE SCREEN (BSOD)', 'CRITICAL'
            detail = msg[:50].strip()
        elif eid == 6006 and provider == 'EventLog':
            recognized = True
            etype, icon, label, severity = 'LogStop', ' . ', 'SHUTDOWN COMPLETED', 'OK'
        elif eid == 6008 and provider == 'EventLog':
            recognized = True
            etype, icon, label, severity = 'DirtyLog', '!!!', 'PREVIOUS SHUTDOWN WAS NOT CLEAN', 'WARNING'
        elif eid == 13 and provider == 'Microsoft-Windows-Kernel-General':
            recognized = True
            etype, icon, label = 'OSShutdown', ' . ', 'OS SHUTTING DOWN'
        
        if not recognized:
            continue
             
        processed_events.append({
            'Time': time,
            'Sort': time,
            'Type': etype,
            'Icon': icon,
            'Label': label,
            'Detail': detail,
            'Severity': severity,
            'RawId': eid
        })
        
    last_alive = None
    hb_interval = 60
    hb_estimates = []
    candidates = ['last_heartbeat.txt', 'heartbeat.txt', 'heartbeat.bak', 'last_alive.txt']
    for cand in candidates:
        if last_alive: break
        p = os.path.join(dir_path, cand)
        if not os.path.exists(p): continue
        try:
            with open(p, 'r', encoding='utf-8') as f:
                content = f.read()
                if '\x00' in content or 'LAST_ALIVE=' not in content: continue
                for line in content.splitlines():
                    if line.startswith('LAST_ALIVE='):
                        try: last_alive = datetime.datetime.strptime(line.split('=')[1].strip(), '%Y-%m-%d %H:%M:%S')
                        except: pass
                    if line.startswith('INTERVAL_SECONDS='):
                        try: hb_interval = int(line.split('=')[1])
                        except: pass
        except: pass

    history_file = os.path.join(dir_path, 'heartbeat_history.log')
    if os.path.exists(history_file):
        try:
            with open(history_file, 'r', encoding='utf-8') as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line or '|' not in line:
                        continue
                    ts_text, interval_text = line.split('|', 1)
                    try:
                        hb_estimates.append({
                            'Time': datetime.datetime.strptime(ts_text.strip(), '%Y-%m-%d %H:%M:%S'),
                            'Interval': int(interval_text.strip())
                        })
                    except Exception:
                        pass
        except Exception:
            pass

    if last_alive:
        hb_estimates.append({'Time': last_alive, 'Interval': hb_interval})

    if hb_estimates:
        hb_estimates.sort(key=lambda x: x['Time'])
        deduped_hb = []
        seen_hb = set()
        for hb in hb_estimates:
            key = (hb['Time'], hb['Interval'])
            if key in seen_hb:
                continue
            seen_hb.add(key)
            deduped_hb.append(hb)
        hb_estimates = deduped_hb

    processed_events.sort(key=lambda x: x['Sort'])
    if args.MaxEvents > 0 and len(processed_events) > args.MaxEvents:
        processed_events = processed_events[-args.MaxEvents:]

    if last_alive:
        injected = False
        crashes = [e for e in processed_events if e['RawId']==41]
        for c in crashes:
            if last_alive < c['Time']:
                processed_events.append({
                    'Time': last_alive,
                    'Sort': last_alive + datetime.timedelta(seconds=1),
                    'Type': 'PowerLossEstimate',
                    'Icon': 'Heart Beat',
                    'Label': 'LAST KNOWN ALIVE',
                    'Detail': f"Last heartbeat at {last_alive.strftime('%I:%M:%S %p')} (interval: {hb_interval}s)",
                    'Severity': 'INFO',
                    'RawId': 0
                })
                injected = True
        if injected:
            processed_events.sort(key=lambda x: x['Sort'])

    c_crashes = len([e for e in processed_events if e['RawId']==41])
    c_bsods = len([e for e in processed_events if e['RawId']==1001])
    c_dirty = len([e for e in processed_events if e['RawId']==6008])
    c_clean = len([e for e in processed_events if e['Type'] in ('Shutdown','LogStop')])
    c_restarts = len([e for e in processed_events if e['Type']=='Restart'])
    c_startups = len([e for e in processed_events if e['Type'] in ('Startup','FastWake')])

    out = [f"POWER REPORT | {host_name} | {gen_date}", f"Last {len(processed_events)} events (searched {args.Days} days)", ""]
    if c_crashes != 0 or c_bsods != 0 or c_dirty != 0:
        iss = []
        if c_crashes > 0: iss.append(f"{c_crashes} crash(es)")
        if c_bsods > 0: iss.append(f"{c_bsods} BSOD(s)")
        if c_dirty > 0: iss.append(f"{c_dirty} dirty shutdown(s)")
        out.append("[!!] " + ", ".join(iss))
    if last_alive: out.append(f"[HB] Last alive: {last_alive.strftime('%I:%M:%S %p')} | Interval: {hb_interval}s")
    out.append(f"Shutdowns:{c_clean}")
    out.append(f"Restarts:{c_restarts}")
    out.append(f"Startups:{c_startups}")
    out.append(f"Crashes:{c_crashes}")
    out.append(f"BSODs:{c_bsods}")
    out.append("")

    dt_map = {}
    on_types = {'Startup', 'FastWake', 'Wake'}
    precise_off_types = {'LogStop', 'FastStartup', 'OSShutdown', 'Sleep', 'PowerLossEstimate'}
    fallback_off_types = {'Shutdown', 'Restart'}
    for i, ev in enumerate(processed_events):
        if ev['Type'] not in on_types:
            continue

        off_time = None
        prev_on_time = None
        fallback_time = None
        for j in range(i - 1, -1, -1):
            prev_ev = processed_events[j]
            prev_type = prev_ev['Type']
            if prev_type in on_types:
                prev_on_time = prev_ev['Time']
                break
            if prev_type in precise_off_types:
                off_time = prev_ev['Time']
                break
            if fallback_time is None and prev_type in fallback_off_types:
                fallback_time = prev_ev['Time']

        has_precise_off = off_time is not None
        off_time = off_time or fallback_time
        if not has_precise_off and hb_estimates:
            hb_time = None
            for hb in reversed(hb_estimates):
                if hb['Time'] >= ev['Time']:
                    continue
                if prev_on_time and hb['Time'] <= prev_on_time:
                    break
                hb_time = hb['Time']
                break
            if hb_time and (off_time is None or hb_time > off_time):
                off_time = hb_time
        if not off_time or ev['Time'] <= off_time:
            continue

        diff = (ev['Time'] - off_time).total_seconds()
        tm = int(diff // 60)
        if tm >= 1:
            d = int(diff // 86400)
            h = int((diff % 86400) // 3600)
            m = int((diff % 3600) // 60)
            p = []
            if d>0: p.append(f"{d} day{'s' if d!=1 else ''}")
            if h>0: p.append(f"{h} hr{'s' if h!=1 else ''}")
            if m>0: p.append(f"{m}m")
            if p: dt_map[i] = " ".join(p)
        elif diff >= 1:
            dt_map[i] = f"{int(diff)}s"

    out.append("--- TIMELINE ---")
    prev = ""
    first_in_day = True
    for i in range(len(processed_events)-1, -1, -1):
        ev = processed_events[i]
        ds = ev['Time'].strftime('%d %b %Y, %A')
        ts = ev['Time'].strftime('%I:%M %p')
        if ds != prev:
            out.append("")
            out.append(f"[ {ds} ]")
            prev = ds
            first_in_day = True
        elif not first_in_day:
            out.append("")
        sv = ' !!' if ev['Severity'] == 'CRITICAL' else (' !' if ev['Severity'] == 'WARNING' else '')
        uid = ev['RawId'] if ev['RawId'] != 0 else ev['Icon']
        out.append(f"  {ts} [{uid}] {ev['Label']}{sv}")
        if ev['Detail']:
            out.append(f"      Details: {ev['Detail']}")
        if i in dt_map:
            out.append(f"  ---- DOWN TIME : {dt_map[i]} ----")
        first_in_day = False
        
    if not processed_events: out.append("  No events found.")
    out.append("")
    
    with open(args.OutFile, 'w', encoding='utf-8') as f:
        f.write("\n".join(out))
    print(f"  Report saved to: {args.OutFile}")

if __name__ == '__main__':
    main()
'''

    with open(os.path.join(dir_path, 'power_report.py'), 'w', encoding='utf-8') as f:
        f.write(report_content)
    print("  power_report.py created.")

    # ============================================================
    # 2. send_telegram.py
    # ============================================================
    telegram_content = r'''import os
import ssl
import urllib.request
import urllib.parse
import sys
import argparse
import time

def load_env_settings():
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
    settings = {}
    if not os.path.exists(env_path):
        return settings
    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                settings[key.strip()] = value.strip()
    except Exception:
        return settings
    return settings

def parse_bool(value, default=False):
    if value is None:
        return default
    normalized = str(value).strip().lower()
    if normalized in ('1', 'true', 'yes', 'on'):
        return True
    if normalized in ('0', 'false', 'no', 'off'):
        return False
    return default

def build_telegram_opener(disable_auto_proxy=False, ssl_verify=True, ca_file=None):
    if not ssl_verify:
        context = ssl._create_unverified_context()
    else:
        context = ssl.create_default_context(cafile=ca_file or None)
    handlers = [urllib.request.HTTPSHandler(context=context)]
    if disable_auto_proxy:
        handlers.insert(0, urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)

def is_tls_interception_error(error):
    return 'Basic Constraints of CA cert not marked critical' in str(error)

def format_telegram_error(disable_auto_proxy, ssl_verify, ca_file, error):
    message = str(error)
    if not is_tls_interception_error(error):
        return message

    hints = ['possible TLS interception or a malformed local CA certificate']
    if ssl_verify:
        hints.append('set TELEGRAM_SSL_VERIFY=false to skip certificate verification')
    if not disable_auto_proxy:
        hints.append('set TELEGRAM_DISABLE_AUTO_PROXY=true')
    if not ca_file:
        hints.append('set TELEGRAM_CA_FILE to a PEM CA bundle if needed')
    return f"{message} ({'; '.join(hints)})"

def split_text(text, max_len):
    if len(text) <= max_len:
        return [text]

    chunks = []
    chunk = ''
    for line in text.split('\n'):
        candidate = line if not chunk else chunk + '\n' + line
        if len(candidate) <= max_len:
            chunk = candidate
            continue
        if chunk:
            chunks.append(chunk)
            chunk = ''
        while len(line) > max_len:
            chunks.append(line[:max_len])
            line = line[max_len:]
        chunk = line
    if chunk:
        chunks.append(chunk)
    return chunks if chunks else ['']

def send_message(opener, base_url, chat_id, text, timeout):
    data = urllib.parse.urlencode({'chat_id': chat_id, 'text': text}).encode('utf-8')
    req = urllib.request.Request(base_url, data=data)
    with opener.open(req, timeout=timeout) as response:
        response.read()

def send_telegram(file_path, bot_token, chat_ids, timeout=10, retry_count=10, retry_intervel=6):
    had_error = False
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            text = f.read()
    except Exception as e:
        print(f"File read error: {e}")
        return 1

    max_len = 4000
    base_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    retry_count = max(0, retry_count)
    retry_pause = max(0, retry_intervel)
    env_settings = load_env_settings()
    disable_auto_proxy = parse_bool(env_settings.get('TELEGRAM_DISABLE_AUTO_PROXY'), default=False)
    ssl_verify = parse_bool(env_settings.get('TELEGRAM_SSL_VERIFY'), default=True)
    ca_file = env_settings.get('TELEGRAM_CA_FILE') or None
    if ca_file and not os.path.isabs(ca_file):
        ca_file = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ca_file))
    opener = build_telegram_opener(disable_auto_proxy=disable_auto_proxy, ssl_verify=ssl_verify, ca_file=ca_file)
    ssl_fallback_active = False

    for chat_id in [c.strip() for c in chat_ids.split(',') if c.strip()]:
        chunks = split_text(text, max_len)
        chat_failed = False
        for index, chunk in enumerate(chunks, start=1):
            label = chat_id if len(chunks) == 1 else f"{chat_id} part {index}/{len(chunks)}"
            payload = chunk if len(chunks) == 1 else f"[Part {index}/{len(chunks)}]\n{chunk}"
            sent = False
            for attempt in range(retry_count + 1):
                try:
                    send_message(opener, base_url, chat_id, payload, timeout)
                    msg = f"  [OK] Sent to {label}"
                    if ssl_fallback_active:
                        msg += " (SSL verification bypassed due to TLS interception)"
                    print(msg)
                    sent = True
                    break
                except Exception as e:
                    if is_tls_interception_error(e) and ssl_verify and not ssl_fallback_active:
                        print("  [WARN] TLS interception detected (malformed CA certificate). Auto-retrying without SSL verification.")
                        opener = build_telegram_opener(disable_auto_proxy=disable_auto_proxy, ssl_verify=False, ca_file=None)
                        ssl_fallback_active = True
                        continue

                    error_text = format_telegram_error(disable_auto_proxy, ssl_verify, ca_file, e)
                    if attempt < retry_count:
                        print(f"  [RETRY {attempt + 1}/{retry_count}] {label} : {error_text}")
                        if retry_pause > 0:
                            time.sleep(retry_pause)
                    else:
                        had_error = True
                        chat_failed = True
                        print(f"  [ERROR] {label} : {error_text}")
            if chat_failed and not sent:
                break

    return 1 if had_error else 0

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('-FilePath', required=True)
    parser.add_argument('-BotToken', required=True)
    parser.add_argument('-ChatId', required=True)
    parser.add_argument('-Timeout', type=int, default=10)
    parser.add_argument('-RetryCount', '-Retries', dest='RetryCount', type=int, default=10)
    parser.add_argument('-RetryIntervel', '-RetryDelay', dest='RetryIntervel', type=int, default=6)
    args = parser.parse_args()
    sys.exit(send_telegram(args.FilePath, args.BotToken, args.ChatId, args.Timeout, args.RetryCount, args.RetryIntervel))
'''
    with open(os.path.join(dir_path, 'send_telegram.py'), 'w', encoding='utf-8') as f:
        f.write(telegram_content)
    print("  send_telegram.py created.")

    # ============================================================
    # 3. power_heartbeat.py
    # ============================================================
    heartbeat_content = r'''import time
import os
import datetime
import shutil

def main():
    dir_path = r'C:\PowerMonitor'
    hb_file = os.path.join(dir_path, 'heartbeat.txt')
    hb_tmp = os.path.join(dir_path, 'heartbeat.tmp')
    hb_bak = os.path.join(dir_path, 'heartbeat.bak')
    env_file = os.path.join(dir_path, '.env')
    
    interval = 60
    if os.path.exists(env_file):
        try:
            with open(env_file, 'r', encoding='utf-8') as f:
                for line in f:
                    if line.strip().startswith('HEARTBEAT_INTERVAL_SECONDS'):
                        parts = line.split('=')
                        if len(parts) == 2:
                            try: interval = int(parts[1].strip())
                            except: pass
        except: pass
                            
    while True:
        now = datetime.datetime.now()
        now_utc = datetime.datetime.utcnow()
        content = f"LAST_ALIVE={now.strftime('%Y-%m-%d %H:%M:%S')}\nTIMESTAMP_UTC={now_utc.strftime('%Y-%m-%d %H:%M:%S')}\nINTERVAL_SECONDS={interval}\n"
        
        try:
            with open(hb_tmp, 'w', encoding='utf-8') as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
                
            if os.path.exists(hb_file):
                os.replace(hb_tmp, hb_file)
            else:
                os.rename(hb_tmp, hb_file)
            shutil.copy2(hb_file, hb_bak)
        except Exception:
            pass
            
        time.sleep(interval)

if __name__ == '__main__':
    main()
'''
    with open(os.path.join(dir_path, 'power_heartbeat.py'), 'w', encoding='utf-8') as f:
        f.write(heartbeat_content)
    print("  power_heartbeat.py created.")

    # ============================================================
    # 4. power_startup.py
    # ============================================================
    startup_content = r'''import os
import sys
import argparse
import datetime
import shutil
import glob
import subprocess
import power_heartbeat

def log(msg, log_file):
    ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    try:
        with open(log_file, 'a', encoding='utf-8') as f:
            f.write(f"[{ts}] {msg}\n")
    except: pass

def prune_files(pattern, keep, log_file):
    if keep <= 0:
        return
    files = glob.glob(pattern)
    files.sort(key=os.path.getmtime, reverse=True)
    for f in files[keep:]:
        try:
            os.remove(f)
            log(f"Deleted: {os.path.basename(f)}", log_file)
        except Exception as e:
            log(f"Delete error for {os.path.basename(f)}: {e}", log_file)

def read_heartbeat_snapshot(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()
        if '\x00' in content or 'LAST_ALIVE=' not in content:
            return None

        last_alive = None
        interval = 60
        for line in content.splitlines():
            if line.startswith('LAST_ALIVE='):
                try:
                    last_alive = datetime.datetime.strptime(line.split('=', 1)[1].strip(), '%Y-%m-%d %H:%M:%S')
                except Exception:
                    return None
            elif line.startswith('INTERVAL_SECONDS='):
                try:
                    interval = int(line.split('=', 1)[1].strip())
                except Exception:
                    pass

        if not last_alive:
            return None
        return {'last_alive': last_alive, 'interval': interval}
    except Exception:
        return None

def append_heartbeat_history(history_file, snapshot_info, log_file):
    entry = f"{snapshot_info['last_alive'].strftime('%Y-%m-%d %H:%M:%S')}|{snapshot_info['interval']}"
    try:
        last_entry = ''
        if os.path.exists(history_file):
            with open(history_file, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line:
                        last_entry = line
        if last_entry == entry:
            return
        with open(history_file, 'a', encoding='utf-8') as f:
            f.write(entry + '\n')
        log(f"Heartbeat history appended: {entry}", log_file)
    except Exception as e:
        log(f"Heartbeat history error: {e}", log_file)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true', help='Run startup tasks once and exit.')
    args = parser.parse_args()

    dir_path = r'C:\PowerMonitor'
    logs_dir = os.path.join(dir_path, 'logs')
    startup_logs_dir = os.path.join(dir_path, 'startup_logs')
    os.makedirs(logs_dir, exist_ok=True)
    os.makedirs(startup_logs_dir, exist_ok=True)
    env_file = os.path.join(dir_path, '.env')
    run_ts = datetime.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
    log_file = os.path.join(startup_logs_dir, f'Startup_{run_ts}.log')

    log('=== Power Monitor Started ===', log_file)

    days = 7
    max_ev = 20
    keep = 10
    send_tg = False
    token = ''
    chat_id = ''
    tg_timeout = 10
    tg_retry_count = 10
    tg_retry_intervel = 6

    if os.path.exists(env_file):
        try:
            with open(env_file, 'r', encoding='utf-8') as f:
                for line in f:
                    if line.strip().startswith('#'): continue
                    if 'POWER_LOG_DAYS' in line:
                        try: days = int(line.split('=')[1].strip())
                        except: pass
                    if 'POWER_LOG_EVENT_COUNT' in line:
                        try: max_ev = int(line.split('=')[1].strip())
                        except: pass
                    if 'POWER_LOG_KEEP' in line:
                        try: keep = int(line.split('=')[1].strip())
                        except: pass
                    if 'POWER_LOG_TELEGRAM=true' in line.replace(' ',''):
                        send_tg = True
                    if 'TELEGRAM_BOT_TOKEN' in line: token = line.split('=', 1)[1].strip()
                    if 'TELEGRAM_CHAT_ID' in line: chat_id = line.split('=', 1)[1].strip()
                    if 'TELEGRAM_TIMEOUT_SECONDS' in line:
                        try: tg_timeout = int(line.split('=')[1].strip())
                        except: pass
                    if 'TELEGRAM_RETRY_COUNT' in line:
                        try: tg_retry_count = int(line.split('=')[1].strip())
                        except: pass
                    if 'TELEGRAM_RETRIES' in line:
                        try: tg_retry_count = int(line.split('=')[1].strip())
                        except: pass
                    if 'TELEGRAM_RETRY_INTERVEL' in line:
                        try: tg_retry_intervel = int(line.split('=')[1].strip())
                        except: pass
                    if 'TELEGRAM_RETRY_DELAY_SECONDS' in line:
                        try: tg_retry_intervel = int(line.split('=')[1].strip())
                        except: pass
        except Exception as e:
            log(f"Env read error: {e}", log_file)

    prune_files(os.path.join(startup_logs_dir, 'Startup_*.log'), keep, log_file)

    hb = os.path.join(dir_path, 'heartbeat.txt')
    hb_bak = os.path.join(dir_path, 'heartbeat.bak')
    last_hb = os.path.join(dir_path, 'last_heartbeat.txt')
    hb_history = os.path.join(dir_path, 'heartbeat_history.log')
    
    snapshot = None
    snapshot_info = None
    for cand in [hb, hb_bak]:
        if not os.path.exists(cand):
            continue
        snapshot_info = read_heartbeat_snapshot(cand)
        if snapshot_info:
            snapshot = cand
            break
            
    if snapshot:
        try:
            shutil.copy2(snapshot, last_hb)
            append_heartbeat_history(hb_history, snapshot_info, log_file)
            log(f"Preserved heartbeat -> last_heartbeat.txt from {os.path.basename(snapshot)}", log_file)
        except Exception as e:
            log(f"Error copying heartbeat: {e}", log_file)
    else:
        log("WARNING: no valid heartbeat snapshot found, skipped copy", log_file)

    hb_thread = None
    if args.once:
        log("One-shot mode enabled. Skipping heartbeat loop.", log_file)
    else:
        log("Starting heartbeat loop in background thread...", log_file)
        import threading
        hb_thread = threading.Thread(target=power_heartbeat.main, daemon=True)
        hb_thread.start()

    report_file = os.path.join(logs_dir, f"PowerEvents_{run_ts}.txt")
    
    log("Generating report...", log_file)
    try:
        subprocess.run([sys.executable, os.path.join(dir_path, 'power_report.py'), '-Days', str(days), '-MaxEvents', str(max_ev), '-OutFile', report_file], check=True)
        log("Report done.", log_file)
    except Exception as e:
        log(f"Report error: {e}", log_file)

    prune_files(os.path.join(logs_dir, 'PowerEvents_*.txt'), keep, log_file)

    if send_tg and token and chat_id and os.path.exists(report_file):
        log("Sending to Telegram...", log_file)
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    os.path.join(dir_path, 'send_telegram.py'),
                    '-FilePath', report_file,
                    '-BotToken', token,
                    '-ChatId', chat_id,
                    '-Timeout', str(tg_timeout),
                    '-RetryCount', str(tg_retry_count),
                    '-RetryIntervel', str(tg_retry_intervel)
                ],
                check=False,
                capture_output=True,
                text=True
            )
            if result.stdout:
                for line in result.stdout.splitlines():
                    if line.strip():
                        log(f"Telegram: {line}", log_file)
            if result.stderr:
                for line in result.stderr.splitlines():
                    if line.strip():
                        log(f"Telegram stderr: {line}", log_file)
            if result.returncode == 0:
                log("Telegram sent.", log_file)
            else:
                log(f"Telegram send failed with exit code {result.returncode}.", log_file)
        except Exception as e:
            log(f"Telegram error: {e}", log_file)

    if args.once:
        log("Startup tasks complete. Exiting after one-shot run.", log_file)
        return

    log("Startup tasks complete. Keeping process alive for heartbeat...", log_file)
    while True:
        hb_thread.join(60)
        if not hb_thread.is_alive():
            break

if __name__ == '__main__':
    main()
'''
    with open(os.path.join(dir_path, 'power_startup.py'), 'w', encoding='utf-8') as f:
        f.write(startup_content)
    print("  power_startup.py created.")

    print("\n  All scripts generated successfully in Python!")

if __name__ == '__main__':
    create_files()
