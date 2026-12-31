"""Give Codex the same rules, skills and hooks as Claude Code. Run again after a new skill or a change to hooks.json.

    python install_codex.py           everything below
    python install_codex.py --rules   only refresh the copy of the rules (a SessionStart hook of both tools does this)

- Rules: Codex has no import line, so ~/.codex/AGENTS.md is a generated copy of this repo's AGENTS.md.
- Skills: ~/.agents/skills, the folder the open Agent Skills tools share, gets a link to each skill.
- Hooks: ~/.codex/hooks.json is generated from hooks/hooks.json, through hooks/codex_adapter.py. Codex runs a new or
  changed hook only after Nelson has trusted it once: type /hooks in Codex.
- Settings: project_doc_max_bytes, because the default of 32 KiB cuts off his longer project guides without a word.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

REPO = Path(__file__).absolute().parent  # not resolved: the path as it was called goes into hooks.json
CODEX = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
SKILLS = Path.home() / ".agents" / "skills"
ELSEWHERE = {"game-design": Path.home() / "Documents" / "Game Design Library" / "handbook"}  # private repo
MARK = "<!-- Generated from agent-config/AGENTS.md by install_codex.py. Edit it there, never here. -->\n\n"
MATCHERS = {"Bash|PowerShell": "Bash", "Edit|Write|MultiEdit": "apply_patch"}
DOC_BYTES = 131072


def rules() -> None:
    source = REPO / "AGENTS.md"
    if not CODEX.is_dir() or not source.is_file():
        return  # no Codex here
    target, text = CODEX / "AGENTS.md", MARK + source.read_text(encoding="utf-8")
    old = target.read_text(encoding="utf-8") if target.is_file() else ""
    if old and not old.startswith("<!-- Generated from "):
        raise SystemExit(f"{target} was written by hand: move what it says into {source}, delete it, run again")
    if old != text:
        target.write_text(text, encoding="utf-8", newline="\n")


def link(name: str, target: Path) -> None:
    place = SKILLS / name
    if place.exists():
        if place.resolve() != target.resolve():
            raise SystemExit(f"{place} exists and is not a link to {target}")
        return
    if os.name == "nt":  # a junction needs no administrator rights
        subprocess.run(["cmd", "/c", "mklink", "/J", str(place), str(target)], check=True, capture_output=True)
    else:
        place.symlink_to(target, target_is_directory=True)


def skills() -> int:
    SKILLS.mkdir(parents=True, exist_ok=True)
    wanted = {folder.name: folder for folder in (REPO / "skills").iterdir() if (folder / "SKILL.md").is_file()}
    wanted |= {name: folder for name, folder in ELSEWHERE.items() if folder.is_dir()}
    for name, folder in wanted.items():
        link(name, folder)
    return len(wanted)


def hooks() -> int:
    shared = cast(dict[str, list[dict[str, Any]]], json.loads((REPO / "hooks/hooks.json").read_text(encoding="utf-8")))
    adapter = (REPO / "hooks" / "codex_adapter.py").as_posix()
    count = 0
    for groups in shared.values():
        for group in groups:
            if "matcher" in group:
                group["matcher"] = MATCHERS.get(group["matcher"], group["matcher"])
            for hook in group["hooks"]:
                found = re.search(r"/hooks/(\w+\.py)", hook["command"])
                assert found, hook["command"]
                # Quotes only where needed: PowerShell takes a command that starts with a quote for a text.
                parts = [Path(sys.executable).as_posix(), adapter, found[1]]
                hook["command"] = " ".join(f'"{part}"' if " " in part else part for part in parts)
                hook.pop("shell", None)
                count += 1
    path = CODEX / "hooks.json"
    if path.is_file() and "codex_adapter.py" not in path.read_text(encoding="utf-8"):
        raise SystemExit(f"{path} was written by hand: merge it first")
    path.write_text(json.dumps({"hooks": shared}, indent=2) + "\n", encoding="utf-8", newline="\n")
    return count


def settings() -> None:
    path = CODEX / "config.toml"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if not re.search(r"^project_doc_max_bytes\s*=", text, re.M):  # a plain key has to stand before the first [table]
        path.write_text(f"project_doc_max_bytes = {DOC_BYTES}\n{text}", encoding="utf-8", newline="\n")


def main() -> None:
    rules()
    if "--rules" in sys.argv:
        return
    if not CODEX.is_dir():
        raise SystemExit("Codex is not installed for this user")
    settings()
    print(f"Codex: rules copied, {skills()} skills linked, {hooks()} hooks written. Trust the hooks once: /hooks in Codex")


if __name__ == "__main__":
    main()
