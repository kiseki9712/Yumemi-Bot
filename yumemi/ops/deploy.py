"""Operate a private MaiBot workspace using the v1.4.10 host controls."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from urllib.request import urlopen
from uuid import uuid4
from zipfile import ZipFile

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib


REPO = Path(__file__).resolve().parents[2]
RUNTIME = REPO / ".yumemi-runtime"
ONEBOT_REV = "bc3e98d1bae330d8e6ef633ad4bf14b3d727b883"
ONEBOT_URL = f"https://codeload.github.com/Mai-with-u/MaiBot-SnowLuma-Adapter/zip/{ONEBOT_REV}"
ONEBOT_HASH = "d34dcdca585d6432a0d3c713d84296f5f970912a83058f6c68bd1a86bc28fc86"
ONEBOT_CONFIG_VERSION = "2.8.0"
NAPCAT_URL = "https://gitcode.com/kongdaokeji/NapCatQQ/releases/download/v4.18.42/NapCat.Shell.Windows.Node.zip"
NAPCAT_HASH = "77397ac38d66f46383e48f08f35d5f9d37ec575c22069f62d6c600e73b4521ed"
DEFAULT_BLOCK = '[defaults.group]\ndefault_action = "block"\n\n[defaults.private]\ndefault_action = "block"\n'
EXTERNAL_ADAPTERS = ("qq_official_adapter", "telegram_adapter", "weixin_clawbot_adapter")
MAIBOT_VERSION = "1.4.10"

sys.path.insert(0, str(REPO))

from src.common.process_lease import ProcessLease, instance_lock_path  # noqa: E402
from src.host.config import HostConfig, load_host_config, save_host_config  # noqa: E402
from src.host.registry import Registry  # noqa: E402


def source_cli(root: Path, *command: str, capture: bool = False) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        [sys.executable, "-m", "src.cli.tool", *command, "--directory", str(root)],
        cwd=REPO, env=env, encoding="utf-8", check=True, capture_output=capture,
    )


def is_reserved_name(value: str) -> bool:
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(value)
    return PureWindowsPath(value).is_reserved()


def records(root: Path):
    entries = Registry(root).list_bots()
    if len(entries) != 1 or not entries[0].owned or entries[0].directory.parent != root / "bots":
        raise RuntimeError("Deployment expects one Bot owned by this workspace.")
    return entries[0]


def ensure_stopped(root: Path) -> None:
    with ProcessLease(root / "host/run.lock"):
        if Registry(root).exists():
            with ProcessLease(instance_lock_path(records(root).directory)):
                return


def create_once(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_text(content, encoding="utf-8")
            # On Windows rename fails if another writer has created the target.
            temporary.rename(path)
        finally:
            temporary.unlink(missing_ok=True)


def hash_file(path: Path) -> str:
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def fetch_archive(filename: str, url: str, digest: str) -> Path:
    path = RUNTIME / filename
    if path.exists() and hash_file(path) == digest:
        return path
    partial = path.with_suffix(".download")
    try:
        with urlopen(url, timeout=45) as response, partial.open("wb") as output:
            shutil.copyfileobj(response, output)
        if hash_file(partial) != digest:
            raise RuntimeError(f"SHA-256 mismatch for {filename}")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def extract_package(archive: Path, destination: Path, marker: str, digest: str, wrapper: str = "") -> None:
    if destination.exists():
        installed = destination / ".yumemi-package"
        if installed.is_file() and installed.read_text(encoding="ascii") == digest:
            return
        raise RuntimeError(f"Package location is already occupied: {destination}")
    if destination.parent.is_symlink() or destination.parent.is_junction():
        raise RuntimeError("Package destination parent must be a real directory.")
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".unpack-") as staging:
        with ZipFile(archive) as package:
            package.extractall(staging)  # Only called after matching the pinned SHA-256.
        payload = Path(staging) / wrapper
        if not (payload / marker).is_file():
            raise RuntimeError(f"Missing required file in {archive.name}: {marker}")
        (payload / ".yumemi-package").write_text(digest, encoding="ascii")
        payload.rename(destination)


def init_workspace(root: Path, port: int, apply_models: bool) -> None:
    (root / "host").mkdir(parents=True, exist_ok=True)
    ensure_stopped(root)
    if not (root / "host/config.toml").exists() or not Registry(root).exists():
        save_host_config(root, HostConfig(hosts=["127.0.0.1"], port=port))
    source_cli(root, "host", "list", capture=True)
    bot = records(root)
    if bot.name == "MaiBot":
        Registry(root).rename_bot(bot.bot_id, "星野梦美")
    if bot.initialization != "initialized":
        source_cli(bot.directory, "init")
        Registry(root).set_initialization(bot.bot_id, "initialized")

    config = bot.directory / "config"
    create_once(config / "adapter_policy.toml", DEFAULT_BLOCK)
    for adapter in EXTERNAL_ADAPTERS:
        create_once(config / "builtin_plugins" / adapter / "config.toml", "[plugin]\nenabled = false\n")

    plugins = bot.directory / "plugins"
    plugins.mkdir(exist_ok=True)
    onebot = plugins / "MaiBot-SnowLuma-Adapter"
    archive = fetch_archive("onebot-pinned.zip", ONEBOT_URL, ONEBOT_HASH)
    extract_package(archive, onebot, "_manifest.json", ONEBOT_HASH, f"MaiBot-SnowLuma-Adapter-{ONEBOT_REV}")
    create_once(
        onebot / "config.toml",
        '[plugin]\nenabled = true\nconfig_version = "2.8.0"\n\n[client]\n'
        'client_type = "auto"\nserver = "127.0.0.1"\nport = 3001\n',
    )

    subprocess.run(
        [sys.executable, "-B", str(REPO / "yumemi/persona/apply.py"), "--instance-dir", str(bot.directory)],
        cwd=REPO, check=True,
    )
    command = [
        sys.executable, "-B", str(REPO / "yumemi/config/install.py"),
        "--host-dir", str(root / "host"), "--instance-dir", str(bot.directory), "--select",
    ]
    if apply_models:
        subprocess.run([*command, "--apply"], cwd=REPO, check=True)
    else:
        print("Model overlay awaits Init -ApplyModels. Credential presence in this process:")
        for name in ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"):
            print(f"  {name}: {bool(os.getenv(name, '').strip())}")
    print(f"Initialized: {bot.directory}")


def control(root: Path, command: str, bot_id: str | None = None):
    from src.host.control import control_request

    return asyncio.run(control_request(root, command, bot_id))


def status(root: Path) -> list[dict]:
    return control(root, "status")


def host_is_stopped(root: Path) -> bool:
    try:
        ensure_stopped(root)
    except RuntimeError as exc:
        if "无法取得运行租约" not in str(exc):
            raise
        return False
    return True


def start(root: Path) -> None:
    bot = records(root)
    if not host_is_stopped(root):
        if any(row["bot_id"] == bot.bot_id and row["status"] == "running" for row in status(root)):
            print("Host and Bot are already running.")
            return
        raise RuntimeError("Host is already active. Inspect Status or use Restart.")
    config = load_host_config(root)
    if any(host not in {"127.0.0.1", "::1"} for host in config.hosts) or config.public_base_url:
        raise RuntimeError("Deployment host must be bound exclusively to loopback.")
    policy = tomllib.loads((bot.directory / "config/adapter_policy.toml").read_text(encoding="utf-8"))
    defaults = policy.get("defaults", {})
    if any(defaults.get(kind, {}).get("default_action") != "block" for kind in ("group", "private")):
        raise RuntimeError("Set both default adapter policies to block before starting.")
    env = {**os.environ, "HTTP_HOST": "", "WEBUI_HOST": "", "PYTHONIOENCODING": "utf-8"}
    log_path = root / "host/console.log"
    with log_path.open("wb") as log:
        launcher = subprocess.Popen(
            [sys.executable, "-m", "src.cli.tool", "run", "--host-only", "--directory", str(root)],
            cwd=REPO, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    descriptor = root / "host/control.json"
    deadline = time.monotonic() + 75
    while (not descriptor.is_file() or host_is_stopped(root)) and launcher.poll() is None:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Host startup timed out. Inspect {log_path} locally.")
        time.sleep(0.25)
    if launcher.poll() is not None:
        raise RuntimeError(f"Host startup failed. Inspect {log_path} locally.")
    try:
        control(root, "start", bot.bot_id)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            result = next((row for row in status(root) if row["bot_id"] == bot.bot_id), None)
            if result is None:
                raise RuntimeError("Bot disappeared from the host registry during startup.")
            if result["status"] == "running":
                break
            if result["status"] == "failed":
                raise RuntimeError(
                    f"Bot failed to start: {result.get('error') or result.get('detail') or 'unknown startup error'}"
                )
            time.sleep(0.5)
        else:
            raise RuntimeError(f"Bot startup timed out. Inspect {bot.directory / 'temp/worker-console.log'} locally.")
    except Exception:
        stop(root)
        raise
    print(f"Host and Bot running at {config.local_base_url()}")


def stop(root: Path) -> None:
    if host_is_stopped(root):
        print("Host and Bot are stopped.")
        return
    if (root / "host/control.json").exists():
        control(root, "shutdown")
    deadline = time.monotonic() + 120
    while not host_is_stopped(root):
        if time.monotonic() >= deadline:
            raise RuntimeError("Graceful shutdown timed out. No process was force-terminated.")
        time.sleep(0.25)
    print("Host and Bot stopped.")


def validate_tree(root: Path) -> None:
    for directory, names, files in os.walk(root):
        for name in (*names, *files):
            child = Path(directory) / name
            if child.is_symlink() or child.is_junction():
                raise RuntimeError(f"Backup source contains a link: {child}")


def snapshot_ignore(path: str, names: list[str]) -> set[str]:
    dropped = {"__pycache__", "logs", "temp", "console.log", "control.json", "run.lock"}
    return set(names).intersection(dropped)


def backup(root: Path) -> None:
    records(root)
    validate_tree(root)
    parent = RUNTIME / "snapshots"
    parent.mkdir(exist_ok=True)
    label = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = parent / f"{root.name}-{label}-{uuid4().hex[:8]}"
    with ProcessLease(root / "host/run.lock"), ProcessLease(instance_lock_path(records(root).directory)):
        with tempfile.TemporaryDirectory(dir=parent, prefix=".copy-") as staging:
            snapshot = Path(staging) / "snapshot"
            shutil.copytree(root, snapshot, ignore=snapshot_ignore)
            snapshot.rename(destination)
    print(f"Snapshot: {destination.name}")


def restore(root: Path, label: str) -> None:
    snapshot = RUNTIME / "snapshots" / label
    if not snapshot.is_dir() or not Registry(snapshot).exists():
        raise RuntimeError("Snapshot not found.")
    validate_tree(snapshot)
    records(snapshot)
    if root.exists():
        ensure_stopped(root)
    with tempfile.TemporaryDirectory(dir=RUNTIME, prefix=".restore-") as staging:
        copy = Path(staging) / "workspace"
        shutil.copytree(snapshot, copy)
        prior = root.with_name(f"{root.name}-before-{uuid4().hex[:8]}") if root.exists() else None
        if prior:
            root.rename(prior)
        try:
            copy.rename(root)
        except OSError:
            if prior:
                prior.rename(root)
            raise
    print(f"Restored: {root.name}")
    if prior:
        print(f"Previous workspace retained: {prior.name}")


def install_napcat() -> None:
    if shutil.disk_usage(RUNTIME).free < 4 * 1024**3:
        raise RuntimeError("Keep at least 4 GiB free before staging NapCat.")
    archive = fetch_archive("napcat-node-mirror.zip", NAPCAT_URL, NAPCAT_HASH)
    destination = RUNTIME / "napcat-4.18.42"
    extract_package(archive, destination, "node.exe", NAPCAT_HASH)
    if not (destination / "index.js").is_file() or not (destination / "napcat/napcat.mjs").is_file():
        raise RuntimeError("Incomplete portable NapCat package.")
    print("NapCat v4.18.42 Windows Node package installed; launcher has not been executed.")


def smoke(root: Path, port: int) -> None:
    if not 1024 <= port <= 65535:
        raise ValueError("Smoke port must be between 1024 and 65535.")

    RUNTIME.mkdir(parents=True, exist_ok=True)
    version = subprocess.run(
        [sys.executable, "-m", "src.cli.tool", "--version"],
        cwd=REPO, check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout.strip()
    if version != MAIBOT_VERSION:
        raise RuntimeError(f"MaiBot CLI version mismatch: expected {MAIBOT_VERSION}, got {version or '<empty>'}.")

    evidence_dir = RUNTIME / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence = evidence_dir / f"offline-smoke-{uuid4().hex}.jsonl"
    subprocess.run(
        [sys.executable, "-B", "-m", "yumemi.qa.replay", "offline", "--out", str(evidence)],
        cwd=REPO, check=True,
    )
    events = [json.loads(line) for line in evidence.read_text(encoding="utf-8").splitlines() if line.strip()]
    failed = [
        row["id"] for row in events
        if row.get("event") == "result" and row.get("mode") == "offline" and row.get("status") != "pass"
    ]
    if failed:
        raise RuntimeError(f"Offline QA failed: {', '.join(failed)}")

    if Registry(root).exists():
        bot = records(root)
        bot_config = tomllib.loads((bot.directory / "config" / "bot_config.toml").read_text(encoding="utf-8"))
        integration = bot_config.get("a_memorix", {}).get("integration", {})
        if integration.get("strict_session_scope") is not True:
            raise RuntimeError("Yumemi memory must use strict session scope.")
        adapter_config = bot.directory / "plugins" / "MaiBot-SnowLuma-Adapter" / "config.toml"
        if not adapter_config.is_file():
            raise RuntimeError(f"OneBot adapter configuration is missing: {adapter_config}")
        config = tomllib.loads(adapter_config.read_text(encoding="utf-8"))
        plugin = config.get("plugin")
        client = config.get("client")
        if not isinstance(plugin, dict) or type(plugin.get("enabled")) is not bool:
            raise RuntimeError(f"Invalid adapter plugin.enabled: {adapter_config}")
        if plugin.get("config_version", ONEBOT_CONFIG_VERSION) != ONEBOT_CONFIG_VERSION:
            raise RuntimeError(f"Unsupported adapter config_version: {adapter_config}")
        if not isinstance(client, dict):
            raise RuntimeError(f"Missing adapter client section: {adapter_config}")
        if client.get("client_type", "auto") not in {"auto", "onebot_v11", "napcat", "snowluma"}:
            raise RuntimeError(f"Invalid adapter client_type: {adapter_config}")
        server = client.get("server")
        client_port = client.get("port")
        if server not in {"127.0.0.1", "::1"} or type(client_port) is not int or not 1 <= client_port <= 65535:
            raise RuntimeError(f"Adapter client must use a loopback host and valid port: {adapter_config}")
        print(f"Adapter config verified: enabled={plugin['enabled']} endpoint={server}:{client_port}")
    else:
        print("Adapter config check skipped: workspace has not been initialized.")
    print(f"MaiBot CLI {version} verified; offline QA evidence: {evidence}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "start", "stop", "restart", "status", "backup", "restore", "installnapcat", "smoke"])
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--snapshot")
    parser.add_argument("--apply-models", action="store_true")
    args = parser.parse_args()
    for value in (args.workspace, args.snapshot):
        if value is not None and (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value) or is_reserved_name(value)):
            parser.error("Invalid workspace or snapshot name.")
    if args.workspace in {"cache", "python", "python-bin", "uv", "venv", "snapshots", "napcat-4"}:
        parser.error("Workspace name is reserved.")
    root = RUNTIME / args.workspace
    if root.is_symlink() or root.is_junction():
        parser.error("Workspace must be a real directory.")
    if args.action not in {"init", "restore", "installnapcat", "smoke"} and not Registry(root).exists():
        parser.error("Run Init first.")
    try:
        if args.action == "smoke":
            smoke(root, args.port)
            return 0
        with ProcessLease(RUNTIME / "ops.lock"):
            match args.action:
                case "init":
                    init_workspace(root, args.port, args.apply_models)
                case "start":
                    start(root)
                case "stop":
                    stop(root)
                case "restart":
                    stop(root)
                    start(root)
                case "status":
                    if host_is_stopped(root):
                        print("Host and Bot are stopped.")
                    else:
                        print(json.dumps([{k: row[k] for k in ("bot_id", "name", "status")} for row in status(root)], ensure_ascii=False))
                case "backup":
                    backup(root)
                case "restore":
                    if not args.snapshot:
                        parser.error("Restore requires -Snapshot <name>.")
                    restore(root, args.snapshot)
                case "installnapcat":
                    install_napcat()
                case _:
                    raise RuntimeError(f"Unsupported deployment action: {args.action}")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
