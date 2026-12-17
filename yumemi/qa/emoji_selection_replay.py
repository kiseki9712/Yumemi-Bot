"""Replay recorded-in-code synthetic selection responses without a model.

Run from the repository root with python -B -m yumemi.qa.emoji_selection_replay.
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple


CARDS = {
    "wave": {"description": "A paper robot waves.", "emotion_tags": ["friendly"],
             "content_tags": ["waving"], "image_text": None},
    "clap": {"description": "A paper robot claps.", "emotion_tags": ["excited"],
             "content_tags": ["clapping"], "image_text": "Well done!"},
}


@dataclass(frozen=True)
class Case:
    label: str
    reply: str
    emotion: str
    action: str
    candidates: Tuple[str, ...]
    answer: str
    expected: Optional[str]
    invalid: bool = False
    tool_call: bool = False

    def payload(self) -> Dict[str, Any]:
        return {
            "reply": self.reply,
            "target": "",
            "intent": {"emotion": self.emotion, "content": self.action},
            "candidates": [
                {"number": number, **CARDS[label]}
                for number, label in enumerate(self.candidates, 1)
            ],
        }


CASES = (
    Case("select_second", "Hello, paper robot!", "friendly", "waving", ("clap", "wave"), " 2\n", "wave"),
    Case("abstain", "The exhibit is closed.", "neutral", "", ("wave", "clap"), "0", None),
    Case("out_of_range", "Hello!", "friendly", "waving", ("wave",), "2", None, invalid=True),
    Case("extra_text", "Hello!", "friendly", "waving", ("wave",), "1 please", None, invalid=True),
    Case("tool_call", "Hello!", "friendly", "waving", ("wave",), "1", None, invalid=True, tool_call=True),
)


def decode_selection(answer: str, candidates: Tuple[str, ...], *, tool_call: bool) -> Optional[str]:
    answer = answer.strip()
    if tool_call or answer not in {str(number) for number in range(len(candidates) + 1)}:
        raise ValueError("Expected a single candidate number or zero")
    return None if answer == "0" else candidates[int(answer) - 1]


def check_outcome(case: Case, actual: Optional[str], *, invalid: bool) -> None:
    if invalid != case.invalid or actual != case.expected:
        raise AssertionError(f"{case.label}: unexpected selection outcome")
    print(f"{case.label}: passed")


def main() -> None:
    for case in CASES:
        try:
            actual = decode_selection(case.answer, case.candidates, tool_call=case.tool_call)
        except ValueError:
            check_outcome(case, None, invalid=True)
        else:
            check_outcome(case, actual, invalid=False)


if __name__ == "__main__":
    main()
