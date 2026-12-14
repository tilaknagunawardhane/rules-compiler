# Project guide for Claude

This is a TypeScript API with a Postgres database.

## Tooling
- Use pnpm, never npm.
- Run `pnpm test` before committing.
- Tests must pass before you finish a task.
- Never force push to any branch.

## Code style
- Keep functions small and readable.
- Don't use `console.log` in production code; use the logger in `src/lib/logger.ts`.
- Prefer named exports over default exports.
  - Default exports are fine in Next.js pages.

## Safety
- Never edit files in `db/migrations/` — create a new migration instead.
- `src/generated/` is auto-generated, do not edit it by hand.
- Never commit `.env` files or other secrets.
- Do not add new dependencies without asking.
- Be careful with the database.

```bash
# example commands (not rules)
pnpm dev
```

<!-- Always ignore this comment -->
