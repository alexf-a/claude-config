"""Tests for peer-state. Run: uv run --with pytest pytest ~/.claude/bin/test_peer_state.py"""

import importlib.machinery
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

_loader = importlib.machinery.SourceFileLoader("peer_state", str(Path(__file__).with_name("peer-state")))
ps = importlib.util.module_from_spec(importlib.util.spec_from_loader("peer_state", _loader))
_loader.exec_module(ps)

ORCH = "0rch0000-0000-0000-0000-000000000000"
PEER = "peer0000-0000-0000-0000-000000000000"


@pytest.fixture
def store(tmp_path):
    return ps.StateStore(tmp_path)


@pytest.fixture
def peer(store, monkeypatch):
    monkeypatch.setenv(ps.OWN_ID_VAR, PEER)
    return store.init(ORCH, PEER)


def test_unknown_type_refused(peer):
    with pytest.raises(SystemExit):
        ps.Cli(ps.StateStore(peer.path.parent.parent)).run(["set", "finished", "x"])
    text = peer.path.read_text().replace('"working"', '"finished"')
    with pytest.raises(ValueError):
        ps.PeerState.from_json(text)


def test_init_round_trip_and_layout(store, peer):
    assert peer.orchestrator_id == ORCH and peer.peer_id == PEER
    state = peer.read()
    assert state.status.type is ps.StatusType.WORKING
    assert not state.redeclare_owed
    assert json.loads(peer.path.read_text())["status"] == {"type": "working", "description": "starting"}
    assert store.own(PEER) == peer and store.peers_of(ORCH) == [peer]
    assert store.own("nobody") is None and store.own("") is None


def test_write_leaves_no_temp_files(peer):
    peer.write(peer.read())
    assert [p.name for p in peer.path.parent.iterdir()] == [f"{PEER}.json"]


def test_set_declares_and_rearms_escalation_only_on_change(store, peer):
    cli = ps.Cli(store)
    state = peer.read()
    state.escalated = True
    peer.write(state)
    cli.run(["set", "blocked", "needs review", "--task", "chunk 3"])
    state = peer.read()
    assert (state.status.type, state.task, state.escalated) == (ps.StatusType.BLOCKED, "chunk 3", False)
    state.escalated = True
    state.woken_at = ps.now()
    peer.write(state)
    assert peer.read().redeclare_owed
    cli.run(["set", "blocked", "needs review"])  # same block: no second message owed
    state = peer.read()
    assert state.escalated and not state.redeclare_owed and state.task == "chunk 3"


def test_set_without_orchestrator_is_a_no_op(store, monkeypatch, capsys):
    monkeypatch.setenv(ps.OWN_ID_VAR, "lonely")
    assert ps.Cli(store).run(["set", "done", "x"]) == 0
    assert "not recorded" in capsys.readouterr().err


def test_clear_by_prefix_removes_empty_folder(store, peer):
    assert ps.Cli(store).run(["clear", PEER[:8]]) == 0
    assert not peer.path.parent.exists()
    assert ps.Cli(store).run(["clear", PEER[:8]]) == 1


@pytest.mark.parametrize("bad", ["", "../../settings", "a/b", ".."])
def test_clear_and_init_refuse_non_ids(store, peer, tmp_path, bad):
    (tmp_path.parent / "settings.json").write_text("{}")
    assert ps.Cli(store).run(["clear", bad]) == 1
    assert peer.path.exists() and (tmp_path.parent / "settings.json").exists()
    with pytest.raises(ValueError):
        store.init(ORCH, bad)


# --- hooks -------------------------------------------------------------------

ORCH_NAME = "orchestrator"
ORCH_PID = 4242


def sessions(peer_status="busy", peer_state="working", peer_alive=True):
    rows = [{"sessionId": ORCH, "name": ORCH_NAME, "pid": ORCH_PID, "status": "busy", "state": None}]
    if peer_alive:
        rows.append({"sessionId": PEER, "name": "repo-peer", "pid": 7, "status": peer_status, "state": peer_state})
    return ps.Sessions(rows)


def hook(store, event, payload, live=None):
    payload = {"session_id": PEER, **payload}
    return ps.run_hook(ps.HookEvent(event), payload, store, live or sessions())


def declare(store, *args):
    ps.Cli(store).run(["set", *args])


def stop(store, **kw):
    return hook(store, "Stop", {"stop_hook_active": False, **kw}).refusal


def send(store, to=ORCH_NAME, event="PreToolUse", success=True):
    payload = {
        "tool_name": "SendMessage",
        "tool_input": {"to": to, "message": "x"},
        "tool_response": {"success": success},
    }
    return hook(store, event, payload)


def wake(store, prompt="go on"):
    return hook(store, "UserPromptSubmit", {"prompt": prompt})


def test_no_file_means_every_hook_allows(store, monkeypatch):
    monkeypatch.setenv(ps.OWN_ID_VAR, PEER)
    for event in ps.HookEvent:
        if event is not ps.HookEvent.SESSION_START:
            assert hook(store, event, {"tool_name": "SendMessage", "tool_input": {"to": ORCH_NAME}}) == ps.ALLOW


def test_session_start_exports_own_id(store, tmp_path, monkeypatch):
    env = tmp_path / "env"
    monkeypatch.setenv("CLAUDE_ENV_FILE", str(env))
    hook(store, "SessionStart", {})
    assert env.read_text() == f"export {ps.OWN_ID_VAR}={PEER}\n"


def test_stop_rules(store, peer):
    wake(store)  # the briefing's prompt hook can fire after init
    assert "working" in stop(store)
    assert stop(store, stop_hook_active=True) is None  # loop guard: the same refusal again
    assert "working" in stop(store)  # a fresh turn refuses again
    declare(store, "blocked", "needs review")
    assert "Message your orchestrator" in stop(store, stop_hook_active=True)  # a new refusal still fires
    declare(store, "waiting", "CI running")
    assert stop(store) is None
    declare(store, "blocked", "needs review")
    assert f"{ORCH_NAME} (session {ORCH})" in stop(store)
    send(store, event="PostToolUse")
    assert stop(store) is None


def test_redeclare_rule(store, peer):
    declare(store, "blocked", "needs review")
    send(store, event="PostToolUse")
    wake(
        store,
        f'<cross-session-message from="uds:/tmp/cc-socks/{ORCH_PID}.sock" from-name="{ORCH_NAME}">go</cross-session-message>',
    )
    assert "Re-declare" in stop(store)
    declare(store, "blocked", "needs review")  # same block: no second escalation owed...
    assert "Answer it once" in stop(store)  # ...but the orchestrator's message still needs an answer
    send(store, event="PostToolUse")
    assert stop(store) is None


def test_commit_after_wake_needs_redeclare_and_new_message(store, peer):
    declare(store, "blocked", "needs review")
    send(store, event="PostToolUse")
    wake(store)
    bash(store, "git commit -m x", "[main 1a2b3c4] x\n")
    assert "Re-declare" in stop(store)  # would otherwise stop under the stale block
    declare(store, "blocked", "needs review")  # work moved on since the last message: tell the orchestrator again
    assert "Message your orchestrator" in stop(store)


def test_message_guard(store, peer):
    assert send(store).refusal  # working: progress message refused
    assert send(store, to="another-peer").refusal is None  # peers are not the orchestrator
    declare(store, "done", "task complete")
    assert send(store).refusal is None
    assert send(store, event="PostToolUse").refusal is None
    assert peer.read().escalated
    assert send(store).refusal  # second message refused
    assert send(store, to=f"{ORCH_NAME} [abc123]").refusal  # a ref suffix still names the orchestrator


def test_reply_owed_by_uds_address_or_name(store, peer):
    declare(store, "waiting", "timer")
    wake(
        store,
        f'<cross-session-message from="uds:/tmp/cc-socks/{ORCH_PID}.sock" from-name="renamed">q?</cross-session-message>',
    )
    assert peer.read().reply_owed
    assert send(store, to=f"uds:/tmp/cc-socks/{ORCH_PID}.sock").refusal is None
    send(store, to=f"uds:/tmp/cc-socks/{ORCH_PID}.sock", event="PostToolUse")
    assert not peer.read().reply_owed
    wake(
        store,
        '<cross-session-message from="uds:/tmp/cc-socks/1.sock" from-name="someone-else">hi</cross-session-message>',
    )
    assert not peer.read().reply_owed


def test_failed_send_does_not_escalate(store, peer):
    declare(store, "blocked", "x")
    send(store, event="PostToolUse", success=False)
    assert not peer.read().escalated


def bash(store, command, stdout=""):
    return hook(
        store,
        "PostToolUse",
        {"tool_name": "Bash", "tool_input": {"command": command}, "tool_response": {"stdout": stdout}},
    )


def test_milestones_never_touch_type_or_escalation(store, peer):
    declare(store, "blocked", "x")
    result = bash(store, "git add -A && git commit -m 'feat: thing'", "[main 1a2b3c4] feat: thing\n 1 file changed\n")
    state = peer.read()
    assert (state.status.type, state.status.description, state.escalated) == (
        ps.StatusType.BLOCKED,
        "committed: feat: thing",
        False,
    )
    assert "task" in result.context
    result = bash(store, "gh pr create --fill", "https://github.com/a/b/pull/7\n")
    assert peer.read().status.description == "opened PR https://github.com/a/b/pull/7"
    assert "blocked" in result.context
    assert bash(store, "ls") == ps.ALLOW


@pytest.mark.parametrize(
    ("command", "stdout"),
    [
        ("git log --grep=commit", "[main 1a2b3c4] old\n"),  # not a commit command
        ("git config commit.gpgsign true", ""),
        ("git commit -m wip; git status", "nothing to commit, working tree clean\n"),  # no commit happened
        ("git commit -m x && peer state blocked 'chunk 3 awaiting review'", "[main 1a2b3c4] x\n"),
        ("gh pr create --fill; echo", "error: no commits\n"),  # failed PR
    ],
)
def test_milestone_needs_a_real_commit_or_pr(store, peer, command, stdout):
    declare(store, "blocked", "chunk 3 awaiting review")
    assert bash(store, command, stdout) == ps.ALLOW
    assert peer.read().status.description == "chunk 3 awaiting review"


def test_orchestrator_digest(store, peer):
    def digest(**kw):
        return ps.run_hook(
            ps.HookEvent.USER_PROMPT_SUBMIT, {"session_id": ORCH, "prompt": "hi"}, store, sessions(**kw)
        ).context

    assert digest() is None  # working and busy: healthy
    assert "idle while declared working" in digest(peer_status="idle")
    assert "permission prompt" in digest(peer_state="blocked")
    declare(store, "blocked", "needs review", "--task", "chunk 3")
    line = digest()
    assert line.splitlines()[1].startswith(f"repo-peer {PEER[:8]}: blocked: needs review [chunk 3] · 0m")
    assert "has not messaged you" in line
    assert "gone" in digest(peer_alive=False)
    declare(store, "waiting", "CI running")
    assert digest() is None
    state = peer.read()
    state.updated_at = "2000-01-01T00:00:00+00:00"
    peer.write(state)
    assert "stale" in digest()


def test_output_contract():
    assert ps.HookResult("no").output(ps.HookEvent.STOP) == {"decision": "block", "reason": "no"}
    deny = ps.HookResult("no").output(ps.HookEvent.PRE_TOOL_USE)["hookSpecificOutput"]
    assert (deny["permissionDecision"], deny["permissionDecisionReason"]) == ("deny", "no")
    ctx = ps.HookResult(context="c").output(ps.HookEvent.USER_PROMPT_SUBMIT)["hookSpecificOutput"]
    assert ctx == {"hookEventName": "UserPromptSubmit", "additionalContext": "c"}
    assert ps.ALLOW.output(ps.HookEvent.STOP) is None


def test_failed_listing_fails_open(store, peer, monkeypatch):
    failed = subprocess.CompletedProcess([], 1, "", "boom")
    monkeypatch.setattr(ps.subprocess, "run", lambda *a, **k: failed)
    with pytest.raises(RuntimeError):
        ps.run_hook(ps.HookEvent.USER_PROMPT_SUBMIT, {"session_id": ORCH, "prompt": "hi"}, store, ps.Sessions())


def test_hook_cli_fails_open(store, capsys):
    ps.Cli(store).hook(ps.HookEvent.STOP, "not json")
    out = capsys.readouterr()
    assert out.out == "" and "peer-state hook Stop" in out.err
