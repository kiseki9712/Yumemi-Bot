"""Render Sol through MaiBot's normal config loader and chat prompt builders."""

import argparse
import os
import tomllib
from pathlib import Path

if __package__:
    from .apply import CARD
else:
    from apply import CARD


def verify() -> None:
    """Read the configured instance and render prompts without calling a model."""
    from src.chat.message_receive.chat_manager import BotChatSession
    from src.chat.replyer.maisaka_generator import MaisakaReplyGenerator
    from src.common.i18n import use_locale
    from src.config.config import BOT_CONFIG_PATH, global_config
    from src.llm_models.payload_content.context_item import get_item_text
    from src.maisaka.chat_loop_service import MaisakaChatLoopService
    from src.maisaka.scenes.factory import get_scene

    card = tomllib.loads(CARD.read_text(encoding="utf-8"))
    personality = card["personality"]
    assert BOT_CONFIG_PATH == (Path(os.environ["MAIBOT_INSTANCE_DIR"]) / "config" / "bot_config.toml").resolve()
    assert global_config.bot.nickname == card["bot"]["nickname"]
    assert global_config.personality.selected_profile == card["name"]
    assert global_config.personality.multiple_probability == 0
    assert not global_config.personality.multiple_reply_style
    assert global_config.a_memorix.integration.strict_session_scope
    for settings in (global_config.expression, global_config.jargon):
        assert all(not rule.use and not rule.learn for rule in settings.learning_list)
    print(f"配置加载通过 {BOT_CONFIG_PATH}")

    with use_locale("zh-CN"):
        for scope in ("group", "private"):
            is_group = scope == "group"
            prompt_key = "group_chat_prompt" if is_group else "private_chat_prompts"
            expected_scope = card["chat"]["reply_style"][prompt_key].strip()
            session = BotChatSession(
                session_id=f"sol-smoke-{scope}",
                platform="test",
                group_id="sol-smoke" if is_group else None,
                user_id="visitor" if not is_group else None,
                user_nickname="来访者",
            )
            assert get_scene(is_group).quote_frequency == "never"
            planner = MaisakaChatLoopService(session_id=session.session_id, is_group_chat=is_group)
            for passive in (False, True):
                planner.passive_replyer_override = passive
                rendered = planner._build_chat_system_prompt()
                assert personality["personality"].strip() in rendered
                assert personality["behavior_style"].strip() in rendered
                assert expected_scope in rendered
                assert "{behavior_style}" not in rendered
                assert "是女大学生" not in rendered
                print(f"Planner {scope} {planner._get_chat_prompt_name()} 通过")

            replyer = MaisakaReplyGenerator(chat_stream=session, llm_client_cls=lambda **_: None)
            for specialized in (False, True):
                system, user = replyer._build_reply_request_messages(
                    chat_history=[],
                    reply_message=None,
                    reply_reason="",
                    expression_habits="",
                    mai_replier=specialized,
                )
                system_text = get_item_text(system)
                user_text = get_item_text(user)
                assert personality["personality"].strip() in system_text
                assert personality["reply_style"].strip() in user_text
                assert (expected_scope in system_text) is not specialized
                assert "{reply_style}" not in user_text
                assert "参考贴吧" not in user_text
                print(f"Replyer {scope} {'mai_replier' if specialized else 'standard'} 通过")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-dir", type=Path, required=True)
    parser.add_argument("--host-dir", type=Path, help="宿主的 host/ 目录，内含 model_catalog.toml")
    args = parser.parse_args()
    instance_dir = args.instance_dir.expanduser().resolve()
    if not (instance_dir / "config" / "bot_config.toml").is_file():
        parser.error("目标实例没有 config/bot_config.toml，请先用上游初始化并应用 Sol")
    os.environ["MAIBOT_INSTANCE_DIR"] = str(instance_dir)
    os.environ.pop("MAIBOT_INITIALIZE_ONLY", None)
    os.environ.pop("MAIBOT_SHARED_MODEL_CATALOG", None)
    if args.host_dir:
        catalog = (args.host_dir.expanduser() / "model_catalog.toml").resolve()
        if not catalog.is_file():
            parser.error("--host-dir 下缺少 model_catalog.toml")
        os.environ["MAIBOT_SHARED_MODEL_CATALOG"] = str(catalog)
    verify()


if __name__ == "__main__":
    main()
