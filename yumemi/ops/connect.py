"""Start or verify an isolated Windows NapCat and MaiBot connection."""

from argparse import ArgumentParser
from ipaddress import ip_address
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

import ctypes
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time

from websockets.sync.client import connect as websocket_connect

from .deploy import RUNTIME, REPO, Registry, load_host_config, records

NO_WINDOW = subprocess.CREATE_NO_WINDOW
WINDOWS_ENV = (
    "SystemRoot", "WINDIR", "SystemDrive", "ComSpec", "PATHEXT",
    "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData",
)


class RejectRedirects(HTTPRedirectHandler):
    def http_error_302(self, req, fp, code, msg, headers):
        fp.close()
        raise RuntimeError(f"NapCat WebUI 返回 HTTP {code} 重定向，已拒绝。")

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


HTTP = build_opener(ProxyHandler({}), RejectRedirects())


def snapshot():
    command = ("Get-CimInstance Win32_Process -Filter \"Name='node.exe' OR Name='python.exe'\" | "
               "Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress")
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    raw = subprocess.check_output([ps, "-NoProfile", "-Command",
                                   "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command],
                                  creationflags=NO_WINDOW, timeout=15)
    rows = json.loads(raw.decode("utf-8-sig")) if raw.strip() else []
    if isinstance(rows, dict):
        rows = [rows]
    processes = {row["ProcessId"]: row for row in rows}
    netstat = Path(os.environ["SystemRoot"]) / "System32/netstat.exe"
    raw = subprocess.check_output([netstat, "-ano"],
                                  creationflags=NO_WINDOW, timeout=15)
    sockets = [parts[1:] for line in raw.decode("ascii", errors="ignore").splitlines()
               if len(parts := line.split()) == 5 and parts[0] == "TCP"]
    return processes, sockets


def listener(sockets, port: int, *, loopback_only: bool = False):
    bindings = [(local.rsplit(":", 1)[0].strip("[]"), int(pid))
                for local, _, state, pid in sockets
                if local.endswith(f":{port}") and state == "LISTENING"]
    if loopback_only and any(not ip_address(host).is_loopback for host, _ in bindings):
        raise RuntimeError(f"NapCat 端口 {port} 存在非回环监听，已拒绝连接。")
    owners = {pid for _, pid in bindings}
    if len(owners) > 1:
        raise RuntimeError(f"端口 {port} 有多个监听进程。")
    return next(iter(owners), None)


def require_napcat_listener(port: int, pid: int, directory: Path) -> None:
    processes, sockets = snapshot()
    ipv4_bound = any(
        local == f"127.0.0.1:{port}" and state == "LISTENING" and owner == str(pid)
        for local, _, state, owner in sockets
    )
    if (listener(sockets, port, loopback_only=True) != pid
            or nap_root(processes.get(pid, {}), directory) is None
            or not ipv4_bound):
        raise RuntimeError(f"无法确认端口 {port} 的 IPv4 回环监听属于指定 NapCat。")


def nap_root(process, napcat_dir: Path):
    exe = Path(process.get("ExecutablePath") or "")
    if exe.name.lower() == "node.exe" and exe.parent == napcat_dir:
        return exe.parent
    return None


def bot_process(process, module: str, workspace: Path):
    exe = Path(process.get("ExecutablePath") or "")
    command = process.get("CommandLine") or ""
    return exe.is_relative_to(RUNTIME) and module in command and str(workspace) in command


def api(directory: Path, nap: int, webui_port: int, route: str, body=None, credential=None, pending=False):
    require_napcat_listener(webui_port, nap, directory)
    request = Request(f"http://127.0.0.1:{webui_port}/api/" + route,
                      json.dumps(body or {}).encode(), {"Content-Type": "application/json"})
    if credential:
        request.add_unredirected_header("Authorization", "Bearer " + credential)
    with HTTP.open(request, timeout=15) as response:
        reply = json.load(response)
    if reply.get("code") != 0:
        if pending:
            return {}
        raise RuntimeError(f"NapCat 接口 {route} 返回失败。")
    return reply.get("data") or {}


def napcat_environment(napcat_dir: Path) -> dict:
    profile = napcat_dir / "profile"
    local = napcat_dir / "local"
    temp = local / "Temp"
    temp.mkdir(parents=True, exist_ok=True)
    env = {key: os.environ[key] for key in WINDOWS_ENV if key in os.environ}
    system = Path(os.environ["SystemRoot"])
    env.update(PATH=os.pathsep.join(map(str, (system / "System32", system))),
               USERPROFILE=str(profile), HOMEDRIVE=profile.drive,
               HOMEPATH=str(profile)[len(profile.drive):], APPDATA=str(napcat_dir / "roaming"),
               LOCALAPPDATA=str(local), TEMP=str(temp), TMP=str(temp))
    return env


def start_nap(napcat_dir: Path) -> subprocess.Popen:
    profile = napcat_dir / "profile"
    if not str(napcat_dir).isascii() or not (profile / "Documents").is_dir():
        raise RuntimeError("NapCat 的 ASCII 隔离目录缺失。")
    config = json.loads((napcat_dir / "napcat/config/webui.json").read_text(encoding="utf-8-sig"))
    if not config.get("token") or config["token"] == "napcat":
        raise RuntimeError("持久 NapCat 缺少自定义 WebUI 凭据，已取消启动。")
    process = subprocess.Popen([napcat_dir / "node.exe", "index.js"], cwd=napcat_dir,
                               env=napcat_environment(napcat_dir),
                               creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("已启动持久目录中的隔离 NapCat。", flush=True)
    return process


def onebot_online(directory: Path, nap: int, onebot_port: int) -> bool:
    configs = (directory / "napcat/config").glob("onebot11_*.json")
    servers = [
        server for config in configs
        for server in json.loads(config.read_text(encoding="utf-8-sig"))["network"]["websocketServers"]
        if server.get("enable") and server.get("port") == onebot_port and server.get("host") == "127.0.0.1"
    ]
    if len(servers) != 1:
        raise RuntimeError("无法唯一识别隔离 NapCat 的 OneBot 配置。")
    token = servers[0].get("token")
    headers = {"Authorization": "Bearer " + token} if token else None
    echo = uuid4().hex
    require_napcat_listener(onebot_port, nap, directory)
    # A preconnected socket prevents the WebSocket client from following redirects.
    with (
        socket.create_connection(("127.0.0.1", onebot_port), timeout=5) as sock,
        websocket_connect(f"ws://127.0.0.1:{onebot_port}", sock=sock, additional_headers=headers,
                          proxy=None, open_timeout=5, close_timeout=1) as ws,
    ):
        ws.send(json.dumps({"action": "get_status", "params": {}, "echo": echo}))
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            reply = json.loads(ws.recv(timeout=max(0, deadline - time.monotonic())))
            if reply.get("echo") == echo:
                status = reply.get("data") or {}
                return reply.get("retcode") == 0 and status.get("online") is True and status.get("good") is True
    return False


def confirm_qq(directory: Path, nap: int, webui_port: int) -> None:
    config = json.loads((directory / "napcat/config/webui.json").read_text(encoding="utf-8-sig"))
    secret = hashlib.sha256((config["token"] + ".napcat").encode()).hexdigest()
    credential = api(directory, nap, webui_port, "auth/login", {"hash": secret}).get("Credential")
    if not credential:
        raise RuntimeError("NapCat WebUI 未授予会话凭据。")
    deadline = time.monotonic() + 240
    image = directory / "napcat/cache/qrcode.png"
    shown = None
    shown_time = 0
    while time.monotonic() < deadline:
        status = api(directory, nap, webui_port, "QQLogin/CheckLoginStatus", credential=credential)
        if status.get("isLogin") is True and status.get("coreReady") is True:
            return
        phase = status.get("loginPhase")
        if not shown and not status.get("qrLoginAccepted") and phase in {"waiting_qrcode", "offline"}:
            before = image.stat().st_mtime_ns if image.is_file() else 0
            fresh = api(directory, nap, webui_port, "QQLogin/RefreshQRcode",
                        credential=credential, pending=True).get("qrcodeurl")
            if fresh:
                for _ in range(20):
                    if image.is_file() and image.stat().st_mtime_ns > before and image.stat().st_size:
                        shown_time = image.stat().st_mtime_ns
                        os.startfile(image)
                        shown = fresh
                        print("已打开最新二维码，请用手机 QQ 扫码确认。", flush=True)
                        break
                    time.sleep(0.2)
                if not shown:
                    raise RuntimeError("NapCat 刷新后未写入新的二维码图片。")
        elif shown and phase == "waiting_qrcode" and status.get("qrcodeurl") not in (None, "", shown):
            if image.is_file() and image.stat().st_mtime_ns > shown_time and image.stat().st_size:
                shown_time = image.stat().st_mtime_ns
                shown = status["qrcodeurl"]
                os.startfile(image)
                print("二维码已更新，请扫描新图片。", flush=True)
        time.sleep(2)
    raise RuntimeError("QQ 未在线或 NapCat 核心尚未就绪。")


def wait_native_qr(directory: Path, nap: int, launched_at: int, webui_port: int, onebot_port: int) -> None:
    # NapCat 在启动或登录服务重连时会自行生成二维码。
    image = directory / "napcat/cache/qrcode.png"
    observed = launched_at
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        _, sockets = snapshot()
        if listener(sockets, webui_port, loopback_only=True) != nap:
            raise RuntimeError("等待扫码期间 NapCat 实例发生变化。")
        if listener(sockets, onebot_port, loopback_only=True) == nap and onebot_online(directory, nap, onebot_port):
            return
        if image.is_file():
            info = image.stat()
            if info.st_mtime_ns > observed and info.st_size:
                os.startfile(image)
                observed = info.st_mtime_ns
                print("已打开 NapCat 新写入的二维码，请用手机 QQ 扫码确认。", flush=True)
        time.sleep(2)
    raise RuntimeError("NapCat 未能完成 QQ 登录。")


def adapter_pid(processes, sockets, nap: int, bot: int, onebot_port: int):
    target = f"127.0.0.1:{onebot_port}"
    for local, remote, state, pid in sockets:
        if remote != target or state != "ESTABLISHED" or not local.startswith("127.0.0.1:"):
            continue
        runner = processes.get(int(pid), {})
        if "src.plugin_runtime.runner.runner_main" not in (runner.get("CommandLine") or ""):
            continue
        current = runner
        for _ in range(12):
            if current.get("ProcessId") == bot and [target, local, "ESTABLISHED", str(nap)] in sockets:
                return int(pid)
            current = processes.get(current.get("ParentProcessId"), {})
            if not current:
                break
    return None


def connect(napcat_dir: Path, workspace: Path, webui_port: int, onebot_port: int,
            bot_port: int, verify_only: bool) -> None:
    started_at = time.time_ns()
    processes, sockets = snapshot()
    nap = listener(sockets, webui_port, loopback_only=True)
    bot = listener(sockets, bot_port)
    if bot and not bot_process(processes.get(bot, {}), "src.host.bootstrap", workspace):
        raise RuntimeError(f"MaiBot WebUI 端口 {bot_port} 被其他进程占用。")
    launched = None
    if not verify_only and not nap and not any(nap_root(process, napcat_dir) for process in processes.values()):
        if listener(sockets, onebot_port):
            raise RuntimeError(f"OneBot 端口 {onebot_port} 已占用。")
        launched = start_nap(napcat_dir)
    deadline = time.monotonic() + 45
    while not nap and not verify_only and time.monotonic() < deadline:
        if launched is not None and (code := launched.poll()) is not None:
            raise RuntimeError(f"NapCat 在 WebUI 就绪前退出，退出码 {code}。")
        time.sleep(1)
        processes, sockets = snapshot()
        nap = listener(sockets, webui_port, loopback_only=True)
    if not nap:
        raise RuntimeError("隔离 NapCat WebUI 未就绪。")
    directory = nap_root(processes.get(nap, {}), napcat_dir)
    if not directory:
        raise RuntimeError(f"NapCat WebUI 端口 {webui_port} 被其他进程占用。")
    print(f"隔离 NapCat PID {nap}", flush=True)
    onebot = listener(sockets, onebot_port, loopback_only=True)
    if onebot is not None and onebot != nap:
        raise RuntimeError(f"OneBot 端口 {onebot_port} 已占用。")
    if onebot != nap or not onebot_online(directory, nap, onebot_port):
        if verify_only:
            raise RuntimeError("OneBot 尚未报告 QQ 在线。")
        try:
            confirm_qq(directory, nap, webui_port)
        except RuntimeError as exc:
            if str(exc) != "NapCat 接口 auth/login 返回失败。":
                raise
            print("NapCat WebUI 登录接口出错，等待 NapCat 自行生成新二维码。", flush=True)
            wait_native_qr(directory, nap, started_at, webui_port, onebot_port)
    deadline = time.monotonic() + 120
    requested = False
    while True:
        processes, sockets = snapshot()
        if listener(sockets, webui_port, loopback_only=True) != nap:
            raise RuntimeError("验证期间 NapCat 实例发生变化。")
        bot = listener(sockets, bot_port)
        if bot and not bot_process(processes.get(bot, {}), "src.host.bootstrap", workspace):
            raise RuntimeError(f"MaiBot WebUI 端口 {bot_port} 被其他进程占用。")
        onebot = listener(sockets, onebot_port, loopback_only=True)
        if onebot is not None and onebot != nap:
            raise RuntimeError(f"OneBot 端口 {onebot_port} 被其他进程占用。")
        if bot and onebot == nap:
            runner = adapter_pid(processes, sockets, nap, bot, onebot_port)
            if runner:
                if onebot_online(directory, nap, onebot_port):
                    print(f"连接成功。MaiBot PID {bot}，适配器 PID {runner}，OneBot 127.0.0.1:{onebot_port} 双端已建立连接。")
                    return
                raise RuntimeError("验证期间 QQ 离线。")
        if verify_only or time.monotonic() >= deadline:
            raise RuntimeError("未验证到本机 MaiBot 适配器与该 NapCat 的连接。")
        if not bot and onebot == nap and not requested and not any(
            bot_process(p, "src.host.bootstrap", workspace) or bot_process(p, "src.cli.tool run", workspace)
            for p in processes.values()
        ):
            subprocess.run(
                [sys.executable, "-B", str(Path(__file__).with_name("deploy.py")), "start",
                 "--workspace", workspace.name, "--port", str(bot_port)],
                cwd=REPO, check=True, timeout=190,
            )
            requested = True
            deadline = time.monotonic() + 120
        time.sleep(2)


def main() -> int:
    parser = ArgumentParser(description="启动或验证本机隔离 NapCat 与 MaiBot 的连接。")
    parser.add_argument("--napcat-dir", required=True, type=Path)
    parser.add_argument("--workspace", default="workspace")
    parser.add_argument("--napcat-webui-port", required=True, type=int)
    parser.add_argument("--onebot-port", default=3001, type=int)
    parser.add_argument("--bot-port", default=18001, type=int)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--keep-open", action="store_true")
    args = parser.parse_args()
    ports = (args.napcat_webui_port, args.onebot_port, args.bot_port)
    if len(set(ports)) != 3 or any(not 1024 <= port <= 65535 for port in ports):
        parser.error("三个端口须各不相同，且均在 1024 至 65535 之间。")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.workspace):
        parser.error("无效的工作区名称。")
    workspace = RUNTIME / args.workspace
    if workspace.is_symlink() or workspace.is_junction() or not Registry(workspace).exists():
        parser.error("请先用 deploy.ps1 Init 初始化真实工作区。")
    try:
        records(workspace)
        config = load_host_config(workspace)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    if not config.webui_enabled or config.port != args.bot_port:
        parser.error("--bot-port 须与工作区已启用的 WebUI 监听端口一致。")
    napcat_dir = args.napcat_dir.resolve()
    if not napcat_dir.is_dir():
        parser.error("指定的 NapCat 目录不存在。")
    if sys.platform != "win32":
        parser.error("此脚本需要 Windows。")

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    create.restype = ctypes.c_void_p
    handle = create(None, True, "Local\\YumemiOneClickConnection")
    already_running = ctypes.get_last_error() == 183
    code = 0
    try:
        if not handle or already_running:
            raise RuntimeError("无法取得连接锁，可能已有一键连接任务在运行。")
        connect(napcat_dir, workspace, *ports, args.verify_only)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        code = 1
    except Exception as exc:
        print(f"连接检查失败（{type(exc).__name__}）。", file=sys.stderr)
        code = 1
    finally:
        if handle:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    if args.keep_open:
        input("按 Enter 关闭")
    return code


if __name__ == "__main__":
    sys.exit(main())
