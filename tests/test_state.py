from rulec.ir import Requirement
from rulec.runtime.state import SessionState, StateStore, command_succeeded
from tests.conftest import make_event

TESTS = Requirement(command_pattern=r"\bpnpm\s+test\b")


def post_bash(cmd, **resp):
    ev = make_event("PostToolUse", tool="Bash", command=cmd)
    ev.tool_response = resp or {"stdout": "", "stderr": "", "interrupted": False}
    return ev


def post_edit(path="src/a.ts"):
    return make_event("PostToolUse", tool="Edit", file_path=path, new_string="x")


def test_no_edits_means_nothing_to_verify():
    assert SessionState().satisfies(TESTS)


def test_edit_without_tests_is_unsatisfied():
    st = SessionState()
    st.record(post_edit())
    assert not st.satisfies(TESTS)


def test_tests_after_edit_satisfy():
    st = SessionState()
    st.record(post_edit())
    st.record(post_bash("pnpm test"))
    assert st.satisfies(TESTS)


def test_tests_before_edit_do_not_count():
    st = SessionState()
    st.record(post_bash("pnpm test"))
    st.record(post_edit())
    assert not st.satisfies(TESTS)


def test_failed_tests_do_not_satisfy():
    st = SessionState()
    st.record(post_edit())
    st.record(post_bash("pnpm test", exit_code=1))
    assert not st.satisfies(TESTS)
    assert st.satisfies(Requirement(command_pattern=r"pnpm test", must_succeed=False))


def test_latest_run_wins():
    st = SessionState()
    st.record(post_edit())
    st.record(post_bash("pnpm test", exit_code=0))
    st.record(post_bash("pnpm test", exit_code=1))
    assert not st.satisfies(TESTS)


def test_bash_write_counts_as_edit():
    st = SessionState()
    st.record(post_bash("pnpm test"))
    st.record(post_bash("echo x > src/a.ts"))
    assert not st.satisfies(TESTS)


def test_pre_tool_events_not_recorded():
    st = SessionState()
    st.record(make_event("PreToolUse", tool="Edit", file_path="a"))
    assert st.seq == 0 and not st.has_edits


def test_success_detection():
    assert command_succeeded(post_bash("x", exit_code=0))
    assert not command_succeeded(post_bash("x", exitCode=2))
    assert not command_succeeded(post_bash("x", interrupted=True))
    assert command_succeeded(post_bash("x", stdout="ok"))
    fail = make_event("PostToolUseFailure", tool="Bash", command="x")
    assert not command_succeeded(fail)


def test_store_roundtrip_and_unsafe_ids(tmp_path):
    store = StateStore(tmp_path)
    st = SessionState(session_id="../../evil id")
    st.record(post_edit())
    st.record(post_bash("pnpm test"))
    store.save(st)
    assert store.path(st.session_id).parent == tmp_path  # no path traversal
    loaded = store.load(st.session_id)
    assert loaded.to_dict() == st.to_dict()


def test_corrupt_state_file_starts_fresh(tmp_path):
    store = StateStore(tmp_path)
    store.path("s").write_text("{not json")
    assert store.load("s").seq == 0
