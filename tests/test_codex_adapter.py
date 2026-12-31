"""Nelson's guard rails must also hold when Codex does the work. Run: python -m pytest -q tests"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

HOOKS = Path(__file__).resolve().parent.parent / "hooks"
sys.path.insert(0, str(HOOKS))
from codex_adapter import claude_log, patched_files  # noqa: E402  (the folder has to be on the path first)

PATCH = "*** Begin Patch\n*** Update File: src/a.py\n@@\n-x\n+y = 1\n*** Add File: b.ts\n+let z\n*** Delete File: c.py\n*** End Patch"


def ask(hook: str, **told: Any) -> dict[str, Any]:
    ran = subprocess.run(
        [sys.executable, str(HOOKS / "codex_adapter.py"), hook],
        input=json.dumps(told).encode("utf-8"),
        capture_output=True,
        timeout=60,
    )
    assert not ran.stderr, ran.stderr.decode("utf-8", errors="replace")
    return json.loads(ran.stdout) if ran.stdout.strip() else {}


def shell(command: str, cwd: Path) -> dict[str, Any]:
    told = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}
    return ask("no_heredoc_scripts.py", **told)


def write_log(path: Path, *bodies: dict[str, Any]) -> Path:
    rows = [{"type": "session_meta", "payload": {"source": "cli"}, "timestamp": "2027-01-05T10:00:00Z"}, *bodies]
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    return path


def prompt(text: str) -> dict[str, Any]:
    item = {"type": "UserMessage", "content": [{"type": "text", "text": text}]}
    return {"type": "event_msg", "timestamp": "2027-01-05T10:00:01Z", "payload": {"type": "item_completed", "item": item}}


def call(code: str) -> dict[str, Any]:
    return {
        "type": "response_item",
        "timestamp": "2027-01-05T10:00:02Z",
        "payload": {"type": "custom_tool_call", "name": "exec", "input": code},
    }


def test_every_file_of_a_patch_is_seen(tmp_path: Path) -> None:
    """Stops an edit from slipping past the type check because the patch held several files."""
    wanted = [(str(tmp_path / "src/a.py"), "y = 1"), (str(tmp_path / "b.ts"), "let z")]
    assert patched_files(PATCH, tmp_path) == wanted
    in_code = "await tools.apply_patch(" + json.dumps(PATCH) + ")"
    assert patched_files(in_code, tmp_path) == wanted


def test_mangled_scripts_are_refused_in_both_shells(tmp_path: Path) -> None:
    """Stops broken code from shipping through a here-document, whichever shell Codex uses."""
    for bad in ("python - <<'PY'\nprint(1)\nPY", "@'\nprint(1)\n'@ | python -"):
        assert shell(bad, tmp_path)["hookSpecificOutput"]["permissionDecision"] == "deny", bad
    assert shell("git status", tmp_path) == {}


def test_a_browser_that_locks_his_account_is_sent_back(tmp_path: Path) -> None:
    """Stops the fresh Chrome profiles that lock Nelson out of Windows."""
    patch = '*** Begin Patch\n*** Add File: shot.ts\n+chromium.launch({ channel: "chr' + 'ome" })\n*** End Patch'
    told = {"hook_event_name": "PostToolUse", "tool_name": "apply_patch", "tool_input": {"command": patch}}
    answer = ask("browser_guard.py", cwd=str(tmp_path), **told)
    assert sys.platform != "win32" or answer["decision"] == "block"


def test_untested_edits_are_reported_and_tested_ones_are_not(tmp_path: Path) -> None:
    """Stops 'done' being said about code nobody ran; a patch that mentions tests is not a test run."""
    edit = "await tools.apply_patch(" + json.dumps(PATCH.replace("y = 1", "test = 1")) + ")"
    run = 'await tools.exec_command({cmd:"python -m pytest -q"})'
    log = tmp_path / "log.jsonl"
    told = {"hook_event_name": "Stop", "cwd": str(tmp_path), "last_assistant_message": "完成", "transcript_path": str(log)}
    write_log(log, prompt("改一改"), call(edit))
    assert "no test, lint or type-check run" in ask("stop_check.py", **told)["reason"]
    write_log(log, prompt("改一改"), call(edit), call(run))
    assert ask("stop_check.py", **told) == {}


def test_english_replies_are_sent_back_but_scripts_are_left_alone(tmp_path: Path) -> None:
    """Stops reports Nelson reads slowly; a program that calls `codex exec` may answer in any language."""
    english = "Everything has been finished and all of the checks have passed, so there is nothing left for you to do now."
    log = write_log(tmp_path / "log.jsonl", prompt("做好它"))
    told = {"hook_event_name": "Stop", "cwd": str(tmp_path), "last_assistant_message": english, "transcript_path": str(log)}
    assert "Traditional Chinese" in ask("stop_check.py", **told)["reason"]
    log.write_text(log.read_text(encoding="utf-8").replace('"cli"', '"exec"'), encoding="utf-8")
    assert ask("stop_check.py", **told) == {}


def test_a_loaded_skill_is_recognised(tmp_path: Path) -> None:
    """Stops the screen-design reminder from nagging a session that has read the skill."""
    read = call('await tools.exec_command({cmd:"Get-Content C:\\\\Users\\\\N\\\\.agents\\\\skills\\\\app-ux\\\\SKILL.md"})')
    rows, by_script = claude_log(write_log(tmp_path / "log.jsonl", read), tmp_path)
    assert not by_script
    assert '"skill": "app-ux"' in json.dumps(rows)
