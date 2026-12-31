# Backlog for Nelson's Claude setup

Deferred work on this repo's CLAUDE.md, skills and hooks. Not loaded automatically: read it when Nelson asks what is
left or when an item's trigger comes up. Do not start an item before its trigger.

| Item | Trigger |
|---|---|
| Slim the vault and the CLAUDE.md vault section (long, unwrapped, loaded every session) | Nelson starts it ("a bit later", 2026-12-02) |
| Game skills: remove overlap between `game-design`, `game-dev-with-agents`, `game-asset-pipeline`; the last pins dated model ids like image-gen did | Nelson next starts game development |
| First real use of `project-method`; adjust what does not work | Nelson's next new project |
- `agent-config` on the PC is still a link to the real folder `claude-config`: the boot task "Claude Remote" holds it. When that task is stopped: delete the link `agent-config` (the link only), rename the folder to `agent-config`, make a junction `claude-config` -> `agent-config`, start the task. To drop the old name altogether, run `remote-control/install.ps1` as administrator, then remove that junction.
