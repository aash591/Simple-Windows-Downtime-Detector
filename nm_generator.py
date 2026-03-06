import os


def create_files():
    dir_path = r"C:\NetworkMonitor"
    os.makedirs(dir_path, exist_ok=True)

    # ============================================================
    # 1. network_monitor.py
    # ============================================================
    monitor_content = r'''#!/usr/bin/env python3
"""Cross-platform network monitor with compact event logging."""

from __future__ import annotations

import argparse
import calendar
import os
import platform
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


DEFAULT_TARGET = "8.8.8.8"
DEFAULT_INTERVAL_SECONDS = 60.0
DEFAULT_TIMEOUT_SECONDS = 3
DEFAULT_RETRIES = 0
DEFAULT_COUNT = 0
DEFAULT_LOG_FILE = "network_monitor_log.txt"
DEFAULT_TELEGRAM_ENABLED = False
DEFAULT_TELEGRAM_TIMEOUT_SECONDS = 10
DEFAULT_TELEGRAM_RETRY_COUNT = 10
DEFAULT_TELEGRAM_RETRY_INTERVEL = 6
DEFAULT_TELEGRAM_DISABLE_AUTO_PROXY = False
DEFAULT_TELEGRAM_SSL_VERIFY = True


@dataclass(frozen=True)
class RawConfig:
    env_file: str | None
    host_name: str | None
    target: str | None
    interval_seconds: str | None
    timeout_seconds: str | None
    retries: str | None
    count: str | None
    log_file: str | None
    telegram_enabled: str | None
    telegram_bot_token: str | None
    telegram_chat_id: str | None
    telegram_timeout_seconds: str | None
    telegram_retry_count: str | None
    telegram_retry_intervel: str | None
    telegram_disable_auto_proxy: str | None
    telegram_ssl_verify: str | None
    telegram_ca_file: str | None
    telegram_start_message: str | None
    telegram_restore_message: str | None
    startup_log_file: str | None


@dataclass(frozen=True)
class Config:
    env_file: Path | None
    host_name: str
    target: str
    interval_seconds: float
    timeout_seconds: int
    retries: int
    count: int
    log_file: Path | None
    telegram_enabled: bool
    telegram_bot_token: str | None
    telegram_chat_id: str | None
    telegram_timeout_seconds: int
    telegram_retry_count: int
    telegram_retry_intervel: int
    telegram_disable_auto_proxy: bool
    telegram_ssl_verify: bool
    telegram_ca_file: Path | None
    telegram_start_message: str | None
    telegram_restore_message: str | None
    startup_log_file: Path | None


@dataclass(frozen=True)
class CheckResult:
    success: bool
    output: str
    attempts: int
    total_attempts: int


STOP_REQUESTED = False


def parse_args() -> RawConfig:
    parser = argparse.ArgumentParser(
        description="Ping a target at a fixed interval and log only important state changes."
    )
    parser.add_argument("--env-file", default=None, help="Optional path to a .env file.")
    parser.add_argument("--host-name", default=None, help="Logical host name shown in logs and messages.")
    parser.add_argument("--target", default=None, help="Host or IP address to ping.")
    parser.add_argument(
        "--interval-seconds",
        default=None,
        help="Seconds between scheduled connectivity checks.",
    )
    parser.add_argument(
        "--timeout-seconds",
        default=None,
        help="Timeout in seconds for each ping attempt.",
    )
    parser.add_argument(
        "--retries",
        default=None,
        help="Consecutive failed intervals required before declaring the connection lost.",
    )
    parser.add_argument(
        "--count",
        default=None,
        help="Optional number of scheduled checks to run before exiting.",
    )
    parser.add_argument(
        "--log-file",
        default=None,
        help="Optional event log file path.",
    )
    parser.add_argument(
        "--telegram-enabled",
        default=None,
        help="Enable Telegram notifications on reconnect (true/false).",
    )
    parser.add_argument(
        "--telegram-bot-token",
        default=None,
        help="Telegram bot token.",
    )
    parser.add_argument(
        "--telegram-chat-id",
        default=None,
        help="Telegram chat ID.",
    )
    parser.add_argument(
        "--telegram-timeout-seconds",
        default=None,
        help="HTTP timeout in seconds for Telegram requests.",
    )
    parser.add_argument(
        "--telegram-retry-count",
        default=None,
        help="Number of Telegram retry attempts after the first failure.",
    )
    parser.add_argument(
        "--telegram-retry-intervel",
        default=None,
        help="Seconds to wait between Telegram retries.",
    )
    parser.add_argument(
        "--telegram-disable-auto-proxy",
        default=None,
        help="Ignore auto-detected system proxies for Telegram requests (true/false).",
    )
    parser.add_argument(
        "--telegram-ssl-verify",
        default=None,
        help="Enable or disable SSL certificate verification for Telegram requests (true/false).",
    )
    parser.add_argument(
        "--telegram-ca-file",
        default=None,
        help="Optional PEM CA bundle path for Telegram TLS verification.",
    )
    parser.add_argument(
        "--telegram-start-message",
        default=None,
        help="Optional custom startup message template.",
    )
    parser.add_argument(
        "--telegram-restore-message",
        default=None,
        help="Optional custom restore message template.",
    )
    parser.add_argument(
        "--startup-log-file",
        default=None,
        help="Optional startup log file path used by network_startup.py.",
    )

    args = parser.parse_args()
    return RawConfig(
        env_file=args.env_file,
        host_name=args.host_name,
        target=args.target,
        interval_seconds=args.interval_seconds,
        timeout_seconds=args.timeout_seconds,
        retries=args.retries,
        count=args.count,
        log_file=args.log_file,
        telegram_enabled=args.telegram_enabled,
        telegram_bot_token=args.telegram_bot_token,
        telegram_chat_id=args.telegram_chat_id,
        telegram_timeout_seconds=args.telegram_timeout_seconds,
        telegram_retry_count=args.telegram_retry_count,
        telegram_retry_intervel=args.telegram_retry_intervel,
        telegram_disable_auto_proxy=args.telegram_disable_auto_proxy,
        telegram_ssl_verify=args.telegram_ssl_verify,
        telegram_ca_file=args.telegram_ca_file,
        telegram_start_message=args.telegram_start_message,
        telegram_restore_message=args.telegram_restore_message,
        startup_log_file=args.startup_log_file,
    )


def default_env_file() -> Path:
    return Path(__file__).resolve().with_name(".env")


def load_env_settings(path: Path | None) -> dict[str, str]:
    settings: dict[str, str] = {}
    if path is None or not path.is_file():
        return settings

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        settings[name] = value
    return settings


def resolve_setting(
    cli_value: str | None,
    env_name: str,
    env_settings: dict[str, str],
    default: str | None,
) -> str | None:
    if cli_value is not None:
        return cli_value
    if env_name in env_settings and env_settings[env_name].strip():
        return env_settings[env_name]
    process_value = os.environ.get(env_name)
    if process_value and process_value.strip():
        return process_value
    return default


def resolve_setting_aliases(
    cli_value: str | None,
    env_names: tuple[str, ...],
    env_settings: dict[str, str],
    default: str | None,
) -> str | None:
    if cli_value is not None:
        return cli_value
    for env_name in env_names:
        if env_name in env_settings and env_settings[env_name].strip():
            return env_settings[env_name]
        process_value = os.environ.get(env_name)
        if process_value and process_value.strip():
            return process_value
    return default


def resolve_host_name(
    cli_value: str | None,
    env_settings: dict[str, str],
) -> str:
    if cli_value is not None:
        return cli_value

    for env_name in ("HOST_NAME", "MONITOR_HOST_NAME"):
        if env_name in env_settings and env_settings[env_name].strip():
            return env_settings[env_name]
        process_value = os.environ.get(env_name)
        if process_value and process_value.strip():
            return process_value
    return socket.gethostname()


def parse_int(value: str | None, setting_name: str) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{setting_name} must be an integer. Received {value!r}.") from error


def parse_float(value: str | None, setting_name: str) -> float:
    try:
        return float(str(value))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{setting_name} must be a number. Received {value!r}.") from error


def parse_bool(value: str | None, setting_name: str) -> bool:
    if value is None:
        return False
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{setting_name} must be true or false. Received {value!r}.")


def resolve_optional_path(raw_path: str | None, base_directory: Path) -> Path | None:
    if raw_path is None or not raw_path.strip():
        return None
    path = Path(raw_path)
    if path.is_absolute():
        return path
    return (base_directory / path).resolve()


def parse_chat_ids(value: str | None) -> list[str]:
    if value is None:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def build_config(raw: RawConfig) -> Config:
    resolved_env_file = Path(raw.env_file).expanduser().resolve() if raw.env_file else default_env_file()
    env_settings = load_env_settings(resolved_env_file)
    base_directory = resolved_env_file.parent if resolved_env_file.parent else Path.cwd()

    target = resolve_setting(raw.target, "PING_TARGET", env_settings, DEFAULT_TARGET)
    host_name = resolve_host_name(raw.host_name, env_settings)
    interval_seconds = parse_float(
        resolve_setting(raw.interval_seconds, "PING_INTERVAL_SECONDS", env_settings, str(DEFAULT_INTERVAL_SECONDS)),
        "IntervalSeconds",
    )
    timeout_seconds = parse_int(
        resolve_setting(raw.timeout_seconds, "PING_TIMEOUT_SECONDS", env_settings, str(DEFAULT_TIMEOUT_SECONDS)),
        "TimeoutSeconds",
    )
    retries = parse_int(
        resolve_setting(raw.retries, "PING_RETRIES", env_settings, str(DEFAULT_RETRIES)),
        "Retries",
    )
    count = parse_int(
        resolve_setting(raw.count, "PING_COUNT", env_settings, str(DEFAULT_COUNT)),
        "Count",
    )
    log_file = resolve_optional_path(
        resolve_setting(raw.log_file, "PING_LOG_FILE", env_settings, DEFAULT_LOG_FILE),
        base_directory,
    )
    telegram_enabled = parse_bool(
        resolve_setting(
            raw.telegram_enabled,
            "TELEGRAM_ENABLED",
            env_settings,
            "true" if DEFAULT_TELEGRAM_ENABLED else "false",
        ),
        "TelegramEnabled",
    )
    telegram_bot_token = resolve_setting(raw.telegram_bot_token, "TELEGRAM_BOT_TOKEN", env_settings, None)
    telegram_chat_id = resolve_setting(raw.telegram_chat_id, "TELEGRAM_CHAT_ID", env_settings, None)
    telegram_timeout_seconds = parse_int(
        resolve_setting(
            raw.telegram_timeout_seconds,
            "TELEGRAM_TIMEOUT_SECONDS",
            env_settings,
            str(DEFAULT_TELEGRAM_TIMEOUT_SECONDS),
        ),
        "TelegramTimeoutSeconds",
    )
    telegram_retry_count = parse_int(
        resolve_setting_aliases(
            raw.telegram_retry_count,
            ("TELEGRAM_RETRY_COUNT", "TELEGRAM_RETRIES"),
            env_settings,
            str(DEFAULT_TELEGRAM_RETRY_COUNT),
        ),
        "TelegramRetryCount",
    )
    telegram_retry_intervel = parse_int(
        resolve_setting_aliases(
            raw.telegram_retry_intervel,
            ("TELEGRAM_RETRY_INTERVEL", "TELEGRAM_RETRY_DELAY_SECONDS"),
            env_settings,
            str(DEFAULT_TELEGRAM_RETRY_INTERVEL),
        ),
        "TelegramRetryIntervel",
    )
    telegram_disable_auto_proxy = parse_bool(
        resolve_setting(
            raw.telegram_disable_auto_proxy,
            "TELEGRAM_DISABLE_AUTO_PROXY",
            env_settings,
            "true" if DEFAULT_TELEGRAM_DISABLE_AUTO_PROXY else "false",
        ),
        "TelegramDisableAutoProxy",
    )
    telegram_ssl_verify = parse_bool(
        resolve_setting(
            raw.telegram_ssl_verify,
            "TELEGRAM_SSL_VERIFY",
            env_settings,
            "true" if DEFAULT_TELEGRAM_SSL_VERIFY else "false",
        ),
        "TelegramSslVerify",
    )
    telegram_ca_file = resolve_optional_path(
        resolve_setting(
            raw.telegram_ca_file,
            "TELEGRAM_CA_FILE",
            env_settings,
            None,
        ),
        base_directory,
    )
    telegram_start_message = resolve_setting(
        raw.telegram_start_message,
        "TELEGRAM_START_MESSAGE",
        env_settings,
        None,
    )
    telegram_restore_message = resolve_setting(
        raw.telegram_restore_message,
        "TELEGRAM_RESTORE_MESSAGE",
        env_settings,
        None,
    )
    startup_log_file = resolve_optional_path(raw.startup_log_file, base_directory)

    if not target or not target.strip():
        raise ValueError("Target must not be empty.")
    if not host_name or not host_name.strip():
        raise ValueError("HostName must not be empty.")
    if interval_seconds <= 0:
        raise ValueError("IntervalSeconds must be greater than 0.")
    if timeout_seconds < 0:
        raise ValueError("TimeoutSeconds cannot be negative.")
    if retries < 0:
        raise ValueError("Retries cannot be negative.")
    if count < 0:
        raise ValueError("Count cannot be negative.")
    if telegram_timeout_seconds <= 0:
        raise ValueError("TelegramTimeoutSeconds must be greater than 0.")
    if telegram_retry_count < 0:
        raise ValueError("TelegramRetryCount cannot be negative.")
    if telegram_retry_intervel < 0:
        raise ValueError("TelegramRetryIntervel cannot be negative.")
    if telegram_ca_file is not None and not telegram_ca_file.is_file():
        raise ValueError(f"TelegramCaFile was not found: {telegram_ca_file}")

    return Config(
        env_file=resolved_env_file,
        host_name=host_name.strip(),
        target=target.strip(),
        interval_seconds=interval_seconds,
        timeout_seconds=timeout_seconds,
        retries=retries,
        count=count,
        log_file=log_file,
        telegram_enabled=telegram_enabled,
        telegram_bot_token=telegram_bot_token.strip() if telegram_bot_token else None,
        telegram_chat_id=telegram_chat_id.strip() if telegram_chat_id else None,
        telegram_timeout_seconds=telegram_timeout_seconds,
        telegram_retry_count=telegram_retry_count,
        telegram_retry_intervel=telegram_retry_intervel,
        telegram_disable_auto_proxy=telegram_disable_auto_proxy,
        telegram_ssl_verify=telegram_ssl_verify,
        telegram_ca_file=telegram_ca_file,
        telegram_start_message=telegram_start_message.strip() if telegram_start_message else None,
        telegram_restore_message=telegram_restore_message.strip() if telegram_restore_message else None,
        startup_log_file=startup_log_file,
    )


def format_timestamp(value: datetime) -> str:
    month = calendar.month_abbr[value.month].upper()
    return f"{value:%I:%M %p} , {value:%d}-{month}-{value:%Y}"


def human_timestamp() -> str:
    return format_timestamp(datetime.now())


def format_log_line(message: str) -> str:
    return f"[{human_timestamp()}] {message}"


def format_startup_log_line(message: str) -> str:
    return f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"


def append_startup_log(log_file: Path | None, message: str) -> None:
    if log_file is None:
        return

    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(f"{format_startup_log_line(message)}\n")


def ensure_log_title(log_file: Path | None, host_name: str) -> None:
    if log_file is None:
        return

    log_file.parent.mkdir(parents=True, exist_ok=True)
    if log_file.exists() and log_file.stat().st_size > 0:
        return

    with log_file.open("a", encoding="utf-8") as handle:
        handle.write(f"NETWORK LOG | {host_name} | {human_timestamp()}\n")
        handle.write("-------\n")


def append_event_block(log_file: Path | None, lines: list[str]) -> None:
    if log_file is None or not lines:
        return

    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        for line in lines:
            handle.write(f"{line}\n")
        handle.write("-------\n")


def close_event_block(log_file: Path | None) -> None:
    if log_file is None:
        return

    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        handle.write("-------\n")


def emit(
    message: str,
    log_file: Path | None = None,
    write_to_log: bool = False,
    close_event: bool = False,
) -> str:
    line = format_log_line(message)
    print(line, flush=True)
    if write_to_log and log_file is not None:
        if close_event:
            append_event_block(log_file, [line])
        else:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            with log_file.open("a", encoding="utf-8") as handle:
                handle.write(f"{line}\n")
    return line


def format_duration(duration: timedelta) -> str:
    total_seconds = max(0, int(duration.total_seconds()))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours > 0:
        return f"{hours:02}:{minutes:02}:{seconds:02}"
    return f"{minutes:02}:{seconds:02}"


def detect_platform() -> str:
    system_name = platform.system().lower()
    if system_name == "windows":
        return "windows"
    if system_name == "linux":
        return "linux"
    raise RuntimeError(f"Unsupported operating system: {platform.system()}")


def ping_command(target: str, timeout_seconds: int) -> list[str]:
    effective_timeout = max(1, timeout_seconds)
    detected = detect_platform()
    if detected == "windows":
        return ["ping", "-n", "1", "-w", str(effective_timeout * 1000), target]
    return ["ping", "-c", "1", "-W", str(effective_timeout), target]


def ensure_ping_available() -> None:
    if shutil.which("ping") is None:
        raise RuntimeError("The 'ping' command is not available on this system.")


def extract_result_summary(output: str) -> str | None:
    if not output:
        return None
    candidate_lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in candidate_lines:
        lowered = line.lower()
        if (
            "reply from" in lowered
            or "bytes from" in lowered
            or "timed out" in lowered
            or "unreachable" in lowered
            or "100% packet loss" in lowered
        ):
            return line
    return candidate_lines[0] if candidate_lines else None


def invoke_connectivity_check(target: str, timeout_seconds: int) -> tuple[bool, str]:
    command = ping_command(target, timeout_seconds)
    effective_timeout = max(1, timeout_seconds)
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=max(effective_timeout + 2, 3),
        )
        output = (result.stdout or result.stderr or "").strip()
        return result.returncode == 0, output
    except subprocess.TimeoutExpired:
        return False, "Ping command timed out."


def invoke_connectivity_check_once(target: str, timeout_seconds: int) -> CheckResult:
    success, output = invoke_connectivity_check(target, timeout_seconds)
    return CheckResult(success, output, 1, 1)


def render_restore_message(
    template: str | None,
    host_name: str,
    target: str,
    lost_at: str,
    restored_at: str,
    downtime: str,
    attempts: int,
    total_attempts: int,
) -> str:
    if template:
        template = template.replace("\\n", "\n")

    values = {
        "host_name": host_name,
        "target": target,
        "lost_at": lost_at,
        "restored_at": restored_at,
        "downtime": downtime,
        "attempts": attempts,
        "total_attempts": total_attempts,
        "timestamp": restored_at,
    }
    if template:
        try:
            return template.format(**values)
        except KeyError as error:
            missing = error.args[0]
            raise ValueError(
                f"TELEGRAM_RESTORE_MESSAGE uses unknown placeholder {{{missing}}}."
            ) from error
    return (
        "Connection restored"
        f"\nHost: {host_name}"
        f"\nTarget: {target}"
        f"\nConnection lost at: {lost_at}"
        f"\nRestored at: {restored_at}"
        f"\nDowntime: {downtime}"
        f"\nAttempts: {attempts}/{total_attempts}"
    )


def render_start_message(
    template: str | None,
    host_name: str,
    target: str,
    interval_seconds: float,
    timeout_seconds: int,
    retries: int,
) -> str:
    if template:
        template = template.replace("\\n", "\n")

    values = {
        "host_name": host_name,
        "target": target,
        "interval_seconds": f"{interval_seconds:g}",
        "timeout_seconds": timeout_seconds,
        "retries": retries,
        "timestamp": human_timestamp(),
    }
    if template:
        try:
            return template.format(**values)
        except KeyError as error:
            missing = error.args[0]
            raise ValueError(
                f"TELEGRAM_START_MESSAGE uses unknown placeholder {{{missing}}}."
            ) from error
    return (
        "Network monitor started"
        f"\nHost: {host_name}"
        f"\nTarget: {target}"
        f"\nInterval: {values['interval_seconds']}s"
        f"\nTimeout: {timeout_seconds}s"
        f"\nRetries: {retries}"
        f"\nTime: {values['timestamp']}"
    )


def build_telegram_opener(config: Config, force_unverified: bool = False) -> urllib.request.OpenerDirector:
    if force_unverified or not config.telegram_ssl_verify:
        context = ssl._create_unverified_context()
    else:
        context = ssl.create_default_context(
            cafile=str(config.telegram_ca_file) if config.telegram_ca_file else None,
        )
    handlers: list[object] = [urllib.request.HTTPSHandler(context=context)]
    if config.telegram_disable_auto_proxy:
        handlers.insert(0, urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def is_tls_interception_error(error: Exception) -> bool:
    return "Basic Constraints of CA cert not marked critical" in str(error)


def format_telegram_error(config: Config, error: Exception) -> str:
    message = str(error)
    if not is_tls_interception_error(error):
        return message

    hints: list[str] = [
        "possible TLS interception or a malformed local CA certificate"
    ]
    if config.telegram_ssl_verify:
        hints.append("set TELEGRAM_SSL_VERIFY=false to skip certificate verification")
    if not config.telegram_disable_auto_proxy:
        hints.append("set TELEGRAM_DISABLE_AUTO_PROXY=true")
    if config.telegram_ca_file is None:
        hints.append("set TELEGRAM_CA_FILE to a PEM CA bundle if needed")
    return f"{message} ({'; '.join(hints)})"


def send_telegram_notification(
    config: Config,
    message: str,
    audit_log_file: Path | None = None,
) -> None:
    if not config.telegram_enabled:
        append_startup_log(
            audit_log_file,
            "Telegram notification skipped because TELEGRAM_ENABLED is false.",
        )
        return
    chat_ids = parse_chat_ids(config.telegram_chat_id)
    if not config.telegram_bot_token or not chat_ids:
        status = "Telegram notification skipped because TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is missing."
        emit(status)
        append_startup_log(
            audit_log_file,
            status,
        )
        return

    url = f"https://api.telegram.org/bot{config.telegram_bot_token}/sendMessage"
    retry_count = max(0, config.telegram_retry_count)
    retry_pause = max(0, config.telegram_retry_intervel)
    opener = build_telegram_opener(config)
    ssl_fallback_active = False
    for chat_id in chat_ids:
        body = urllib.parse.urlencode(
            {
                "chat_id": chat_id,
                "text": message,
            }
        ).encode("utf-8")
        request = urllib.request.Request(url=url, data=body, method="POST")

        for attempt in range(retry_count + 1):
            try:
                with opener.open(request, timeout=config.telegram_timeout_seconds) as response:
                    response.read()
                status = f"Telegram notification sent to {chat_id}"
                if ssl_fallback_active:
                    status += " (SSL verification bypassed due to TLS interception)"
                emit(status)
                append_startup_log(audit_log_file, status)
                break
            except Exception as error:  # noqa: BLE001
                if (
                    is_tls_interception_error(error)
                    and config.telegram_ssl_verify
                    and not ssl_fallback_active
                ):
                    warning = (
                        "TLS interception detected (malformed CA certificate). "
                        "Auto-retrying with SSL verification disabled for Telegram."
                    )
                    emit(warning)
                    append_startup_log(audit_log_file, warning)
                    opener = build_telegram_opener(config, force_unverified=True)
                    ssl_fallback_active = True
                    continue

                error_text = format_telegram_error(config, error)
                if attempt < retry_count:
                    retry_number = attempt + 1
                    status = f"Telegram notification [RETRY {retry_number}/{retry_count}] {chat_id}: {error_text}"
                    emit(status)
                    append_startup_log(audit_log_file, status)
                    if retry_pause > 0:
                        time.sleep(retry_pause)
                    continue
                status = f"Telegram notification failed for {chat_id}: {error_text}"
                emit(status)
                append_startup_log(audit_log_file, status)


def install_signal_handlers() -> None:
    def request_stop(_signum: int, _frame: object) -> None:
        global STOP_REQUESTED
        STOP_REQUESTED = True

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, request_stop)
        except ValueError:
            pass


def monitor(config: Config) -> int:
    ensure_ping_available()
    install_signal_handlers()
    ensure_log_title(config.log_file, config.host_name)

    checks_completed = 0
    failed_checks = 0
    consecutive_failures = 0
    failure_threshold = max(1, config.retries)
    outage_started_at: datetime | None = None
    pending_outage_log_line: str | None = None
    next_run_monotonic = time.monotonic()
    resolved_count = None if config.count == 0 else config.count

    emit(
        (
            "Script started "
            f"host={config.host_name} "
            f"target={config.target} "
            f"interval={config.interval_seconds:g}s "
            f"timeout={config.timeout_seconds}s "
            f"retries={config.retries} "
            f"loss-threshold={failure_threshold}"
        ),
        log_file=config.log_file,
        write_to_log=True,
        close_event=True,
    )
    send_telegram_notification(
        config,
        render_start_message(
            config.telegram_start_message,
            config.host_name,
            config.target,
            config.interval_seconds,
            config.timeout_seconds,
            config.retries,
        ),
        audit_log_file=config.startup_log_file,
    )

    while not STOP_REQUESTED:
        checks_completed += 1
        result = invoke_connectivity_check_once(
            config.target,
            config.timeout_seconds,
        )

        status = "UP" if result.success else "DOWN"
        if not result.success:
            failed_checks += 1

        if result.success:
            message = (
                f"{status} check={checks_completed} "
                f"host={config.host_name} "
                f"target={config.target}"
            )
        else:
            current_failures = min(consecutive_failures + 1, failure_threshold)
            message = (
                f"{status} check={checks_completed} "
                f"host={config.host_name} "
                f"target={config.target} "
                f"failures={current_failures}/{failure_threshold}"
            )
        summary = extract_result_summary(result.output)
        if summary:
            message = f"{message} details={summary}"
        emit(message)

        event_time = datetime.now()
        if result.success:
            if pending_outage_log_line is not None and outage_started_at is not None:
                restored_at = format_timestamp(event_time)
                lost_at = format_timestamp(outage_started_at)
                downtime_text = format_duration(event_time - outage_started_at)
                emit(
                    (
                        f"Connection restored target={config.target} "
                        f"host={config.host_name} "
                        f"downtime={downtime_text} "
                        f"failures={failure_threshold}/{failure_threshold}"
                    ),
                    log_file=config.log_file,
                    write_to_log=True,
                    close_event=True,
                )
                pending_outage_log_line = None
                send_telegram_notification(
                    config,
                    render_restore_message(
                        config.telegram_restore_message,
                        config.host_name,
                        config.target,
                        lost_at,
                        restored_at,
                        downtime_text,
                        failure_threshold,
                        failure_threshold,
                    ),
                )
                outage_started_at = None
            consecutive_failures = 0
        else:
            consecutive_failures += 1
            if pending_outage_log_line is None and consecutive_failures >= failure_threshold:
                outage_started_at = event_time
                lost_message = (
                    f"Connection lost target={config.target} "
                    f"host={config.host_name} "
                    f"failures={failure_threshold}/{failure_threshold}"
                )
                if summary:
                    lost_message = f"{lost_message} details={summary}"
                pending_outage_log_line = emit(
                    lost_message,
                    log_file=config.log_file,
                    write_to_log=True,
                )

        if resolved_count is not None and checks_completed >= resolved_count:
            break

        next_run_monotonic += config.interval_seconds
        sleep_for = max(0.0, next_run_monotonic - time.monotonic())
        if sleep_for > 0:
            time.sleep(sleep_for)

    if pending_outage_log_line is not None:
        close_event_block(config.log_file)

    emit(f"Stopped after {checks_completed} checks with {failed_checks} failure(s).")
    return 0 if failed_checks == 0 else 1


def main() -> int:
    try:
        config = build_config(parse_args())
        return monitor(config)
    except (RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
'''

    with open(os.path.join(dir_path, "network_monitor.py"), "w", encoding="utf-8") as f:
        f.write(monitor_content)
    print("  network_monitor.py created.")

    # ============================================================
    # 2. network_startup.py
    # ============================================================
    startup_content = r'''import argparse
import datetime
import glob
import os
import subprocess
import sys

def log(msg, log_file):
    ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    try:
        with open(log_file, 'a', encoding='utf-8') as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass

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

def read_keep(env_file, default_keep=10):
    keep = default_keep
    if not os.path.exists(env_file):
        return keep
    try:
        with open(env_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                if key.strip() == 'PING_LOG_KEEP':
                    try:
                        keep = int(value.strip())
                    except Exception:
                        pass
    except Exception:
        pass
    return keep

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true', help='Run startup tasks once and exit.')
    args = parser.parse_args()

    dir_path = r'C:\NetworkMonitor'
    startup_logs_dir = os.path.join(dir_path, 'startup_logs')
    os.makedirs(startup_logs_dir, exist_ok=True)
    env_file = os.path.join(dir_path, '.env')
    run_ts = datetime.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
    log_file = os.path.join(startup_logs_dir, f'Startup_{run_ts}.log')

    log('=== Network Monitor Started ===', log_file)
    keep = read_keep(env_file)
    prune_files(os.path.join(startup_logs_dir, 'Startup_*.log'), keep, log_file)

    cmd = [
        sys.executable,
        os.path.join(dir_path, 'network_monitor.py'),
        '--env-file',
        env_file,
        '--startup-log-file',
        log_file,
    ]
    if args.once:
        cmd.extend(['--count', '1'])
        log('One-shot mode enabled. Running one connectivity check.', log_file)
    else:
        log('Starting network_monitor.py...', log_file)

    result = subprocess.run(cmd, check=False)
    log(f"network_monitor.py exited with code {result.returncode}.", log_file)
    return result.returncode

if __name__ == '__main__':
    raise SystemExit(main())
'''

    with open(os.path.join(dir_path, "network_startup.py"), "w", encoding="utf-8") as f:
        f.write(startup_content)
    print("  network_startup.py created.")

    print("\n  Network monitor scripts generated successfully in Python!")


if __name__ == "__main__":
    create_files()
