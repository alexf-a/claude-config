---
name: resume-peers
description: Bring Alex's Claude Code sessions back after a reboot, crash or closed window. Starts every background peer that isn't done, lists the foreground sessions (orchestrators and others Alex runs in a terminal) for Alex to choose from, and writes one VS Code task that opens the chosen ones in terminal tabs. Use when the user types /resume-peers or asks to resume, restart or bring back their peers, orchestrators or sessions.
---

# Resume peers

`peer resume` does the work and leaves out sessions that are done or still running. `peer --help` is the reference.

1. Run `peer resume`. It starts the background peers and lists the foreground sessions.
2. Tell Alex which background peers started and which failed, with the reason. Don't work around a failure.
3. List the foreground sessions in the chat, numbered: name, folder, state, last update, unfinished peers. If there are none, say so and stop. Otherwise ask which ones to resume, then **stop and wait for the answer**. Don't use `AskUserQuestion`: it takes four options at most.
4. Run `peer resume --tabs <id> <id>...` with the IDs of the ones Alex chose, and only those.
5. Tell Alex to run it once, in the VS Code window that should hold the tabs: Cmd+Shift+P > **Tasks: Run Task** > **Resume Peers**.

If Alex says a listed session is finished, delete its record with `peer state clear <id>`, so it isn't offered again.
