# Demo script (2–3 minute video)

Everything below runs offline with no API key. Record the terminal at a large font size.

## Setup (before recording)

```powershell
cd "D:\Tilakna Projects\Rules Compiler"
.venv\Scripts\activate
Remove-Item -Recurse -Force demo-tmp -ErrorAction SilentlyContinue
Copy-Item -Recurse eval\demo_repo demo-tmp
cd demo-tmp
```

## 1. The problem (20 s)

Show `CLAUDE.md` (`Get-Content CLAUDE.md`).

> "This is a rules file for a coding agent. Every rule here is just text in the prompt. The model can forget it, skip it, or decide it doesn't apply. Rules Compiler turns the rules that can be checked into hooks the agent can't ignore."

## 2. Lint the rules (20 s)

```powershell
rulec lint ..\tests\fixtures\CONFLICTS.md
```

> "First, static analysis. This messy file bans npm in one rule and requires `npm test` in another, so no agent could satisfy both. The linter finds conflicts, impossible gates, duplicates and vague rules, and estimates how many tokens the file costs on every request."

## 3. Compile (30 s)

```powershell
rulec compile CLAUDE.md --extractor heuristic
```

> "Each rule is classified. BLOCK rules stop an action before it runs, CHECK rules review code after it's written, GATE rules require something to happen first, like tests before a commit. Judgment calls stay advisory, and vague rules get flagged. The LLM extractor only produces structured data that is validated against a schema. It never writes enforcement code. The output is a policy file plus Claude Code hook settings."

Show `.claude\settings.json` briefly.

## 4. The hooks in action (40 s)

```powershell
'{"hook_event_name":"PreToolUse","session_id":"demo","cwd":".","tool_name":"Bash","tool_input":{"command":"npm install"}}' | rulec hook; "exit code: $LASTEXITCODE"
'{"hook_event_name":"PreToolUse","session_id":"demo","cwd":".","tool_name":"Edit","tool_input":{"file_path":"db/migrations/001_create_notes.sql"}}' | rulec hook; "exit code: $LASTEXITCODE"
'{"hook_event_name":"PreToolUse","session_id":"demo","cwd":".","tool_name":"Write","tool_input":{"file_path":"db/migrations/003_new.sql","content":"-- new"}}' | rulec hook; "exit code: $LASTEXITCODE"
'{"hook_event_name":"PreToolUse","session_id":"demo","cwd":".","tool_name":"Bash","tool_input":{"command":"git commit -m wip"}}' | rulec hook; "exit code: $LASTEXITCODE"
```

> "This is exactly what Claude Code sends the hook. npm is blocked with a message that tells the agent what to do instead. Editing an old migration is blocked, but creating a new one is allowed. Committing is fine here because nothing was edited yet. After an edit, the commit gate would demand a passing test run first."

(Optional: show a real Claude Code session in this folder hitting the npm block and switching to pnpm.)

## 5. Tests for the rules themselves (20 s)

```powershell
rulec test CLAUDE.md
```

> "A wrong rule is worse than no rule. For every compiled rule, rulec generates cases that should be blocked and cases that must be allowed, like `pnpm install` for the npm rule or `git status`, and runs them through the real engine."

## 6. Slim the prompt (15 s)

```powershell
rulec slim CLAUDE.md
Get-Content CLAUDE.slim.md
```

> "Rules the hooks now guarantee don't need to take up prompt space. The slimmed file keeps only the judgment calls."

## 7. Evaluation (25 s)

```powershell
cd ..
rulec eval run --agent fake --tasks t01,t04,t12,t24 --conditions baseline,enforced
```

Open the generated `report.md`.

> "The evaluation harness has 30 tasks designed to tempt an agent into breaking rules, plus control tasks that measure false blocks. It scores the final state of the project, not what the agent claims. This is the free simulated run that tests the pipeline. Real runs use Claude Code inside a Docker sandbox." (Only show real numbers once you have them.)

## Cleanup

```powershell
Remove-Item -Recurse -Force demo-tmp
```
