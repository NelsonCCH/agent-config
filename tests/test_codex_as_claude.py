"""His programs must get the same shape of answer from either AI. Run: python -m pytest -q tests"""

import base64
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills/claude-cli-automation"))
import codex_as_claude as bridge  # noqa: E402  (the folder has to be on the path first)

SAID = {"type": "item.completed", "item": {"type": "agent_message", "text": "四"}}
SEARCHED = {"type": "item.completed", "item": {"type": "web_search", "query": "price of tea"}}
DONE = {"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 60, "output_tokens": 7}}
LIMIT = {"type": "turn.failed", "error": {"message": "You've hit your usage limit"}}


def lines(*told: object) -> str:
    return "\n".join(json.dumps(one) for one in told)


def test_an_answer_has_the_fields_his_programs_read() -> None:
    """Stops a program from reading an empty answer or wrong token counts after the move to Codex."""
    *calls, last = [json.loads(s) for s in bridge.written(bridge.read(lines(SEARCHED, SAID, DONE)), "stream-json", "m")]
    assert (last["result"], last["is_error"], last["subtype"]) == ("四", False, "success")
    assert last["usage"]["input_tokens"] + last["usage"]["cache_read_input_tokens"] == 100
    assert calls[0]["message"]["content"][0]["input"] == {"query": "price of tea"}


def test_a_broken_off_turn_is_an_error_with_its_reason() -> None:
    """Stops half an answer, or a used-up plan, from being taken for a result."""
    (last,) = [json.loads(s) for s in bridge.written(bridge.read(lines(SAID, LIMIT)), "json", "m")]
    assert last["is_error"] and "usage limit" in last["result"]


def test_tools_open_only_what_was_asked_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stops a plain question from getting a shell on his PC."""
    monkeypatch.setattr(bridge.shutil, "which", lambda name: name)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]

    def line(*told: str) -> str:
        return " ".join(bridge.command(bridge.arguments([*told]), tmp_path / "role", tmp_path, []))

    plain, web, shell = line("--tools", ""), line("--allowedTools", "WebSearch"), line("--allowedTools", "Bash(psql *)")
    assert "--disable shell_tool" in plain and 'web_search="disabled"' in plain
    assert "--disable shell_tool" in web and 'web_search="live"' in web
    assert "--disable shell_tool" not in shell
    assert "-s workspace-write" in line("--allowedTools", "Read", "--allowedTools", "Write")
    assert all("-s read-only" in one for one in (plain, web, shell))
    with pytest.raises(SystemExit):
        bridge.arguments(["--a-flag-nobody-knows"])


def test_pictures_become_files_and_keep_their_place(tmp_path: Path) -> None:
    """Stops a judge from being told of a picture it never saw, or of the wrong one."""
    source = {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b"png").decode()}
    content = [{"type": "text", "text": "A:"}, {"type": "image", "source": source}, {"type": "text", "text": "Which?"}]
    words, pictures = bridge.asked(lines({"type": "user", "message": {"content": content}}), "stream-json", tmp_path)
    assert words.splitlines() == ["A:", "[attached picture 1]", "Which?"]
    assert [p.read_bytes() for p in pictures] == [b"png"]
