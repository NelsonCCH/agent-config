"""SessionStart hook: refresh Codex's copy of the global rules, so an edit made in either tool reaches the other.
Does nothing where Codex or the repo is absent (cloud sessions get only the hook scripts)."""

import subprocess
import sys
from pathlib import Path

installer = Path(__file__).resolve().parent.parent / "install_codex.py"
if installer.is_file():
    subprocess.run([sys.executable, str(installer), "--rules"], timeout=10)
