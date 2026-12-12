"""将 Yumemi 模型目录与任务分配合并到 MaiBot v1.4.10 的运行目录。"""

from argparse import ArgumentParser
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Mapping

import json
import os
import subprocess
import sys
import tomllib

import tomlkit

HERE = Path(__file__).resolve().parent
SOURCE_ROOT = HERE.parents[1]
sys.path.insert(0, str(SOURCE_ROOT))
sys.dont_write_bytecode = True

from src.common.atomic_file import write_private  # noqa: E402
from src.common.process_lease import ProcessLease  # noqa: E402
from src.config.shared_models import CATALOG_FILENAME, CATALOG_VERSION  # noqa: E402


class InstallError(Exception):
    """只使用固定文本或本工具预定义的字段名构造错误。"""


def templates() -> tuple[Dict[str, Any], Dict[str, Any]]:
    with (HERE / "model_catalog.overlay.toml").open("rb") as stream:
        catalog = tomllib.load(stream)
    with (HERE / "model_config.overlay.toml").open("rb") as stream:
        instance = tomllib.load(stream)
    if catalog["inner"]["version"] != CATALOG_VERSION:
        raise InstallError("当前源码的宿主模型目录版本与 overlay 不兼容")
    return catalog, instance


def load_document(path: Path, version: str) -> tuple[str | None, tomlkit.TOMLDocument]:
    try:
        original = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None, tomlkit.document()
    except UnicodeError:
        raise InstallError(f"{path.name} 必须使用 UTF-8") from None
    try:
        document = tomlkit.parse(original)
    except (ValueError, tomlkit.exceptions.TOMLKitError):
        raise InstallError(f"{path.name} 无法解析为 TOML") from None
    if document.get("inner", {}).get("version") != version:
        raise InstallError(f"{path.name} 需要先由兼容的 MaiBot 初始化或升级到 {version}")
    return original, document


def credential(value: str) -> bool:
    return bool(value and value.isascii() and all(33 <= ord(char) <= 126 for char in value))


def merge_catalog(document: tomlkit.TOMLDocument, overlay: Dict[str, Any], env: Mapping[str, str]) -> list[str]:
    if "inner" not in document:
        document["inner"] = overlay["inner"]
    previous_keys: Dict[str, str] = {}
    key_fields = []
    for section in ("api_providers", "models"):
        current = document.setdefault(section, tomlkit.aot())
        if not isinstance(current, list):
            raise InstallError(f"宿主 {section} 须为表数组")
        names = [item["name"] for item in current]
        if len(names) != len(set(names)):
            raise InstallError(f"宿主 {section} 存在重名")
        for expected in overlay[section]:
            name = expected["name"]
            if name not in names:
                current.append(tomlkit.item({key: value for key, value in expected.items() if key != "api_key_env"}))
            key_fields.append((expected, next(item for item in current if item["name"] == name), name))

    services = document.setdefault("web", tomlkit.table()).setdefault("services", tomlkit.table())
    for name, expected in overlay["web"]["services"].items():
        item = services.setdefault(name, {key: value for key, value in expected.items() if key != "api_key_env"})
        key_fields.append((expected, item, name))

    for expected, item, name in key_fields:
        for field, value in expected.items():
            if field != "api_key_env" and item.get(field) != value:
                raise InstallError(f"宿主同名条目 {name} 的 {field} 与 overlay 冲突")
        if expected.get("api_key_env") and (item.get("default_headers") or item.get("default_query")):
            raise InstallError(f"宿主同名条目 {name} 设置了自定义请求头或查询参数")
        if "api_key_env" in expected and item.get("api_key", ""):
            variable = expected["api_key_env"]
            key = item["api_key"]
            if not isinstance(key, str) or not credential(key):
                raise InstallError(f"宿主同名条目 {name} 的现有凭据格式无效")
            if previous_keys.setdefault(variable, key) != key:
                raise InstallError(f"{variable} 对应的现有宿主条目使用了不同凭据")

    missing = set()
    for expected, item, _name in key_fields:
        if "api_key_env" not in expected or item.get("api_key", ""):
            continue
        variable = expected["api_key_env"]
        key = env.get(variable, "") or previous_keys.get(variable, "")
        if not key:
            missing.add(variable)
            continue
        if not credential(key):
            raise InstallError(f"{variable} 的环境值格式无效")
        if variable in previous_keys and previous_keys[variable] != key:
            raise InstallError(f"{variable} 与已安装凭据不一致，无法给新增条目复用")
        item["api_key"] = key
    return sorted(missing)


def merge_tasks(document: tomlkit.TOMLDocument, overlay: Dict[str, Any], select: bool) -> list[str]:
    if "inner" not in document:
        document["inner"] = overlay["inner"]
    document.setdefault("web", tomlkit.table()).setdefault("preview_chars", overlay["web"]["preview_chars"])
    tasks = document.setdefault("model_task_config", tomlkit.table())
    retained = []
    for name, expected in overlay["model_task_config"].items():
        task = tasks.setdefault(name, tomlkit.table())
        selected = task.get("model_list", [])
        if not isinstance(selected, list) or not all(isinstance(item, str) for item in selected):
            raise InstallError(f"实例任务 {name} 的 model_list 必须是字符串数组")
        if any(item.strip() for item in selected) and selected != expected["model_list"] and not select:
            retained.append(name)
            continue
        if selected != expected["model_list"]:
            task["model_list"] = expected["model_list"]
        for key, value in expected.items():
            task.setdefault(key, value)
    return retained


def runtime_paths(host_dir: Path, instance_dir: Path) -> tuple[Path, Path]:
    host_dir, instance_dir = host_dir.resolve(), instance_dir.resolve()
    if not host_dir.is_dir() or not instance_dir.is_dir():
        raise InstallError("请指定已有的 MaiBot 宿主目录及实例根目录")
    catalog = host_dir / CATALOG_FILENAME
    instance = instance_dir / "config" / "model_config.toml"
    if any(path.is_symlink() or path.resolve() != path for path in (catalog, instance)):
        raise InstallError("运行时配置路径不能通过符号链接或目录联接指向其他位置")
    return catalog, instance


def verify_private_destination(path: Path) -> None:
    """若在 Git 内，正式文件和同目录原子写入的临时文件都必须被忽略。"""
    anchor = next(parent for parent in path.parents if parent.is_dir())
    # 不让调用方的 GIT_DIR/GIT_WORK_TREE 覆盖实际目标所属的工作树。
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}

    def git(*args: str):
        return subprocess.run(
            ["git", "-C", str(anchor), *args], env=env, capture_output=True, check=False,
            timeout=10,
        )

    repo = git("rev-parse", "--is-inside-work-tree")
    if repo.returncode and b"not a git repository" in repo.stderr:
        return
    if repo.returncode or repo.stdout.strip() != b"true":
        raise InstallError("无法确认目标的 Git 工作树状态")
    if git("ls-files", "-z", "--", str(path)).stdout:
        raise InstallError("运行时配置是 Git 已跟踪文件，请使用私有部署目录")
    temporary = path.with_name(f".{path.name}.yumemi-atomic-write.tmp")
    for candidate in (path, temporary):
        if git("check-ignore", "-q", "--no-index", "--", str(candidate)).returncode:
            raise InstallError("运行时配置及同目录临时文件须被 Git 忽略，请使用私有部署目录")


def install(host_dir: Path, instance_dir: Path, *, env: Mapping[str, str], apply: bool, select: bool) -> Dict[str, Any]:
    catalog_path, instance_path = runtime_paths(host_dir, instance_dir)
    catalog_spec, instance_spec = templates()

    def prepare_and_save() -> Dict[str, Any]:
        original_catalog, catalog = load_document(catalog_path, CATALOG_VERSION)
        original_instance, instance = load_document(instance_path, instance_spec["inner"]["version"])
        missing = merge_catalog(catalog, deepcopy(catalog_spec), env)
        retained = merge_tasks(instance, instance_spec, select)
        if apply and missing:
            raise InstallError(f"缺少创建凭据所需的环境变量：{', '.join(missing)}")
        outputs = ((catalog_path, original_catalog, catalog), (instance_path, original_instance, instance))
        changed = []
        for path, original, document in outputs:
            rendered = document.as_string()
            if rendered == original:
                continue
            changed.append(path.name)
            if apply:
                # 先追加宿主条目，再发布对它们的实例引用。中断后可幂等重跑。
                write_private(path, rendered)
        return {"mode": "apply" if apply else "plan", "changed": changed,
                "retained_tasks": retained, "missing_env": missing}

    if not apply:
        return prepare_and_save()
    for path in (catalog_path, instance_path):
        verify_private_destination(path)
    with ProcessLease(catalog_path.parent / "model-config.lock"):
        if (catalog_path.parent / "model-config-transaction.json").exists():
            raise InstallError("宿主有未完成的模型配置事务，请先用 MaiBot 恢复")
        return prepare_and_save()


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--host-dir", type=Path, required=True)
    parser.add_argument("--instance-dir", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="写入运行目录，省略时只规划")
    parser.add_argument("--select", action="store_true", help="切换已有非空任务列表，保留该任务的其他设置")
    args = parser.parse_args()
    try:
        result = install(args.host_dir, args.instance_dir, env=os.environ, apply=args.apply, select=args.select)
    except InstallError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, RuntimeError, ValueError, KeyError, AttributeError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": "无法安全应用配置", "error_type": type(exc).__name__}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
