"""Tests for peer-state. Run: uv run --with pytest pytest ~/.claude/bin/test_peer_state.py"""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

_loader = importlib.machinery.SourceFileLoader("peer_state", str(Path(__file__).with_name("peer-state")))
ps = importlib.util.module_from_spec(importlib.util.spec_from_loader("peer_state", _loader))
_loader.exec_module(ps)

ORCH = "0rch0000-0000-0000-0000-000000000000"
PEER = "peer0000-0000-0000-0000-000000000000"
COPY = "c0py0000-0000-0000-0000-000000000000"
NAME = "repo-peer"
FORE = "f0re0000-0000-0000-0000-000000000000"
FORE_NAME = "My Orchestrator"  # a foreground name is free text


def identity(**kw):
    return ps.Identity(**{"name": NAME, "directory": "/w/repo.worktrees/peer", "branch": "peer", **kw})


def listing(*foreground):
    """The live sessions, all of them interactive."""
    rows = [{"sessionId": i, "name": FORE_NAME, "pid": 9, "kind": "interactive", "cwd": "/w"} for i in foreground]
    return ps.Sessions(rows)


@pytest.fixture
def store(tmp_path):
    return ps.StateStore(tmp_path)


@pytest.fixture
def peer(store, monkeypatch):
    """An orchestrated peer whose session PEER has claimed its record."""
    monkeypatch.setenv(ps.OWN_ID_VAR, PEER)
    file = store.init(identity(), ORCH)
    start(store)
    return file


def start(store, session=PEER, source="startup", title=NAME, live=None):
    return hook(store, "SessionStart", {"session_id": session, "source": source, "session_title": title}, live)


def test_unknown_type_refused(peer):
    with pytest.raises(SystemExit):
        ps.Cli(ps.StateStore(peer.path.parent.parent)).run(["set", "finished", "x"])
    text = peer.path.read_text().replace('"working"', '"finished"')
    with pytest.raises(ValueError):
        ps.PeerState.from_json(text)


def test_init_round_trip_and_layout(store, peer):
    assert (peer.orchestrator_id, peer.name, peer.path.parent.name) == (ORCH, NAME, ORCH)
    state = peer.read()
    assert (state.status.type, state.session_id, state.peer) == (ps.StatusType.WORKING, PEER, identity())
    assert json.loads(peer.path.read_text())["status"] == {"type": "working", "description": "starting"}
    assert store.own(PEER) == peer and store.named(NAME) == peer and store.peers_of(ORCH) == [peer]
    assert store.own("nobody") is None and store.own("") is None


def test_init_refuses_a_taken_name(store, peer):
    with pytest.raises(FileExistsError):
        store.init(identity(directory="/elsewhere"))  # under another folder too
    assert ps.Cli(store).run(["init", NAME, "--dir", "/x"]) == 1


def test_write_leaves_no_temp_files(peer):
    peer.write(peer.read())
    assert [p.name for p in peer.path.parent.iterdir()] == [f"{NAME}.json"]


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


def test_set_works_for_a_solo_peer(store, monkeypatch):
    store.init(identity())
    start(store)
    monkeypatch.setenv(ps.OWN_ID_VAR, PEER)
    assert ps.Cli(store).run(["set", "done", "x"]) == 0
    assert store.own(PEER).read().status.type is ps.StatusType.DONE


def test_set_records_a_foreground_session_but_no_untracked_background_one(store, monkeypatch, capsys):
    monkeypatch.setenv(ps.OWN_ID_VAR, FORE)
    assert ps.Cli(store, listing(FORE)).run(["set", "done", "shipped"]) == 0
    file = store.own(FORE)
    state = file.read()
    assert (file.orchestrator_id, file.name, state.status.type) == ("", FORE, ps.StatusType.DONE)
    assert (state.peer.name, state.peer.directory, state.peer.kind) == (FORE_NAME, "/w", ps.SessionKind.FOREGROUND)
    monkeypatch.setenv(ps.OWN_ID_VAR, COPY)
    for live in (listing(FORE), ps.Sessions([{"sessionId": COPY, "name": NAME, "kind": "background", "cwd": "/w"}])):
        assert ps.Cli(store, live).run(["set", "done", "x"]) == 0
        assert "not recorded" in capsys.readouterr().err
    assert store.own(COPY) is None


@pytest.mark.parametrize("key", [NAME, PEER[:8], PEER])
def test_clear_by_name_or_session_removes_empty_folder(store, peer, key):
    assert ps.Cli(store).run(["clear", key]) == 0
    assert not peer.path.parent.exists()
    assert ps.Cli(store).run(["clear", key]) == 1


@pytest.mark.parametrize("bad", ["", "../../settings", "a/b", "..", "*", ".hidden"])
def test_clear_and_init_refuse_bad_names(store, peer, tmp_path, bad):
    (tmp_path.parent / "settings.json").write_text("{}")
    assert ps.Cli(store).run(["clear", bad]) == 1
    assert peer.path.exists() and (tmp_path.parent / "settings.json").exists()
    with pytest.raises(ValueError):
        store.init(identity(name=bad))
    with pytest.raises(ValueError):
        store.init(identity(name="ok"), orchestrator_id=bad or "../x")


# --- hooks -------------------------------------------------------------------

ORCH_NAME = "orchestrator"
ORCH_PID = 4242


def sessions(peer_status="busy", peer_state="working", peer_alive=True, copy_alive=False):
    rows = [{"sessionId": ORCH, "name": ORCH_NAME, "pid": ORCH_PID, "status": "busy", "state": None}]
    if peer_alive:
        rows.append({"sessionId": PEER, "name": NAME, "pid": 7, "status": peer_status, "state": peer_state})
    if copy_alive:
        rows.append({"sessionId": COPY, "name": NAME, "pid": 8, "status": "busy", "state": None})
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


def test_first_start_claims_the_record_and_tells_the_peer_who_it_is(store):
    store.init(identity(reviewer="orchestrator", approval=ps.ApprovalMode.AGENT), ORCH)
    context = start(store).context
    assert store.own(PEER).read().session_id == PEER
    assert f'peer session "{NAME}"' in context and "Worktree: /w/repo.worktrees/peer" in context
    assert f'"{ORCH_NAME}" (session {ORCH}; SendMessage takes the name)' in context and "Agent Approval" in context
    assert "reviewing agent, where your approval mode uses one, is your orchestrator" in context
    assert start(store, source="compact").context == context  # told again after compaction


def test_name_from_the_listing_when_the_payload_has_no_title(store):
    store.init(identity(), ORCH)
    start(store, title="")
    assert store.own(PEER) is not None


@pytest.mark.parametrize(
    ("reviewer", "orch", "expected"),
    [
        ("advisor", ORCH, "the advisor"),
        ("orchestrator", ORCH, "your orchestrator"),
        ("repo-reviewer", "", 'the session named "repo-reviewer"'),
    ],
)
def test_identity_reviewer(store, reviewer, orch, expected):
    store.init(identity(reviewer=reviewer), orch)
    assert f"is {expected}" in start(store).context


def test_no_worktree_and_solo_identity(store):
    store.init(identity(branch="", directory="/w/repo"))
    context = start(store).context
    assert "no worktree: you work in /w/repo" in context and "Change no tracked files" in context
    assert "no orchestrator: report in your own session" in context and "peer state done" in context


def test_solo_peer_skips_the_orchestrator_rules(store):
    store.init(identity())
    start(store)
    assert stop(store) is None
    assert send(store).refusal is None


def test_copy_of_a_running_peer_stays_untracked(store, peer):
    result = start(store, session=COPY, source="fork", live=sessions(copy_alive=True))
    assert "you are a copy" in result.context and PEER in result.context
    assert store.own(PEER) == peer and store.own(COPY) is None


@pytest.mark.parametrize("source", ["fork", "clear"])
def test_new_session_takes_over_once_the_old_one_is_gone(store, peer, source):
    declare(store, "blocked", "needs review")
    send(store, event="PostToolUse")
    result = start(store, session=COPY, source=source, live=sessions(peer_alive=False, copy_alive=True))
    assert f'peer session "{NAME}"' in result.context
    assert store.own(PEER) is None and store.own(COPY) == peer
    state = peer.read()
    assert (state.status.description, state.escalated, state.redeclare_owed) == ("needs review", True, True)


def test_clear_takes_over_even_while_the_old_id_is_listed(store, peer):
    start(store, session=COPY, source="clear", live=sessions(copy_alive=True))
    assert store.own(COPY) == peer


def test_copy_message_names_the_copy(store, peer):
    assert (
        f"claude stop {COPY[:8]}" in start(store, session=COPY, source="fork", live=sessions(copy_alive=True)).context
    )


def test_identity_survives_a_failed_listing(store, peer, monkeypatch):
    failed = subprocess.CompletedProcess([], 1, "", "boom")
    monkeypatch.setattr(ps.subprocess, "run", lambda *a, **k: failed)
    payload = {"session_id": PEER, "source": "compact", "session_title": NAME}
    context = ps.run_hook(ps.HookEvent.SESSION_START, payload, store, ps.Sessions()).context
    assert f'peer session "{NAME}"' in context and f"Your orchestrator is session {ORCH}" in context


def test_no_records_means_no_listing(store, monkeypatch):
    monkeypatch.setattr(ps.subprocess, "run", lambda *a, **k: pytest.fail("listed sessions"))
    assert start(store, title="", live=ps.Sessions()) == ps.ALLOW


def test_unrelated_session_claims_nothing(store, peer):
    assert start(store, session=COPY, title="something-else").context is None
    assert store.own(COPY) is None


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
    assert f'"{ORCH_NAME}" (session {ORCH}; SendMessage takes the name)' in stop(store)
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
    assert "2 live sessions share its name" in digest(copy_alive=True)
    assert "idle while declared working" in digest(peer_status="idle")
    assert "permission prompt" in digest(peer_state="blocked")
    declare(store, "blocked", "needs review", "--task", "chunk 3")
    line = digest()
    assert line.splitlines()[1].startswith(f"{NAME} {PEER[:8]}: blocked: needs review [chunk 3] · 0m")
    assert "has not messaged you" in line
    assert "gone" in digest(peer_alive=False)
    declare(store, "waiting", "CI running")
    assert digest() is None
    state = peer.read()
    state.updated_at = "2000-01-01T00:00:00+00:00"
    peer.write(state)
    assert "stale" in digest()


def test_digest_shows_a_peer_that_never_started(store):
    store.init(identity(), ORCH)
    context = ps.run_hook(ps.HookEvent.USER_PROMPT_SUBMIT, {"session_id": ORCH}, store, sessions(peer_alive=False))
    assert f"{NAME} -: working: starting" in context.context and "never started" in context.context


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
    result = ps.run_hook(ps.HookEvent.USER_PROMPT_SUBMIT, {"session_id": ORCH, "prompt": "hi"}, store, ps.Sessions())
    assert result == ps.ALLOW  # no peer reported gone


def test_hook_cli_fails_open(store, capsys):
    ps.Cli(store).hook(ps.HookEvent.STOP, "not json")
    out = capsys.readouterr()
    assert out.out == "" and "peer-state hook Stop" in out.err


def test_change_approval_and_reviewer(store, peer, capsys):
    cli = ps.Cli(store, sessions())
    assert cli.run(["approval", "agent"]) == 0
    assert cli.run(["reviewer", NAME[:4]]) == 1  # a prefix of a name is not a session
    assert cli.run(["reviewer", PEER[:8]]) == 0  # an ID prefix resolves to the session's name
    assert (peer.read().peer.approval, peer.read().peer.reviewer) == (ps.ApprovalMode.AGENT, NAME)
    assert cli.run(["reviewer", "orchestrator"]) == 0
    assert "Agent Approval" in start(store, source="compact").context
    with pytest.raises(SystemExit):
        cli.run(["approval", "nobody"])


def test_solo_peer_cannot_name_an_orchestrator_reviewer(store, monkeypatch):
    store.init(identity())
    start(store)
    monkeypatch.setenv(ps.OWN_ID_VAR, PEER)
    assert ps.Cli(store, sessions()).run(["reviewer", "orchestrator"]) == 1
    assert ps.Cli(store, sessions()).run(["approval", "alex"]) == 0


def test_change_outside_a_peer_fails(store, monkeypatch):
    monkeypatch.setenv(ps.OWN_ID_VAR, "nobody")
    assert ps.Cli(store, sessions()).run(["approval", "alex"]) == 1


def test_peer_commands_fall_back_to_claude_codes_own_session_id(store, peer, monkeypatch):
    monkeypatch.delenv(ps.OWN_ID_VAR)
    monkeypatch.setenv(ps.CODE_ID_VAR, PEER)
    declare(store, "done", "shipped")
    assert peer.read().status.type is ps.StatusType.DONE


@pytest.fixture
def repo(tmp_path):
    """A git repo (main checkout) and a linked worktree on branch feat/x."""
    main, linked = tmp_path / "repo", tmp_path / "repo.worktrees" / "feat-x"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(main)]
    main.mkdir()
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    subprocess.run([*git, "worktree", "add", "-q", "-b", "feat/x", str(linked)], check=True)
    return main, linked


def adopt(store, *args, cwd="/w", name=NAME, copy=False):
    rows = [{"sessionId": ORCH, "name": ORCH_NAME, "pid": ORCH_PID, "cwd": "/o"}]
    rows.append({"sessionId": PEER, "name": name, "pid": 7, "cwd": str(cwd)})
    if copy:
        rows.append({"sessionId": COPY, "name": name, "pid": 8, "cwd": str(cwd)})
    return ps.Cli(store, ps.Sessions(rows)).run(["adopt", *args])


def test_adopt_records_a_running_peer_claimed_at_once(store, repo):
    _, linked = repo
    assert adopt(store, NAME, "--orchestrator", ORCH_NAME, "--approval", "agent", cwd=linked) == 0
    file = store.own(PEER)
    state = file.read()
    assert (file.orchestrator_id, state.peer.branch, state.peer.directory) == (ORCH, "feat/x", str(linked))
    assert (state.peer.approval, state.peer.reviewer) == (ps.ApprovalMode.AGENT, ps.Reviewer.ADVISOR)
    assert "Your state says working" in stop(store)  # the hooks apply before its next start
    assert f'peer session "{NAME}"' in start(store).context and store.own(PEER) == file


def test_adopt_main_checkout_or_solo(store, repo):
    main, _ = repo
    assert adopt(store, PEER[:8], cwd=main) == 0
    file = store.own(PEER)
    assert (file.orchestrator_id, file.read().peer.branch) == ("", "")


@pytest.mark.parametrize(
    ("args", "kw"),
    [
        ((NAME,), {"copy": True}),  # a running original and its copy share the name
        (("nobody",), {}),
        (("has spaces",), {"name": "has spaces"}),  # not a name peer gives, so a resumed copy could never claim it
        ((NAME, "--orchestrator", "nobody"), {}),
        ((NAME, "--orchestrator", PEER[:8]), {}),  # a peer adopting itself names its orchestrator
        ((NAME, "--reviewer", "orchestrator"), {}),  # a solo peer has no orchestrator to review
    ],
)
def test_adopt_refuses(store, args, kw):
    assert adopt(store, *args, **kw) == 1
    assert store.all() == []


def test_adopt_by_id_picks_one_of_two_copies_and_refuses_a_taken_name(store):
    assert adopt(store, COPY[:8], copy=True) == 0
    assert store.own(COPY) is not None
    assert adopt(store, PEER[:8], copy=True) == 1


# --- foreground sessions and resume ------------------------------------------


@pytest.fixture
def foreground(store):
    """An orchestrator in a terminal, recorded because it started a peer."""
    cli = ps.Cli(store, listing(FORE))
    assert cli.run(["init", NAME, "--dir", "/w", "--orchestrator", FORE]) == 0
    return store.own(FORE)


@pytest.fixture
def claude(monkeypatch):
    """Records the `claude` calls of a resume; `claude.code` is their exit code."""

    class Fake:
        code = 0

        def __call__(self, command, **kw):
            self.calls.append((command, kw))
            return subprocess.CompletedProcess(command, self.code, "", "boom")

    fake = Fake()
    fake.calls = []
    monkeypatch.setattr(ps.subprocess, "run", fake)
    return fake


def test_starting_a_peer_records_its_foreground_orchestrator(store, foreground):
    assert foreground.read().status == ps.Status(ps.StatusType.WORKING, f"orchestrating {NAME}")
    assert [f.name for f in store.peers_of(FORE)] == [NAME]
    context = start(store, session=FORE, source="resume", title=FORE_NAME).context
    assert f'foreground session "{FORE_NAME}"' in context and "Change no tracked files" not in context
    assert stop(store, session_id=FORE) is None


def test_a_done_orchestrator_is_working_again_once_it_starts_a_peer(store, foreground):
    state = foreground.read()
    state.declare(ps.StatusType.DONE, "x", None)
    foreground.write(state)
    ps.Cli(store, listing(FORE)).run(["init", "other", "--dir", "/w", "--orchestrator", FORE])
    assert foreground.read().status.type is ps.StatusType.WORKING


@pytest.mark.parametrize("kind", list(ps.SessionKind))
def test_a_prompt_reopens_a_done_session_without_an_orchestrator(store, kind):
    file = store.init(identity(kind=kind), session_id=PEER)
    state = file.read()
    state.declare(ps.StatusType.DONE, "x", None)
    file.write(state)
    wake(store)
    assert file.read().status.type is ps.StatusType.WORKING


def test_a_prompt_leaves_an_orchestrated_peer_done(store, peer):
    declare(store, "done", "x")
    wake(store)
    assert peer.read().status.type is ps.StatusType.DONE  # the Stop hook makes it re-declare


def test_adopt_records_the_kind_and_refuses_a_session_with_a_record(store):
    cli = ps.Cli(store, listing(FORE))
    assert cli.run(["adopt", FORE_NAME]) == 0  # spaces are fine: the record is keyed by the session ID
    assert store.own(FORE).read().peer.kind is ps.SessionKind.FOREGROUND
    assert cli.run(["adopt", FORE_NAME]) == 1
    assert len(store.all()) == 1


def test_a_record_without_a_kind_is_a_background_peer(peer):
    data = json.loads(peer.path.read_text())
    del data["peer"]["kind"]
    peer.path.write_text(json.dumps(data))
    assert peer.read().peer.kind is ps.SessionKind.BACKGROUND


def background(store, name, session, directory, type_="working"):
    file = store.init(identity(name=name, directory=str(directory)), FORE, session)
    state = file.read()
    state.declare(ps.StatusType(type_), "x", None)
    file.write(state)


def test_resume_starts_only_stopped_unfinished_background_peers(
    store, foreground, claude, tmp_path, capsys, monkeypatch
):
    monkeypatch.setenv(ps.OWN_ID_VAR, "caller")
    background(store, "stopped", "s1", tmp_path, "blocked")
    background(store, "finished", "s2", tmp_path, "done")
    background(store, "running", "s3", tmp_path)
    background(store, "homeless", "s4", tmp_path / "gone")
    live = ps.Sessions([{"sessionId": "s1"}, {"sessionId": "s3", "pid": 5}])  # listed without a process: not running
    assert ps.Cli(store, live).run(["resume"]) == 1  # one failed
    [(command, kw)] = claude.calls
    assert command[1:4] == ["--bg", "--resume", "s1"] and kw["cwd"] == str(tmp_path)
    assert ps.OWN_ID_VAR not in kw["env"] and "PATH" in kw["env"]
    out = capsys.readouterr().out
    assert "stopped [s1]: started" in out and "homeless [s4]: FAILED: its folder is gone" in out
    assert f"{NAME} []: FAILED: never started" in out  # the fixture's peer has no session yet
    assert "finished [" not in out and "running [" not in out
    assert f"- {FORE_NAME} [{FORE[:8]}]" in out and "unfinished peers: homeless" in out


def test_resume_reports_a_failed_start(store, claude, tmp_path, capsys):
    background(store, "stopped", "s1", tmp_path)
    claude.code = 1
    assert ps.Cli(store, ps.Sessions([])).run(["resume"]) == 1
    assert "FAILED: boom" in capsys.readouterr().out


def test_resume_starts_nothing_when_the_listing_fails(store, claude, tmp_path, capsys):
    background(store, "stopped", "s1", tmp_path)
    claude.code = 1  # the listing goes through the same call
    assert ps.Cli(store, ps.Sessions()).run(["resume"]) == 1
    assert "nothing resumed" in capsys.readouterr().err
    assert [c[1:] for c, _ in claude.calls] == [["agents", "--json"]]


def test_running_and_done_foreground_sessions_are_not_offered(store, foreground, claude, capsys):
    ps.Cli(store, listing(FORE)).run(["resume"])
    assert "can resume: 0" in capsys.readouterr().out
    state = foreground.read()
    state.declare(ps.StatusType.DONE, "x", None)
    foreground.write(state)
    ps.Cli(store, ps.Sessions([])).run(["resume"])
    assert "can resume: 0" in capsys.readouterr().out


def test_tabs_write_one_task_and_keep_the_others(store, foreground, tmp_path, monkeypatch):
    path = tmp_path / "User" / "tasks.json"
    monkeypatch.setattr(ps, "VSCODE_TASKS", path)
    cli = ps.Cli(store, ps.Sessions([]))
    assert cli.run(["resume", "--tabs", FORE[:8]]) == 0
    data = json.loads(path.read_text())
    data["tasks"].insert(0, {"label": "mine", "type": "shell", "command": "true"})
    data["inputs"] = []
    path.write_text(json.dumps(data))
    assert cli.run(["resume", "--tabs", FORE_NAME, FORE]) == 0  # the same session twice: one tab
    data = json.loads(path.read_text())
    mine, child, parent = data["tasks"]
    assert mine["label"] == "mine" and data["inputs"] == []
    assert parent["label"] == "Resume Peers" and parent["dependsOn"] == [child["label"]]
    assert child["args"] == ["--resume", FORE] and child["options"] == {"cwd": "/w"} and child["hide"]


@pytest.mark.parametrize(("key", "text"), [("nobody", "{}"), (FORE, "{} // a comment")])
def test_tabs_refuse_an_unknown_session_or_a_file_with_comments(store, foreground, tmp_path, monkeypatch, key, text):
    path = tmp_path / "tasks.json"
    path.write_text(text)
    monkeypatch.setattr(ps, "VSCODE_TASKS", path)
    assert ps.Cli(store, ps.Sessions([])).run(["resume", "--tabs", key]) == 1
    assert path.read_text() == text


# --- context files -----------------------------------------------------------


@pytest.fixture
def principles(tmp_path):
    path = tmp_path / "principles.md"
    path.write_text("Eliminate friction.\n")
    return path


def context(store, *args, caller=PEER):
    """`peer context` run by a session, or by a plain shell when `caller` is empty."""
    with pytest.MonkeyPatch.context() as m:
        m.setenv(ps.OWN_ID_VAR, caller)
        m.delenv(ps.CODE_ID_VAR, raising=False)
        return ps.Cli(store, listing(FORE)).run(["context", *map(str, args)])


def test_context_add_show_clear(store, peer, principles, tmp_path, monkeypatch, capsys):
    other = tmp_path / "other.md"
    other.write_text("x")
    monkeypatch.chdir(tmp_path)
    before = peer.read()
    assert context(store, "add", "principles.md") == 0
    assert context(store, "add", other, principles) == 0  # no duplicate; order kept
    before.context = [str(principles), str(other)]
    assert peer.read() == before  # nothing else in the record changed
    capsys.readouterr()
    assert context(store, "show") == 0
    assert capsys.readouterr().out == f"{NAME}: 2 context file(s)\n- {principles}\n- {other}\n"
    assert context(store, "clear") == 0
    assert peer.read().context == []


def test_context_add_records_a_foreground_session(store, principles):
    assert context(store, "show", caller=FORE) == 1 and store.all() == []
    assert context(store, "add", principles, caller=FORE) == 0
    assert store.own(FORE).read().context == [str(principles)]
    given = start(store, session=FORE, source="compact", title=FORE_NAME).context
    assert f'foreground session "{FORE_NAME}"' in given and "Eliminate friction." in given
    assert context(store, "add", principles, caller="") == 1  # a plain shell must name a peer


def test_context_peer_is_for_its_orchestrator_or_a_plain_shell(store, peer, principles, capsys):
    sibling = store.init(identity(name="sibling"), ORCH, COPY)
    both = ("--peer", NAME, "--peer", COPY[:8])
    assert context(store, "add", principles, *both, caller=ORCH) == 0
    assert peer.read().context == sibling.read().context == [str(principles)]
    assert context(store, "clear", "--peer", NAME, "sibling", caller="") == 0
    assert peer.read().context == sibling.read().context == []
    assert context(store, "add", principles, "--peer", NAME) == 0  # itself
    for action in (["add", principles], ["clear"], ["show"]):
        assert context(store, *action, *both) == 1  # its own list is not changed either
        assert "only sibling's orchestrator" in capsys.readouterr().err
    assert (peer.read().context, sibling.read().context) == ([str(principles)], [])
    assert context(store, "show", "--peer", "nobody", caller="") == 1


def test_context_add_refuses_what_is_not_a_readable_text_file(store, peer, principles, tmp_path):
    (tmp_path / "binary").write_bytes(b"\xff\xfe\x00")
    os.mkfifo(tmp_path / "pipe")
    for bad in ("missing", "binary", "pipe", "."):
        assert context(store, "add", principles, tmp_path / bad) == 1
    assert peer.read().context == []


def test_context_cap_covers_all_files_and_labels(store, peer, tmp_path, capsys):
    a, b = tmp_path / "a", tmp_path / "b"
    room = ps.ContextFiles([str(a), str(b)]).room
    a.write_text("a" * (room - 10))
    b.write_text("b" * 11)
    assert context(store, "add", a) == 0
    assert context(store, "add", b) == 1
    assert "too large" in capsys.readouterr().err and peer.read().context == [str(a)]
    b.write_text("b" * 10)
    assert context(store, "add", b) == 0
    text = ps.ContextFiles(peer.read().context).text()
    assert "warning" not in text and len(text) <= ps.ContextFiles.CAP


@pytest.mark.parametrize("source", ["startup", "resume", "compact", "clear"])
def test_hook_gives_the_current_text_after_the_unchanged_identity(store, peer, principles, source):
    plain = start(store, source=source).context
    context(store, "add", principles)
    principles.write_text("Win on UX.")
    given = start(store, source=source).context
    assert given == f"{plain}\n{ps.ContextFiles.INTRO}\n--- {principles} ---\nWin on UX."


def test_hook_warns_about_missing_and_oversized_files(store, peer, tmp_path):
    files = [tmp_path / name for name in ("gone", "grown", "starved", "binary")]
    for file in files:
        file.write_text("small")
    assert context(store, "add", *files) == 0
    files[0].unlink()
    files[1].write_text("g" * 50_000)
    files[3].write_bytes(b"\xff")
    given = start(store).context
    assert f'peer session "{NAME}"' in given
    assert f"{files[0]} is missing" in given and f"{files[3]} is missing or not readable" in given
    assert f"{files[1]} is cut off here" in given and f"{files[2]} is cut off here" in given
    assert len(given) < 10_000 and len(ps.ContextFiles(peer.read().context).text()) <= ps.ContextFiles.CAP


def test_a_record_without_context_files_loads_and_is_told_the_same(store, peer):
    told = start(store).context
    data = json.loads(peer.path.read_text())
    del data["context"]
    peer.path.write_text(json.dumps(data))
    assert peer.read().context == [] and start(store).context == told
    assert ps.ContextFiles.INTRO not in told


def test_init_refuses_a_bad_context_file_before_writing_a_record(store, tmp_path):
    assert ps.Cli(store).run(["init", NAME, "--dir", "/w", f"--context={tmp_path / 'missing'}"]) == 1
    assert store.all() == []


# --- models table ------------------------------------------------------------

CONFIG = Path(__file__).parents[1]


def models_table():
    lines = (CONFIG / "rules/pstack-models.md").read_text().splitlines()
    rows = (line.strip("|").split("|") for line in lines if line.startswith("|"))
    return {task.strip(): (model.strip(), effort.strip()) for task, model, effort in rows}


def test_settings_match_the_table():
    settings = json.loads((CONFIG / "settings.json").read_text())

    def pinned(model):
        return settings["env"].get(f"ANTHROPIC_DEFAULT_{model.upper()}_MODEL", model)

    model, effort = models_table()["main session (orchestrator or solo)"]
    assert pinned(settings["model"]) == pinned(model)
    assert settings["modelSettings"][pinned(model)]["effortLevel"] == effort
    assert pinned(settings["advisorModel"]) == pinned(models_table()["advisor"][0])


@pytest.mark.parametrize(
    ("worktree", "flags", "role"),
    [
        (True, [], "implementing peer"),
        (True, ["--plan"], "planning peer"),
        (False, [], "research peer"),
        (False, ["--plan"], "planning peer"),
        (True, ["--model", "haiku", "--effort", "low"], "implementing peer"),
    ],
)
def test_peer_start_takes_model_effort_and_context(tmp_path, worktree, flags, role):
    real_home = Path.home()
    stubs, repo_dir, argv = tmp_path / "stubs", tmp_path / "repo", tmp_path / "argv"
    stubs.mkdir()
    for name, body in (("claude", f'printf "%s\\n" "$@" > "{argv}"'), ("code", "true")):
        (stubs / name).write_text(f"#!/bin/sh\n{body}\n")
        (stubs / name).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")} | {
        "HOME": str(tmp_path),  # keeps records and ~/.claude.json out of the real home
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", str(real_home / ".cache/uv")),
        "UV_PYTHON_INSTALL_DIR": os.environ.get("UV_PYTHON_INSTALL_DIR", str(real_home / ".local/share/uv/python")),
    }
    subprocess.run(["git", "init", "-q", str(repo_dir)], check=True, env=env)
    git = ["git", "-C", str(repo_dir), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "i"], check=True, env=env)
    target = ["x"] if worktree else ["--no-worktree", "x"]
    for name in ("a.md", "b c.md"):
        (repo_dir / name).write_text("x")
    command = [str(CONFIG / "bin/peer"), *target, "brief", *flags, "--context", "a.md", "--context", "b c.md"]
    subprocess.run(command, cwd=repo_dir, check=True, env=env, capture_output=True)
    args = argv.read_text().splitlines()
    model, effort = models_table()[role]
    given = dict(zip(flags[::2], flags[1::2])) if "--model" in flags else {}
    for flag, default in (("--model", model), ("--effort", effort)):  # claude takes the last one
        values = [args[i + 1] for i, a in enumerate(args) if a == flag]
        assert values == [default] + ([given[flag]] if flag in given else [])
    assert "--plan" not in args and not any("context" in a or ".md" in a for a in args)
    [record] = ps.StateStore(tmp_path / ".claude/peer-state").all()
    assert record.read().context == [str(repo_dir.resolve() / name) for name in ("a.md", "b c.md")]
    assert ("--disallowedTools" in args) == worktree


@pytest.fixture
def ended(monkeypatch):
    """The delayed commands `close` started."""
    calls = []
    monkeypatch.setattr(ps.subprocess, "Popen", lambda cmd, **_: calls.append(cmd[4:]))
    monkeypatch.setattr(ps, "claude_path", lambda: "claude")
    return calls


def test_close_ends_a_foreground_session_only_once_done(store, monkeypatch, ended):
    monkeypatch.setenv(ps.OWN_ID_VAR, FORE)
    cli = ps.Cli(store, listing(FORE))
    assert cli.run(["close"]) == 1  # no record
    cli.run(["set", "working", "x"])
    assert cli.run(["close"]) == 1
    assert ended == []
    cli.run(["set", "done", "x"])
    assert cli.run(["close"]) == 0
    assert ended == [["kill", "-TERM", "9"]]


def test_close_stops_an_orchestrated_peer_only_once_it_told_its_orchestrator(store, peer, ended):
    cli = ps.Cli(store, ps.Sessions([{"sessionId": PEER, "id": "peer0000", "pid": 9, "kind": "background"}]))
    cli.run(["set", "done", "x"])
    assert cli.run(["close"]) == 1
    assert ended == []
    state = peer.read()
    state.escalated = True
    peer.write(state)
    assert cli.run(["close"]) == 0
    assert ended == [["claude", "stop", "peer0000"]]
