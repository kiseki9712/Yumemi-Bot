"""以固定测试载荷验证 MaiBot 模型及独立联网工具，无需启动聊天进程。"""

from argparse import ArgumentParser
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import asyncio
import json
import logging
import os
import sys


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true", help="以固定响应和故障注入离线验证")
    mode.add_argument("--live", action="store_true", help="使用可用的进程凭据发出小额真实请求")
    parser.add_argument("--host-dir", type=Path, help="可选，读取实际安装的宿主目录")
    parser.add_argument("--instance-dir", type=Path, help="可选，同时指定实际安装的实例根目录")
    args = parser.parse_args()
    if bool(args.host_dir) != bool(args.instance_dir):
        parser.error("--host-dir 和 --instance-dir 必须同时指定")
    paths = (args.host_dir.resolve(), args.instance_dir.resolve()) if args.host_dir else None
    cwd = Path.cwd()
    sys.dont_write_bytecode = True
    try:
        with TemporaryDirectory(prefix="yumemi-model-probe-", ignore_cleanup_errors=True) as temporary:
            # MaiBot 导入日志模块时会创建本地日志目录，隔离其文件和启动配置。
            sandbox = Path(temporary)
            os.chdir(sandbox)
            os.environ.pop("MAIBOT_INITIALIZE_ONLY", None)
            os.environ["MAIBOT_INSTANCE_DIR"] = temporary
            os.environ.pop("MAIBOT_SHARED_MODEL_CATALOG", None)
            logging.disable(logging.CRITICAL)
            try:
                # 第三方错误消息可能包含上游响应体。stdout 只发布自己的受限 JSON。
                with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink), redirect_stderr(sink):
                    from probe_runtime import run

                    report = asyncio.run(run(sandbox, paths, live=args.live))
            finally:
                os.chdir(cwd)
    except Exception as exc:
        from install import InstallError

        report = {"mode": "live" if args.live else "smoke", "status": "failed",
                  "error_type": type(exc).__name__}
        if isinstance(exc, InstallError):
            report["error"] = str(exc)
        if isinstance(exc, ModuleNotFoundError):
            report["missing_module"] = exc.name
    print(json.dumps(report, ensure_ascii=True))
    return {"ok": 0, "partial": 1, "failed": 2, "skipped": 3}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
