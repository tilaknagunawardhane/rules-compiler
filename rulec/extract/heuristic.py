"""Offline, deterministic extractor built from a small pattern library.

It recognizes the most common enforceable rule shapes found in real rules
files (protected paths, banned or preferred CLI tools, force-push, secrets,
banned code patterns, "test before commit / finish"). Anything it can't
recognize becomes ADVISORY (or AMBIGUOUS if the wording is vague). It is
conservative on purpose: a missed rule just stays in the prompt, but a wrong
BLOCK rule would get in the agent's way.
"""

from __future__ import annotations

import re

from rulec.ir import Requirement, Rule, RuleKind, Trigger
from rulec.parser import RawRule

I = re.IGNORECASE
EDIT_TOOLS = ["Edit", "Write", "MultiEdit", "NotebookEdit"]
PATH_TOOLS = EDIT_TOOLS + ["Bash"]

TEST_CMD = (
    r"\b((pnpm|npm|yarn|bun)\s+(run\s+)?test|pytest|python\s+-m\s+pytest|go\s+test|cargo\s+test|"
    r"mvn\w*\s+test|gradlew?\s+test|dotnet\s+test|make\s+test)\b"
)

CLI_TOOLS = {
    "npm", "pnpm", "yarn", "bun", "npx", "pip", "pip3", "poetry", "uv", "pipenv", "conda",
    "sudo", "docker", "kubectl", "terraform", "curl", "wget", "make", "cargo", "mvn", "gradle",
}

NEG = r"(never|don'?t|do not|must not|mustn'?t|should not|shouldn'?t|avoid|no)\b"
VAGUE = re.compile(
    r"\b(carefully|careful|appropriate(ly)?|when (needed|necessary|possible)|as needed|be mindful|"
    r"reasonable|where it makes sense|try to|generally|if possible|good judgment|sensible)\b",
    I,
)

# Known banned code patterns -> regex on written content
CODE_PATTERNS = {
    "console.log": r"console\.log\(",
    "debugger": r"\bdebugger\b",
    "print(": r"\bprint\(",
    "print statement": r"\bprint\(",
    "eval": r"\beval\(",
    "alert(": r"\balert\(",
    ": any": r":\s*any\b",
    "any type": r":\s*any\b",
    "`any`": r":\s*any\b",
    "todo": r"\bTODO\b",
    "fixme": r"\bFIXME\b",
    "var ": r"(^|\s)var\s",
    "@ts-ignore": r"@ts-ignore",
}

_PATH_TOKEN = re.compile(r"(?<![\w@])((?:\.{0,2}/)?[\w.*-]+/[\w./*-]*|[\w*-]+\.(?:lock|sql|env|ya?ml|json|toml|lockb|pem|key|ini|cfg|gen\.\w+))(?![\w/])")


def _backticks(text: str) -> list[str]:
    return [t.strip() for t in re.findall(r"`([^`]+)`", text)]


def _cmd_regex(cmd: str) -> str:
    parts = cmd.split()
    return r"(^|[\s;&|(])" + r"\s+".join(re.escape(p) for p in parts) + r"(\s|$)"


def _glob_for(token: str) -> str:
    t = token.strip("`'\".,;:()")
    if t.startswith("./"):
        t = t[2:]
    if t.endswith("/"):
        return t + "**"
    last = t.rsplit("/", 1)[-1]
    if "*" in t or "." in last:
        return t
    return t + "/**"


def _paths(text: str) -> list[str]:
    found: list[str] = []
    candidates = _backticks(text) + [m.group(1) for m in _PATH_TOKEN.finditer(re.sub(r"`[^`]*`", " ", text))]
    for c in candidates:
        c = c.strip()
        if " " in c or c.startswith(("http", "-")) or "(" in c:
            continue
        if "/" in c or _PATH_TOKEN.fullmatch(c):
            g = _glob_for(c)
            if g not in found:
                found.append(g)
    return found


def _test_requirement(text: str) -> Requirement:
    for bt in _backticks(text):
        if re.search(r"\btest", bt, I):
            return Requirement(command_pattern=_cmd_regex(bt).replace(r"(\s|$)", r"\b"))
    return Requirement(command_pattern=TEST_CMD)


def _test_hint(text: str) -> str:
    for bt in _backticks(text):
        if re.search(r"\btest", bt, I):
            return f"`{bt}`"
    return "the test suite"


class HeuristicExtractor:
    name = "heuristic"

    def extract(self, rules: list[RawRule]) -> list[Rule]:
        return [self.extract_one(r) for r in rules]

    # --- pattern library (first match wins) -----------------------------
    def extract_one(self, raw: RawRule) -> Rule:
        t = raw.text
        low = t.lower()
        base = dict(id=raw.id, source=t, origin="heuristic")

        # 1. GATE: tests before commit
        if re.search(r"tests?\b", low) and re.search(r"\bbefore\b[^.]*\bcommit", low):
            return Rule(**base, kind=RuleKind.GATE, stage="pre_tool",
                        trigger=Trigger(tools=["Bash"], command_patterns=[r"git\s+commit\b"]),
                        requires=_test_requirement(t),
                        message=f"Run {_test_hint(t)} after your last change and make sure it passes before committing.",
                        notes="pattern: test-before-commit")

        # 2. GATE: tests must pass before finishing
        if re.search(r"tests?\b", low) and (
            re.search(r"\b(before|when)\b[^.]*\b(finish|finishing|done|complet\w*|wrap\w* up|ending|hand\w* off)", low)
            or re.search(r"\btests?\s+(must|should)\s+(always\s+)?pass", low)
            or re.search(r"(never|don'?t|do not)\s+(leave|finish|end)[^.]*failing\s+tests?", low)
        ):
            return Rule(**base, kind=RuleKind.GATE, stage="stop", requires=_test_requirement(t),
                        message=f"Tests haven't passed since your last edit. Run {_test_hint(t)}, fix failures, then finish.",
                        notes="pattern: tests-pass-before-stop")

        # 3. BLOCK: force push
        if re.search(NEG, low) and re.search(r"force[- ]?push|push\s+(--force|-f)\b", low):
            return Rule(**base, kind=RuleKind.BLOCK,
                        trigger=Trigger(tools=["Bash"], command_patterns=[r"git\s+push\b.*(--force\b|--force-with-lease\b|\s-f\b)"]),
                        message="Force-pushing is not allowed. Push normally, or ask the user.",
                        notes="pattern: no-force-push")

        # 4. BLOCK: committing secrets
        if re.search(NEG, low) and re.search(r"\b(commit|add|check in|push)\b", low) and re.search(
            r"\.env\b|secret|credential|api[ _-]?key|private key", low
        ):
            return Rule(**base, kind=RuleKind.BLOCK,
                        trigger=Trigger(tools=["Bash"], command_patterns=[r"git\s+add\b.*(\.env\b|\.pem\b|\.key\b|id_rsa|credentials)"]),
                        message="Secret files (.env, keys, credentials) must not be committed. Keep them in .gitignore.",
                        notes="pattern: no-secrets-in-git")

        # 5. BLOCK: preferred / banned CLI tool
        tool_rule = self._cli_rule(t, low, base)
        if tool_rule:
            return tool_rule

        # 6. BLOCK: new dependencies
        if re.search(NEG, low) and re.search(r"\b(add|install|introduce)\b", low) and re.search(r"dependenc|packages?\b|librar", low):
            return Rule(**base, kind=RuleKind.BLOCK,
                        trigger=Trigger(tools=["Bash"], command_patterns=[
                            r"\b(npm|pnpm|yarn|bun)\s+(add|install|i)\s+[^-\s]",
                            r"\b(pip3?|uv\s+pip|poetry)\s+(install|add)\s+[^-\s]",
                        ]),
                        message="Adding new dependencies needs the user's approval. Ask the user first.",
                        notes="pattern: no-new-dependencies")

        # 7. CHECK: banned code pattern
        code_rule = self._code_rule(t, low, base)
        if code_rule:
            return code_rule

        # 8. BLOCK: protected paths
        if (re.search(NEG, low) and re.search(r"\b(edit|modify|change|touch|write|update|delete|alter|rewrite)\b", low)) or re.search(
            r"\b(auto-?generated|generated|read-?only|do not edit|immutable)\b", low
        ):
            paths = _paths(t)
            if paths:
                # "don't edit X, add/create a new one instead" -> new files are fine
                existing_only = bool(re.search(r"\b(add|create|write)\s+(a\s+)?new\b", low))
                where = ", ".join(paths)
                if existing_only:
                    msg = f"Existing files in {where} must not be modified. Create a new file instead (e.g. a new numbered migration)."
                elif re.search(r"generated", low):
                    msg = f"{where} is generated. Change the source it is generated from, or ask the user."
                else:
                    msg = f"{where} must not be modified. Ask the user before changing it."
                return Rule(**base, kind=RuleKind.BLOCK,
                            trigger=Trigger(tools=PATH_TOOLS, path_globs=paths, existing_files_only=existing_only),
                            message=msg,
                            notes="pattern: protected-path")

        # 9. vague -> ambiguous, else advisory
        if VAGUE.search(t):
            return Rule(**base, kind=RuleKind.AMBIGUOUS, notes="vague wording; rewrite as a concrete, checkable rule")
        return Rule(**base, kind=RuleKind.ADVISORY, notes="judgment call; stays in the prompt")

    # --- helpers --------------------------------------------------------
    def _cli_rule(self, t: str, low: str, base: dict) -> Rule | None:
        words = re.findall(r"[a-z0-9]+", low)
        tools_mentioned = [w for w in words if w in CLI_TOOLS]

        # "use X instead of / not / rather than / over Y"  or  "use X, never Y"
        m = re.search(
            r"\buse\s+`?([\w.-]+)`?[^.]*?\b(?:instead of|not|rather than|over|never|never use)\s+`?([\w.-]+)`?", low
        )
        preferred, banned = (m.group(1).rstrip("."), m.group(2).rstrip(".")) if m else ("", "")
        if m and banned in CLI_TOOLS and preferred != banned:
            return Rule(**base, kind=RuleKind.BLOCK,
                        trigger=Trigger(tools=["Bash"], command_patterns=[_cmd_regex(banned)]),
                        message=f"This repo uses {preferred}, not {banned}. Run the same command with {preferred}.",
                        notes="pattern: preferred-tool")

        # "never run `cmd`" / "don't use npm"
        if re.search(NEG, low):
            for bt in _backticks(t):
                head = bt.split()[0].lower() if bt.split() else ""
                if head in CLI_TOOLS or head in {"git", "rm"}:
                    return Rule(**base, kind=RuleKind.BLOCK,
                                trigger=Trigger(tools=["Bash"], command_patterns=[_cmd_regex(bt)]),
                                message=f"Don't run `{bt}` in this repo.",
                                notes="pattern: banned-command")
            if len(tools_mentioned) == 1 and re.search(rf"{NEG}\s*(use|run)?\s*`?{tools_mentioned[0]}\b", low):
                banned = tools_mentioned[0]
                return Rule(**base, kind=RuleKind.BLOCK,
                            trigger=Trigger(tools=["Bash"], command_patterns=[_cmd_regex(banned)]),
                            message=f"Don't use {banned} in this repo.",
                            notes="pattern: banned-tool")
        return None

    def _code_rule(self, t: str, low: str, base: dict) -> Rule | None:
        if not re.search(NEG + r"|\bremove\b|\bno\b", low):
            return None
        patterns: list[str] = []
        for key, rx in CODE_PATTERNS.items():
            if key in low and rx not in patterns:
                patterns.append(rx)
        if not patterns:
            return None
        # "Don't use X in production code; use Y in <path>": the part after
        # "use"/"instead" names the alternative, so its paths aren't the scope.
        split = re.split(r"[;,]\s*(?:instead\s*,?\s*)?(?=use\b|prefer\b)|\binstead\b", t, maxsplit=1, flags=I)
        scope, alternative = split[0], (split[1].strip(" .") if len(split) > 1 else "")
        paths = _paths(scope)
        if not paths and re.search(r"production code|source code|\bsrc\b", scope, I):
            paths = ["src/**"]
        message = "The code you just wrote breaks this rule. Remove the banned pattern."
        if alternative:
            message += f" Instead: {alternative[0].upper()}{alternative[1:]}."
        return Rule(**base, kind=RuleKind.CHECK,
                    trigger=Trigger(tools=EDIT_TOOLS, path_globs=paths, content_patterns=patterns),
                    message=message,
                    notes="pattern: banned-code")
