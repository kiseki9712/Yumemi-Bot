"""Apply Sol's persona to an initialized MaiBot 1.4.10 instance."""

from pathlib import Path
from typing import Any, List, Tuple, Union
import argparse
import os
import sys
import tempfile
import tomllib

from tomlkit.exceptions import TOMLKitError
from tomlkit.items import InlineTable, Table
import tomlkit


CARD = Path(__file__).with_name("persona.toml")
SCOPE_FIELDS = ("group_chat_prompt", "private_chat_prompts")


def prepare(original: bytes) -> Tuple[bytes, List[str]]:
    """Merge only persona settings and return the candidate and changed paths."""
    document = tomlkit.parse(original.decode("utf-8"))
    card = tomllib.loads(CARD.read_text(encoding="utf-8"))
    changes = []

    def set_value(
        table: Union[Table, InlineTable], key: str, value: Any, path: str, *, allow_missing: bool = False
    ) -> None:
        if allow_missing and key not in table:
            table[key] = value
            changes.append(f"{path}.{key}")
            return
        current = table[key]  # Require the existing upstream schema.
        if current != value:
            replacement = tomlkit.item(value)
            trivia = table.item(key).trivia
            replacement.trivia.comment_ws = trivia.comment_ws
            replacement.trivia.comment = trivia.comment
            replacement.trivia.indent = trivia.indent
            replacement.trivia.trail = trivia.trail
            table[key] = replacement
            changes.append(f"{path}.{key}")

    bot, personality = document["bot"], document["personality"]
    reply = document["chat"]["reply_style"]
    set_value(bot, "nickname", card["bot"]["nickname"], "bot")
    aliases = bot["alias_names"]
    added_aliases = [alias for alias in card["bot"]["alias_names"] if alias not in aliases]
    if added_aliases:
        aliases.extend(added_aliases)
        changes.append("bot.alias_names")

    profile_name = card["name"]
    profile = {
        "name": profile_name,
        **card["personality"],
        **{key: card["chat"]["reply_style"][key] for key in SCOPE_FIELDS},
    }
    profiles = personality["profiles"]
    prior_name = personality["selected_profile"]
    if prior_name != profile_name:
        config_personality = personality.unwrap()
        config_reply = reply.unwrap()
        active_values = {key: config_personality[key] for key in card["personality"]}
        active_values.update({key: config_reply[key] for key in SCOPE_FIELDS})
        prior = next((item for item in profiles if item["name"] == prior_name), None)
        if prior is None:
            names = {item["name"] for item in profiles}
            prior_name = prior_name or "切换到 Sol 前的人设"
            base = prior_name
            suffix = 2
            while prior_name in names or prior_name == profile_name:
                prior_name = f"{base} {suffix}"
                suffix += 1
            profiles.append({"name": prior_name, **active_values})
            changes.append("personality.profiles（保存原人设）")
        else:
            for key, value in active_values.items():
                set_value(prior, key, value, f"personality.profiles.{prior_name}", allow_missing=True)

    saved = next((item for item in profiles if item["name"] == profile_name), None)
    if saved is None:
        profiles.append(profile)
        changes.append("personality.profiles（登记 Sol）")
    else:
        for key, value in profile.items():
            set_value(saved, key, value, f"personality.profiles.{profile_name}", allow_missing=True)
    set_value(personality, "selected_profile", profile_name, "personality")
    for key, value in card["personality"].items():
        set_value(personality, key, value, "personality")
    for key, value in card["chat"]["reply_style"].items():
        set_value(reply, key, value, "chat.reply_style")

    integration = document["a_memorix"]["integration"]
    set_value(integration, "strict_session_scope", True, "a_memorix.integration")

    for section in ("expression", "jargon"):
        # Keep exact/group/platform selectors and their order, but suppress
        # both new learning and injection of already learned style material.
        for index, rule in enumerate(document[section]["learning_list"]):
            for key in ("use", "learn"):
                set_value(rule, key, False, f"{section}.learning_list[{index}]")

    rendered = tomlkit.dumps(document).encode("utf-8") if changes else original
    tomllib.loads(rendered.decode("utf-8"))
    return rendered, changes


def apply(instance_dir: Path, *, check: bool = False, dry_run: bool = False) -> Tuple[List[str], Path | None]:
    """Return changed paths and, after a write, the exact pre-write backup."""
    path = (instance_dir.expanduser() / "config" / "bot_config.toml").resolve(strict=True)
    original = path.read_bytes()
    rendered, changes = prepare(original)
    if check or dry_run or not changes:
        return changes, None

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="wb", delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(rendered)
            temporary.flush()
            os.fsync(temporary.fileno())
        if path.read_bytes() != original:
            raise OSError("准备写入时检测到 bot_config.toml 已更新，请在实例停止时重新执行")
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix="bot_config.before-sol-", suffix=".bak", mode="wb", delete=False
        ) as backup:
            backup_path = Path(backup.name)
            backup.write(original)
            backup.flush()
            os.fsync(backup.fileno())
        if path.read_bytes() != original:
            raise OSError(f"应用前检测到 bot_config.toml 已更新，原始快照保存在 {backup_path}")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return changes, backup_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-dir", type=Path, required=True, help="包含 config/bot_config.toml 的实例目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只比对，已匹配返回 0，待应用返回 1")
    mode.add_argument("--dry-run", action="store_true", help="只列出会修改的字段")
    args = parser.parse_args()
    try:
        changes, backup_path = apply(args.instance_dir, check=args.check, dry_run=args.dry_run)
    except (OSError, ValueError, KeyError, TypeError, TOMLKitError) as error:
        print(f"Sol 人格未应用，请确认目标为已初始化的 MaiBot 实例。{error}", file=sys.stderr)
        return 2
    if changes:
        print("待应用字段" if args.check or args.dry_run else "已应用字段")
        print("\n".join(changes))
    else:
        print("Sol 人格已匹配")
    if backup_path is not None:
        print(f"变更前备份 {backup_path}")
    return 1 if args.check and changes else 0


if __name__ == "__main__":
    sys.exit(main())
