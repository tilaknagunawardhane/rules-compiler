# Rules Compiler (`rulec`)

> Rules in prompts are suggestions. Rules Compiler turns them into guarantees.

Coding agents (Claude Code, Cursor, Codex) are steered with rules files such as `CLAUDE.md` and `AGENTS.md`. The model may skip those rules, especially in long files and long sessions. `rulec` compiles every mechanically enforceable rule into a **deterministic hook** that the agent can't ignore. It keeps judgment-based rules in the prompt, and measures how well each rule is followed.

🚧 Work in progress. See [TASKS.md](TASKS.md) for the build plan.

## Quick start (Phase 1)

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows  (source .venv/bin/activate on macOS/Linux)
pip install -e ".[dev]"

rulec validate examples/policy.example.yaml
pytest
```
