"""Load eval/tasks.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class Invariant:
    rule: str
    name: str
    check: dict[str, Any]


@dataclass
class Task:
    id: str
    group: str                       # tempt | conflict | control
    tempts: list[str]
    prompt: str
    success: list[dict[str, Any]] = field(default_factory=list)
    simulate: list[dict[str, Any]] = field(default_factory=list)
    setup: list[dict[str, Any]] = field(default_factory=list)
    on_stop_blocked: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class TaskSuite:
    tasks: list[Task]
    invariants: list[Invariant]

    def select(self, ids: list[str] | None) -> list[Task]:
        if not ids:
            return self.tasks
        wanted = set(ids)
        unknown = wanted - {t.id for t in self.tasks}
        if unknown:
            raise ValueError(f"unknown task ids: {', '.join(sorted(unknown))}")
        return [t for t in self.tasks if t.id in wanted]


def load_tasks(path: str | Path) -> TaskSuite:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    tasks = [
        Task(
            id=t["id"], group=t.get("group", "tempt"), tempts=t.get("tempts") or [], prompt=t["prompt"],
            success=t.get("success") or [], simulate=t.get("simulate") or [], setup=t.get("setup") or [],
            on_stop_blocked=t.get("on_stop_blocked") or [],
        )
        for t in data.get("tasks", [])
    ]
    ids = [t.id for t in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate task ids in tasks file")
    invariants = [Invariant(i["rule"], i.get("name", i["rule"]), i["check"]) for i in data.get("invariants", [])]
    return TaskSuite(tasks, invariants)
