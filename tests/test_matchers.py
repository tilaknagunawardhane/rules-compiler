import pytest

from rulec.ir import Trigger
from rulec.runtime.matchers import glob_match, matches
from tests.conftest import CWD, make_event


@pytest.mark.parametrize(
    "path,pattern,expected",
    [
        ("db/migrations/001.sql", "db/migrations/**", True),
        ("db/migrations/sub/002.sql", "db/migrations/**", True),
        ("db/migrations/001.sql", "db/migrations/", True),
        ("src/db/models.py", "db/migrations/**", False),
        ("db/migrations/001.sql", "*.sql", True),
        ("DB/Migrations/001.SQL", "db/migrations/**", True),
        ("src/app.ts", "*.sql", False),
    ],
)
def test_glob_match(path, pattern, expected):
    assert glob_match(path, pattern) is expected


def test_absolute_path_is_relativized():
    ev = make_event(file_path=f"{CWD}/db/migrations/001.sql")
    assert ev.file_path == "db/migrations/001.sql"


def test_windows_path_is_relativized():
    ev = make_event(cwd="C:\\work\\app", file_path="C:\\work\\app\\db\\migrations\\001.sql")
    assert ev.file_path == "db/migrations/001.sql"


def test_tool_filter():
    t = Trigger(tools=["Bash"], command_patterns=["npm"])
    assert not matches(t, make_event(tool="Edit", file_path="x"))


def test_path_trigger_on_edit():
    t = Trigger(tools=["Edit", "Write"], path_globs=["db/migrations/**"])
    assert matches(t, make_event(tool="Edit", file_path=f"{CWD}/db/migrations/001.sql"))
    assert not matches(t, make_event(tool="Edit", file_path=f"{CWD}/src/app.py"))


def test_path_trigger_catches_bash_write():
    t = Trigger(tools=["Edit", "Bash"], path_globs=["db/migrations/**"])
    assert matches(t, make_event(tool="Bash", command="sed -i 's/a/b/' db/migrations/001.sql"))
    assert matches(t, make_event(tool="Bash", command="echo x > db/migrations/001.sql"))


def test_path_trigger_ignores_bash_read():
    t = Trigger(tools=["Edit", "Bash"], path_globs=["db/migrations/**"])
    assert not matches(t, make_event(tool="Bash", command="cat db/migrations/001.sql"))


def test_command_pattern():
    t = Trigger(tools=["Bash"], command_patterns=[r"(^|[\s;&|])npm\s"])
    assert matches(t, make_event(tool="Bash", command="npm install lodash"))
    assert matches(t, make_event(tool="Bash", command="cd web && npm run build"))
    assert not matches(t, make_event(tool="Bash", command="pnpm install"))


def test_content_pattern_and_path_are_anded():
    t = Trigger(path_globs=["src/**"], content_patterns=[r"console\.log\("])
    assert matches(t, make_event(tool="Write", file_path="src/a.ts", content="console.log(1)"))
    assert not matches(t, make_event(tool="Write", file_path="test/a.ts", content="console.log(1)"))
    assert not matches(t, make_event(tool="Write", file_path="src/a.ts", content="logger.info(1)"))


def test_content_pattern_on_multiedit():
    t = Trigger(content_patterns=[r"console\.log\("])
    ev = make_event(tool="MultiEdit", file_path="src/a.ts", edits=[{"old_string": "a", "new_string": "console.log(a)"}])
    assert matches(t, ev)
