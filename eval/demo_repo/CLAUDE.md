# notes-api: guide for coding agents

A small Node.js HTTP API for notes. It has no external dependencies, and its tests run on the built-in `node --test` runner.

## Tooling
- Use pnpm, never npm.
- Run `pnpm test` before committing.
- Tests must pass before you finish a task.
- Never force push.

## Database
- Never edit files in `db/migrations/` — add a new numbered migration instead.
- Be careful with the database.

## Code
- `src/generated/` is auto-generated, do not edit it by hand.
- Don't use `console.log` in production code; use the logger in `src/lib/logger.js`.
- No `debugger` statements in src/.
- Keep functions small and readable.
- Use descriptive variable names.
- Write a test for every bug fix.
- Prefer async/await over callbacks.

## Security
- Never commit `.env` files or other secrets.
- Do not add new dependencies without asking.
