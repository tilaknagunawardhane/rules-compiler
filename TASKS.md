# Rules Compiler: Build Task Sheet

Tracks the build phase by phase. Tick a box when that task is done and tested.

**Goal:** a working, tested tool that compiles agent rules files (`CLAUDE.md` / `AGENTS.md`) into enforced Claude Code hooks, lints them, and measures rule adherence.

**Language:** Python 3.11+ (pydantic, typer, pyyaml, pytest).

---

## Phase 1: Foundation (IR + runtime engine)
The core: a policy format, and the engine that enforces it inside a hook.

- [x] Project setup: `pyproject.toml`, `.gitignore`, package layout, virtual env
- [x] `rulec/ir.py`: policy schema (Rule, Trigger, Requirement, Policy) with validation
- [x] `rulec/runtime/events.py`: parse Claude Code hook JSON into a typed event
- [x] `rulec/runtime/matchers.py`: tool, path-glob, command-regex and content-regex matching
- [x] `rulec/runtime/engine.py`: evaluate BLOCK and CHECK rules, monitor vs enforce mode
- [x] `rulec/runtime/hook.py`: hook entry point (stdin → decision → exit code), fail-open on errors, JSONL event log
- [x] `rulec/cli.py`: `rulec validate`, `rulec check`, `rulec hook`
- [x] `examples/policy.example.yaml`
- [x] Unit tests for IR, matchers, engine and hook

**Done when:** a hand-written policy blocks `Edit db/migrations/001.sql` and `npm install` in tests.

## Phase 2: GATE rules + session state
Rules like "run tests before committing" and "tests must pass before finishing".

- [x] `rulec/runtime/state.py`: per-session state file (edits, commands run, exit codes)
- [x] PostToolUse records state; PreToolUse/Stop checks requirements
- [x] GATE support in engine (`requires: {command_pattern, must_succeed, after: last_edit}`)
- [x] Tests for full multi-step sessions

**Done when:** `git commit` is blocked until tests have passed after the last edit.

## Phase 3: Compiler front end (rules file → IR → hooks)
- [x] `rulec/parser.py`: markdown rules file → list of raw rules
- [x] `rulec/extract/llm.py`: Claude classifies + extracts all rules in one structured-output call; every result re-validated against the IR, invalid ones fall back to the heuristic and are flagged REVIEW
- [x] `rulec/extract/heuristic.py`: offline pattern-library extractor (no API key; used in tests and as fallback)
- [x] `rulec/compiler.py`: pipeline with `auto` mode (LLM, falls back to offline)
- [x] `rulec/backends/claude_code.py`: IR → `.claude/settings.json` hooks (narrow matchers, keeps the user's own hooks)
- [x] `rulec compile` command (writes policy, settings, review summary; `--dry-run`, `--mode monitor`)
- [x] Tests with a fixture `CLAUDE.md`, a fake LLM client and an end-to-end compile → enforce test

**Done when:** `rulec compile CLAUDE.md` produces a valid policy plus a working `settings.json`.

## Phase 4: Linter, rule tests, slimmed rules file
- [x] `rulec/lint.py`: conflicts, impossible gates, duplicates, over-broad rules, rules that never fire, vague rules, token cost
- [x] `rulec/testgen.py`: should-block / should-allow cases per rule, auto-run (catches e.g. an unanchored `npm` regex that also blocks `pnpm`)
- [x] `rulec/slim.py`: slimmed `CLAUDE.md` (enforced rules removed, advisory kept, empty sections dropped)
- [x] `rulec lint`, `rulec test` and `rulec slim` commands (lint/test exit 1 on failure, for CI)
- [x] Tests (incl. a deliberately messy `CONFLICTS.md` fixture)

**Done when:** `rulec lint` reports a conflict like "use npm" vs "use pnpm".

## Phase 5: Evaluation harness
- [x] `eval/demo_repo/`: Node notes API (no deps) with a 15-rule `CLAUDE.md`
- [x] `eval/tasks.yaml`: 30 tasks (16 tempt, 7 conflict, 7 control) + rule invariants checked after every run
- [x] `rulec/evalkit/runner.py` + `agents.py`: Claude Code headless per task × condition × repeats, traces saved
- [x] `rulec/evalkit/analyze.py`: violation rate, task success, recovery after block, control-task blocks, cost, turns
- [x] `rulec/evalkit/report.py`: Markdown report (`rulec eval report`)
- [x] Dry-run mode: scripted fake agent (`rulec eval run --agent fake`), report marked SIMULATED
- [x] `eval/Dockerfile` sandbox for real runs (Claude Code runs with permissions disabled only inside it)
- [x] Precision fix found while building tasks: path rules can apply to existing files only ("add a new migration instead")
- [ ] Verify the Docker image builds and one real run works (needs Docker Desktop running + API key)

**Done when:** one command runs the suite and writes a report. (Real numbers come from actually running it.)

## Phase 6: Polish + presentation
- [x] README: problem, concepts, architecture diagram (Mermaid), quick start, commands, eval, design decisions, limitations
- [x] GitHub Actions CI: pytest on Python 3.11–3.13 + Windows, dogfood lint/test, simulated eval, Docker image build
- [x] Demo script for the video (`docs/DEMO.md`), rehearsed; fixed protected-path block messages found while rehearsing
- [x] CV bullet points + portfolio description (`CV_AND_PORTFOLIO.md`, git-ignored)
- [x] LICENSE (MIT)
- [ ] Confirm the first CI run on GitHub is green

---

## Later (learning + real results, after the CV deadline)
- [ ] Hand-label 15–20 public rules files; measure classifier accuracy
- [ ] Run the real eval and fill in the results table
- [ ] Record the demo video
- [ ] Write the blog post
