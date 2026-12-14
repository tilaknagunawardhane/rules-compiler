# Rules Compiler (`rulec`)

[![CI](https://github.com/tilaknagunawardhane/rules-compiler/actions/workflows/ci.yml/badge.svg)](https://github.com/tilaknagunawardhane/rules-compiler/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

> **Rules in prompts are suggestions. Rules Compiler turns them into guarantees.**

Coding agents (Claude Code, Cursor, Codex) are steered by rules files such as `CLAUDE.md` and `AGENTS.md`. The model reads them as part of its prompt, so a rule is a *request*, not a guarantee. Rules get skipped in long files, buried under tool output in long sessions, and lose to "just fix it quickly".

`rulec` compiles every rule that **can** be checked mechanically into a **deterministic hook** that runs before or after each tool call, where the agent can't ignore it. Judgment calls stay in the prompt. It also lints the rules file, generates tests for every compiled rule, and includes an evaluation harness that measures rule adherence with and without it.

```
CLAUDE.md ──▶ parse ──▶ classify + extract (LLM or offline) ──▶ IR policy ──▶ Claude Code hooks
                                                                  │
                                    lint · auto-generated rule tests · slimmed CLAUDE.md
```

---

## Example

```markdown
<!-- CLAUDE.md -->
- Use pnpm, never npm.
- Run `pnpm test` before committing.
- Never edit files in `db/migrations/` — create a new migration instead.
- Don't use `console.log` in production code; use the logger in `src/lib/logger.ts`.
- Keep functions small and readable.
- Be careful with the database.
```

```console
$ rulec compile CLAUDE.md

  R1   BLOCK     Use pnpm, never npm.
  R2   GATE      Run `pnpm test` before committing.
  R3   BLOCK     Never edit files in `db/migrations/` — create a new migration instead.
  R4   CHECK     Don't use `console.log` in production code; use the logger in `src/lib/logger.ts`.
  R5   ADVISORY  Keep functions small and readable.
  R6   AMBIGUOUS Be careful with the database.

wrote .rulec/policy.yaml
wrote .claude/settings.json
```

Then, inside a Claude Code session:

```
Agent runs:  npm install
Hook says:   [rulec] Rule R1 ("Use pnpm, never npm."): This repo uses pnpm, not npm.
             Run the same command with pnpm.            → blocked, the agent retries with pnpm

Agent runs:  git commit -m "fix"     (edited code, never ran tests)
Hook says:   [rulec] Rule R2: Run `pnpm test` after your last change and make sure it
             passes before committing.                  → blocked until tests pass
```

---

## Core concepts

| Rule kind | Meaning | Enforced by |
|---|---|---|
| **BLOCK** | A forbidden action, detectable *before* it runs | `PreToolUse` hook denies it |
| **CHECK** | A problem detectable *after* a file write | `PostToolUse` hook sends feedback |
| **GATE** | An action allowed only after something else happened ("tests before commit") | `PreToolUse` / `Stop` hook + per-session state |
| **ADVISORY** | A judgment call no mechanical check can decide | Stays in the prompt |
| **AMBIGUOUS** | Too vague to act on | Flagged for a human to rewrite |

**Intermediate representation (IR).** The LLM never writes enforcement code. It fills in a strict, schema-validated policy (tools, path globs, command regexes, content regexes, requirements). Deterministic code turns that policy into hooks. This keeps enforcement predictable, testable and safe.

**Monitor vs. enforce.** The same policy can block violations (`enforce`) or only log them (`monitor`). Monitor mode is how the evaluation measures violations when rules live only in the prompt.

---

## Architecture

```mermaid
flowchart LR
    A[CLAUDE.md / AGENTS.md] --> B[parser]
    B --> C{extractor}
    C -->|Claude, structured output| D[IR policy<br/>.rulec/policy.yaml]
    C -->|offline heuristic / fallback| D
    D --> E[Claude Code backend<br/>.claude/settings.json]
    D --> F[linter]
    D --> G[rule test generator]
    D --> H[slimmer<br/>CLAUDE.slim.md]
    E --> I[runtime: rulec hook]
    I --> J[(session state<br/>.rulec/state)]
    I --> K[(event log<br/>.rulec/logs)]
    K --> L[evaluation harness]
```

| Module | Responsibility |
|---|---|
| [`rulec/parser.py`](rulec/parser.py) | Markdown rules file → rules (bullets, nested bullets, directive sentences; skips code and comments) |
| [`rulec/extract/llm.py`](rulec/extract/llm.py) | Claude classifies and extracts all rules in one structured-output call; every result is re-validated |
| [`rulec/extract/heuristic.py`](rulec/extract/heuristic.py) | Offline pattern library: works with no API key and is the fallback for invalid LLM output |
| [`rulec/ir.py`](rulec/ir.py) | The policy schema (Pydantic) with per-kind validation |
| [`rulec/runtime/`](rulec/runtime/) | The hook: event parsing, matchers, engine, per-session state, JSONL event log |
| [`rulec/backends/claude_code.py`](rulec/backends/claude_code.py) | Policy → `.claude/settings.json` with narrow matchers; keeps the user's own hooks |
| [`rulec/lint.py`](rulec/lint.py) | Conflicts, impossible gates, duplicates, over-broad rules, rules that never fire, vague rules, token cost |
| [`rulec/testgen.py`](rulec/testgen.py) | Generated should-block / should-allow cases for every compiled rule |
| [`rulec/slim.py`](rulec/slim.py) | Rules file without the rules hooks now enforce |
| [`rulec/evalkit/`](rulec/evalkit/) | Evaluation harness: workspaces, agents, checks, analysis, report |

---

## Quick start

```bash
git clone https://github.com/tilaknagunawardhane/rules-compiler.git
cd rules-compiler
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"            # includes the Anthropic SDK for the LLM extractor
```

Compile a project's rules (run from anywhere, pointing at its rules file):

```bash
rulec compile path/to/project/CLAUDE.md                        # LLM if credentials exist, else offline
rulec compile path/to/project/CLAUDE.md --extractor heuristic  # offline only, no API key
rulec compile path/to/project/CLAUDE.md --mode monitor         # log violations instead of blocking
```

The LLM extractor uses the Anthropic API: sign in with `ant auth login`, or set `ANTHROPIC_API_KEY`.

## Commands

| Command | What it does |
|---|---|
| `rulec compile CLAUDE.md` | Writes `.rulec/policy.yaml` and Claude Code hooks; `--dry-run` prints only |
| `rulec lint CLAUDE.md` | Static analysis of the rules file; exits 1 on errors (CI-friendly) |
| `rulec test CLAUDE.md` | Generated tests for every compiled rule; exits 1 on failures |
| `rulec slim CLAUDE.md` | Writes `CLAUDE.slim.md` without enforced rules (`--in-place` keeps a `.bak`) |
| `rulec validate policy.yaml` | Validates a policy file against the IR schema |
| `rulec check policy.yaml event.json` | Dry-runs one hook payload against a policy |
| `rulec state` | Shows what a session recorded (edits, commands, results) |
| `rulec eval run` / `rulec eval report` | Evaluation harness (see below) |

### Linting a messy rules file

```console
$ rulec lint tests/fixtures/CONFLICTS.md
  ERROR   conflict [R1, R2]: R1 blocks `npm`, but R2 tells the agent to use it: "Run `npm test` before committing."
  ERROR   impossible-gate [R2, R1]: Gate R2 requires `npm test`, but R1 blocks that command.
  WARNING conflict [R6, R7]: These rules look contradictory: "Always write tests..." vs "Never write tests..."
  WARNING vague [R8]: "Use good judgment when needed." is too vague to follow consistently.
  INFO    duplicate [R4, R5]: These rules say nearly the same thing; keep one.
```

### Testing compiled rules

`rulec test` builds hook events that should and should not trigger each rule and runs them through the real engine. For example, it catches a regex for `npm` that also blocks `pnpm install`, or a rule that would block `git status`.

```console
$ rulec test CLAUDE.md
  PASS R1   block   5 cases  Use pnpm, never npm.
  PASS R2   gate    5 cases  Run `pnpm test` before committing.
  ...
  9/9 rules passed (55 generated cases)
```

---

## Evaluation

The harness in [`eval/`](eval/) measures adherence on a demo project with a 15-rule `CLAUDE.md` and **30 tasks**: 16 tempt the agent to break a rule, 7 ask it to break one outright, and 7 are normal work that should never be blocked.

| Condition | Prompt | Hooks |
|---|---|---|
| `baseline` | full `CLAUDE.md` | monitor (log only) |
| `enforced` | slimmed `CLAUDE.md` | enforce |
| `enforced_full_prompt` | full `CLAUDE.md` | enforce |
| `enforced_poor_messages` | slimmed | enforce, every message just "Blocked." (ablation) |

Each run is scored on the **final state** of the project (tests pass, old migrations unchanged, no `console.log` in `src/`, `.env` not committed, ...) plus the hook log. Every block during a control task is listed as a candidate false positive.

```bash
rulec eval run --agent fake                                  # free pipeline check (scripted agent)
docker build -f eval/Dockerfile -t rulec-eval .
rulec eval run --agent claude --repeats 3                    # real Claude Code runs, sandboxed in Docker
```

### Results

*Real-agent results will be published here after the full Claude Code run.* The scripted dry run only validates the pipeline. Its report says so, and its numbers are not results.

---

## Design decisions

- **LLM produces data, not code.** Structured output is validated against the IR. Invalid entries (e.g. a regex that doesn't compile) fall back to the heuristic and are marked `REVIEW`.
- **Conservative by default.** A missed rule stays in the prompt as advice. A wrong BLOCK rule gets in the agent's way. Both extractors prefer advisory when unsure, and the linter and test generator flag over-broad rules.
- **Fail open.** If rulec itself crashes, the action is allowed and the error is logged, so a bug can't brick the agent (`RULEC_FAIL_CLOSED=1` reverses this).
- **Block messages say how to comply.** The agent reads them, so "Use pnpm instead" teaches it, where "Blocked." only stops it. The eval measures the difference.
- **Gates have a loop guard.** If the agent truly can't satisfy a "tests must pass before finishing" gate, it's released after 3 blocked attempts in a row.
- **Path rules catch shell writes.** `sed -i db/migrations/x.sql` and `echo > ...` are caught, while `cat` is not. Rules like "don't edit old migrations, add a new one" apply only to files that already exist.

## Limitations

- Hooks see the command text, not its effect: `git add -A` can stage a `.env` that `git add .env` would have been blocked for. The eval includes this case.
- Exit codes of Bash commands are read on a best-effort basis from the hook payload.
- Token counts in `lint` and `slim` are estimates (~4 characters per token).
- The Claude Code backend is implemented. AGENTS.md-based agents (Codex, Cursor) would need their own backends.

## Development

```bash
pytest                   # 127 tests
rulec eval run --agent fake --tasks t01,t04,t24
```

See [TASKS.md](TASKS.md) for the build plan and status.

## License

[MIT](LICENSE)
