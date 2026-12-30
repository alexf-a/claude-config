---
name: done
description: Mark this Claude Code session's state as done, so /resume-peers no longer brings it back, and close the session.
argument-hint: "[what is done]"
disable-model-invocation: true
allowed-tools: Bash(peer state done *), Bash(peer close)
---

# Done

Alex is declaring this session finished. Record it and close the session; don't start, finish or check any other work first.

1. Run `peer state done "<description>"` as the whole command, with nothing chained to it, so it needs no permission prompt. The description is `$ARGUMENTS`, or, when that is empty, one short line you write on what this session finished. Escape it for the shell.
2. The command prints nothing when it worked. If it says the session has no record, the state was not saved, although it exits 0: tell Alex so and stop, without closing.
3. If you have an orchestrator, message it once with `SendMessage` that you are done, as the multi-peer workflow requires.
4. Work out from what you already know which work is left open (uncommitted changes, a running job, an unanswered question), for step 5. If a background job or subagent of this session is still running, closing would kill it: leave the session open. Otherwise run `peer close` as the whole command. The session ends a few seconds later, so make no tool call after it and go straight to step 5. If it refuses, tell Alex why.
5. Confirm in one line, with the description. Name any open work in one more line, and leave it alone. If you left the session open, say so and why.
