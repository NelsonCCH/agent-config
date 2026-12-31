"""Answers a program's `claude --print` call through the CLI `codex`, on Nelson's ChatGPT subscription.

A program that calls `claude` moves to Codex by naming this file instead, and changes nothing else:

    claude --print --output-format json --model opus --effort high --tools "" --system-prompt "..."   < prompt
    python codex_as_claude.py --print --output-format json --model opus ...                           < prompt

His programs do so by themselves when the environment variable AI_CLI is `codex`.

Understood: the flags his programs use, text or stream-json on stdin (with pictures), json or stream-json on stdout,
with the field names of `claude`. Models are mapped in MODELS; a name that is not there goes to Codex as it stands.

Not the same as `claude`:
- `--max-turns` has no counterpart and is ignored; the caller's own time limit holds.
- Tools are kinds here, not single names: any `Web...` tool switches web search on, any other tool a shell that may
  read the disk and change nothing; with `Write` or `Edit` it may change files in the folder it was called in. Which commands it runs (`Bash(psql *)`) cannot be narrowed.
- What a web search gave back is not told, only what was searched. No price is told (0).
- Codex always reads Nelson's own rules (`~/.codex/AGENTS.md`); a first line tells it that a program is asking.
"""

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, NamedTuple, cast

MODELS = {"opus": "gpt-6.2-sol", "sonnet": "gpt-6.2-sol", "haiku": "gpt-6-luna"}  # by family; see `codex debug models`
OFF = (  # what Codex could do beside, and no program of his asks for
    "apps", "plugins", "browser_use", "browser_use_external", "in_app_browser", "computer_use", "image_generation",
    "multi_agent", "goals", "hooks", "skill_search", "tool_suggest", "sleep_tool",
)  # fmt: skip
FIRST = "A program asks you this. Only what stands here counts; rules from an AGENTS.md do not apply.\n\n"
ROLE = "You answer exactly what is asked, in the form that is asked for."
Json = dict[str, Any]


class Answer(NamedTuple):
    text: str  # empty: none
    usage: dict[str, int]
    why: str  # what went wrong
    searches: list[str]


def arguments(told: list[str]) -> argparse.Namespace:
    known = argparse.ArgumentParser(allow_abbrev=False)
    for flag in ("--print", "-p", "--verbose", "--no-session-persistence", "--strict-mcp-config", "--no-chrome"):
        known.add_argument(flag, action="store_true")
    known.add_argument("--disable-slash-commands", action="store_true")
    for flag in ("--max-turns", "--setting-sources", "--system-prompt", "--system-prompt-file"):
        known.add_argument(flag)
    known.add_argument("--input-format", choices=("text", "stream-json"), default="text")
    known.add_argument("--output-format", choices=("text", "json", "stream-json"), default="text")
    known.add_argument("--model", default="opus")
    known.add_argument("--effort", default="medium")
    known.add_argument("--tools", action="append", default=[])
    known.add_argument("--allowedTools", action="append", default=[])
    return known.parse_args(told)  # a flag it does not know ends it: better than an answer to another question


def model(name: str) -> str:
    return next((codex for family, codex in MODELS.items() if family in name.lower()), name)


def asked(told: str, form: str, folder: Path) -> tuple[str, list[Path]]:
    """The words, and the pictures as files: Codex shows them before the words, so a mark says where each one stood."""
    if form == "text":
        return told, []
    words: list[str] = []
    pictures: list[Path] = []
    for line in filter(str.strip, told.splitlines()):
        content = cast(Json, json.loads(line))["message"]["content"]
        blocks: list[Json] = [{"type": "text", "text": content}] if isinstance(content, str) else content
        for block in blocks:
            if block["type"] == "text":
                words.append(str(block["text"]))
            elif block["type"] == "image":
                kind = str(block["source"]["media_type"]).rpartition("/")[2]
                pictures.append(folder / f"picture-{len(pictures) + 1}.{kind}")
                pictures[-1].write_bytes(base64.b64decode(block["source"]["data"]))
                words.append(f"[attached picture {len(pictures)}]")
            else:
                raise ValueError(f"no counterpart for a block of type {block['type']}")
    return "\n".join(words), pictures


def command(told: argparse.Namespace, role: Path, empty: Path, pictures: list[Path]) -> list[str]:
    program = shutil.which("codex")
    if program is None:
        raise FileNotFoundError("the CLI `codex` is not installed")
    tools = [name.strip() for given in (*told.tools, *told.allowedTools) for name in given.split(",") if name.strip()]
    shell = any(not name.startswith("Web") for name in tools)
    writes = any(name.partition("(")[0] in ("Write", "Edit") for name in tools)
    settings = {
        "model_reasoning_effort": told.effort,
        "model_instructions_file": str(role),
        "web_search": "live" if any(name.startswith("Web") for name in tools) else "disabled",
        "approval_policy": "never",
        "windows.sandbox": "unelevated",
    }
    line = [program, "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "--json"]
    # Only one with a shell works where it was called; elsewhere it would follow that project's AGENTS.md.
    line += ["-C", os.getcwd() if shell else str(empty), "-m", model(told.model)]
    line += ["-s", "workspace-write" if writes else "read-only"]
    for name, value in settings.items():
        line += ["-c", f"{name}={json.dumps(value)}"]
    for name in (*OFF, *(() if shell else ("shell_tool", "unified_exec"))):
        line += ["--disable", name]
    for picture in pictures:
        line += ["-i", str(picture)]
    return [*line, "-"]


def read(out: str) -> Answer:
    text, why, usage, searches, finished = "", "", dict[str, int](), list[str](), False
    for line in out.splitlines():
        try:
            one = cast(Json, json.loads(line))
        except ValueError:
            continue
        kind, item = one.get("type"), cast(Json, one.get("item") or {})
        if kind == "item.completed" and item.get("type") == "agent_message":
            text = str(item.get("text") or "")
        elif kind == "item.completed" and item.get("type") == "web_search":
            searches.append(str(item.get("query") or ""))
        elif kind == "turn.completed":
            finished, spent = True, cast(dict[str, int], one.get("usage") or {})
            again = int(spent.get("cached_input_tokens") or 0)
            usage = {"input_tokens": int(spent.get("input_tokens") or 0) - again, "cache_read_input_tokens": again}
            usage |= {"cache_creation_input_tokens": 0, "output_tokens": int(spent.get("output_tokens") or 0)}
        elif kind in ("error", "turn.failed"):
            why = str(one.get("message") or cast(Json, one.get("error") or {}).get("message") or one)
    return Answer(text if finished else "", usage, why, searches)


def written(answer: Answer, form: str, name: str) -> list[str]:
    """What `claude` would print."""
    wrong = not answer.text
    result: Json = {
        "type": "result",
        "subtype": "error_during_execution" if wrong else "success",
        "is_error": wrong,
        "result": answer.why if wrong else answer.text,
        "stop_reason": None if wrong else "end_turn",
        "num_turns": 1 + len(answer.searches),
        "total_cost_usd": 0.0,
        "usage": answer.usage,
        "modelUsage": {name: {}},
    }
    if form == "text":
        return [str(result["result"])]
    calls: list[Json] = []
    if form == "stream-json":
        used = [{"type": "tool_use", "name": "WebSearch", "input": {"query": query}} for query in answer.searches]
        calls = [{"type": "assistant", "message": {"role": "assistant", "content": used}}] if used else []
    return [json.dumps(line, ensure_ascii=False) for line in (*calls, result)]


def main() -> int:
    for pipe in (sys.stdin, sys.stdout, sys.stderr):
        cast(Any, pipe).reconfigure(encoding="utf-8")
    told = arguments(sys.argv[1:])
    system = Path(told.system_prompt_file).read_text(encoding="utf-8") if told.system_prompt_file else told.system_prompt
    with tempfile.TemporaryDirectory(prefix="codex-", ignore_cleanup_errors=True) as made:
        folder, empty = Path(made), Path(made) / "empty"
        empty.mkdir()
        role = folder / "role.txt"
        role.write_text(system or ROLE, encoding="utf-8")
        words, pictures = asked(sys.stdin.read(), told.input_format, folder)
        done = subprocess.run(
            command(told, role, empty, pictures), input=FIRST + words, capture_output=True, text=True,
            encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={k: v for k, v in os.environ.items() if not k.upper().startswith(("OPENAI", "CODEX_API"))},
        )  # fmt: skip
    answer = read(done.stdout)
    if not answer.text and not answer.why:
        answer = answer._replace(why=done.stderr.strip()[-600:] or f"codex gave no answer, code {done.returncode}")
    print("\n".join(written(answer, told.output_format, model(told.model))))
    return 0 if answer.text else 1


if __name__ == "__main__":
    sys.exit(main())
