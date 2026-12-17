"""Exercise the production selector with synthetic cards and a stub model.

Run from the repository root with python -B -m yumemi.qa.emoji_selection_e2e.
"""

from contextlib import nullcontext
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Optional
from unittest.mock import AsyncMock, Mock, patch

import asyncio
import json
import sys

from .emoji_selection_replay import CARDS, CASES, Case, check_outcome


class ContextBuilder:
    def set_role(self, role: str) -> "ContextBuilder":
        self.role = role
        return self

    def add_text_content(self, content: str) -> "ContextBuilder":
        self.content = content
        return self

    def build(self) -> SimpleNamespace:
        return SimpleNamespace(role=self.role, content=self.content)


def load_selector() -> ModuleType:
    """Load only the selector source so bot imports cannot initialize services."""
    root = Path(__file__).resolve().parents[2]
    source = root / "src" / "maisaka" / "emoji_selection.py"
    spec = spec_from_file_location("src.maisaka.emoji_selection", source)
    if spec is None or spec.loader is None:
        raise ImportError("Cannot load the production emoji selector")

    prompt_file = root / "prompts" / "zh-CN" / "main" / "reply" / "common" / "emoji_selection.prompt"
    imports = {
        "src.chat.message_receive.message": SimpleNamespace(SessionMessage=SimpleNamespace),
        "src.common.data_models.llm_service_data_models": SimpleNamespace(LLMGenerationOptions=SimpleNamespace),
        "src.common.data_models.message_component_data_model": SimpleNamespace(TextComponent=str),
        "src.common.logger": SimpleNamespace(get_logger=Mock(return_value=Mock())),
        "src.common.prompt_i18n": SimpleNamespace(
            load_prompt=Mock(side_effect=lambda _: prompt_file.read_text(encoding="utf-8-sig")),
        ),
        "src.emoji_system.semantic_match": SimpleNamespace(match_emoji_candidates=AsyncMock()),
        "src.llm_models.payload_content.context_item": SimpleNamespace(
            ContextItemBuilder=ContextBuilder, RoleType=SimpleNamespace(System="system", User="user"),
        ),
        "src.llm_models.request_privacy": SimpleNamespace(suppress_request_snapshots=nullcontext),
        "src.services.llm_service": SimpleNamespace(LLMServiceClient=Mock()),
        "src.maisaka.auto_emoji_cooldown": SimpleNamespace(is_auto_emoji_cooling_down=Mock(return_value=False)),
    }
    selector = module_from_spec(spec)
    with patch.dict(sys.modules, imports):
        spec.loader.exec_module(selector)
    return selector


async def run_case(selector: ModuleType, case: Case) -> None:
    candidates = [SimpleNamespace(emoji_hash=label, **CARDS[label]) for label in case.candidates]
    retrieve = AsyncMock(return_value=candidates)
    generate = AsyncMock(return_value=SimpleNamespace(response=case.answer, tool_calls=case.tool_call))
    client = Mock(return_value=SimpleNamespace(generate_response_with_context=generate))
    selector.load_prompt.reset_mock()

    actual: Optional[str] = None
    invalid = False
    with patch.object(selector, "match_emoji_candidates", retrieve), patch.object(selector, "LLMServiceClient", client):
        try:
            actual = await selector.select_emoji_hash(
                case.emotion, "synthetic-session", content=case.action, reply_text=case.reply,
            )
        except ValueError:
            invalid = True

    retrieve.assert_awaited_once_with(case.emotion, "synthetic-session", content=case.action)
    client.assert_called_once_with(
        "fast_model", request_type="maisaka.emoji_selection", session_id="synthetic-session",
    )
    selector.load_prompt.assert_called_once_with("emoji_selection")
    generate.assert_awaited_once()
    request = generate.await_args.kwargs
    system, user = request["context_factory"](None)
    if system.role != "system" or not system.content.strip() or user.role != "user":
        raise AssertionError(f"{case.label}: unexpected prompt or message roles")
    if json.loads(user.content) != case.payload() or request["options"].max_tokens != 8:
        raise AssertionError(f"{case.label}: unexpected model request")
    check_outcome(case, actual, invalid=invalid)


async def main() -> None:
    selector = load_selector()
    for case in CASES:
        await run_case(selector, case)


if __name__ == "__main__":
    asyncio.run(main())
