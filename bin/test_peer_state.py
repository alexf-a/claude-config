"""Tests for peer-state. Run: uv run --with pytest pytest ~/.claude/bin/test_peer_state.py"""

import importlib.machinery
import importlib.util
import json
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
