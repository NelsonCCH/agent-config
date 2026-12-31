"""Run one of this folder's hooks under Codex: python codex_adapter.py <hook script>

The hooks are written for the JSON Claude Code sends. Codex sends nearly the same, with three differences translated
here, so each rule keeps one implementation:
- a shell command always arrives as tool `Bash`, though on Windows it is usually PowerShell: it is judged as both;
- file edits arrive as one `apply_patch` holding a patch over several files: the hook runs once per file;
- the session log has another format: it is rewritten into the few fields the hooks read.
install_codex.py writes ~/.codex/hooks.json, which calls this file. Tests: tests/test_codex_adapter.py.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

Json = dict[str, Any]
HERE = Path(__file__).resolve().parent
PATCH = re.compile(r"\*\*\* Begin Patch.*?(?:\*\*\* End Patch|\Z)", re.S)
FILE = re.compile(r"\*\*\* (Add|Update|Delete) File: (.+)")
MOVED = re.compile(r"\*\*\* Move to: (.+)")
SKILL = re.compile(r"skills[/\\]+([a-z0-9-]+)[/\\]+SKILL\.md")


def patched_files(text: str, cwd: Path) -> list[tuple[str, str]]:
    """(absolute path, added lines) of every file a patch leaves behind. Deleted files are left out."""
    found: list[tuple[str, str]] = []
    for patch in PATCH.findall(text):
        if "\n" not in patch:  # it stands as a string inside a line of code
            patch = patch.replace("\\r", "").replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
        name, added = "", list[str]()
        for line in [*patch.splitlines(), "*** Delete File: end"]:
            if start := FILE.match(line):
                if name:
                    found.append((str(cwd / name), "\n".join(added)))
                name, added = ("" if start[1] == "Delete" else start[2].strip()), []
            elif moved := MOVED.match(line):
                name = moved[1].strip()
            elif line.startswith("+"):
                added.append(line[1:])
    return found


def words(content: object) -> str:
    if isinstance(content, str):
        return content
    blocks = cast(list[Json], content) if isinstance(content, list) else []
    return "\n".join(str(block["text"]) for block in blocks if block.get("text"))


def tool_uses(text: str, cwd: Path) -> list[Json]:
    """One Codex tool call as Claude tool uses: the edits first, then whatever else the call ran."""
    uses: list[Json] = [
        {"type": "tool_use", "name": "Edit", "input": {"file_path": path}} for path, _ in patched_files(text, cwd)
    ]
    rest = PATCH.sub("", text) if uses else text
    uses += [{"type": "tool_use", "name": "Skill", "input": {"skill": name}} for name in SKILL.findall(rest)]
    if not uses or "exec_command" in rest or "shell" in rest:
        uses.append({"type": "tool_use", "name": "Bash", "input": {"command": rest}})
    return uses


def claude_log(log: Path, cwd: Path) -> tuple[list[Json], bool]:
    """The session log in Claude Code's shape, and whether a script (`codex exec`) started the session."""
    rows: list[Json] = []
    by_script = False
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = cast(Json, json.loads(line))
        except ValueError:
            continue  # the last line may still be being written
        body, stamp = cast(Json, row.get("payload") or {}), row.get("timestamp")
        kind, item = body.get("type"), cast(Json, body.get("item") or {})
        if row.get("type") == "session_meta":
            by_script = body.get("source") == "exec"
        elif kind == "item_completed" and item.get("type") == "UserMessage":
            rows.append({"type": "user", "timestamp": stamp, "message": {"content": words(item.get("content"))}})
        elif row.get("type") != "response_item":
            continue
        elif kind == "message" and body.get("role") == "assistant":
            text = [{"type": "text", "text": words(body.get("content"))}]
            rows.append({"type": "assistant", "timestamp": stamp, "message": {"content": text}})
        elif kind in ("custom_tool_call", "function_call", "local_shell_call"):
            called = str(body.get("input") or body.get("arguments") or json.dumps(body.get("action") or {}))
            rows.append({"type": "assistant", "timestamp": stamp, "message": {"content": tool_uses(called, cwd)}})
    return rows, by_script


def translated(data: Json, cwd: Path) -> list[Json]:
    """What the hook is to be asked, one after another."""
    tool, told = data.get("tool_name"), cast(Json, data.get("tool_input") or {})
    if tool == "apply_patch":
        files = patched_files(str(told.get("command") or told.get("input") or ""), cwd)
        return [
            data | {"tool_name": "Edit", "tool_input": {"file_path": path, "new_string": added}} for path, added in files
        ]
    if tool == "Bash" and data.get("hook_event_name") == "PreToolUse":
        return [data, data | {"tool_name": "PowerShell"}]
    return [data]


def main() -> None:
    hook = HERE / Path(sys.argv[1]).name
    data = cast(Json, json.loads(sys.stdin.buffer.read().decode("utf-8")))
    cwd = Path(str(data.get("cwd") or os.getcwd()))
    env = dict(os.environ)
    log = Path(str(data.get("transcript_path") or ""))
    copy: Path | None = None
    try:
        if log.is_file():
            rows, by_script = claude_log(log, cwd)
            if by_script:
                env["CLAUDE_CODE_ENTRYPOINT"] = "sdk"  # the hooks leave the language of scripts alone
            handle, name = tempfile.mkstemp(suffix=".jsonl", prefix="codex-log-")
            copy = Path(name)
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
            data["transcript_path"] = str(copy)
        notes: list[str] = []
        for asked in translated(data, cwd):
            ran = subprocess.run(
                [sys.executable, str(hook)], input=json.dumps(asked).encode("utf-8"), capture_output=True, env=env
            )
            if not (said := ran.stdout.decode("utf-8", errors="replace").strip()):
                continue
            answer = cast(Json, json.loads(said))
            special = cast(Json, answer.get("hookSpecificOutput") or {})
            if answer.get("decision") == "block" or special.get("permissionDecision") == "deny":
                print(said)
                return
            if special.get("additionalContext"):
                notes.append(str(special["additionalContext"]))
        if notes:
            context = {"hookEventName": data.get("hook_event_name"), "additionalContext": "\n\n".join(notes)}
            print(json.dumps({"hookSpecificOutput": context}))
    finally:
        if copy:
            copy.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as wrong:  # a broken hook must never stop the work, but it must be seen
        print(f"codex_adapter: {type(wrong).__name__}: {wrong}", file=sys.stderr)
    sys.exit(0)
