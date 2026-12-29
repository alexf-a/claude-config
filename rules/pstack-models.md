# Models and effort per task

The one table of which Claude model and effort each task uses, except agents with a definition file in `~/.claude/agents/`, which set their own there: give them no row here and set neither on the call. `opus` and `sonnet` are model aliases; `settings.json` (`env`) pins the version each one runs. `peer` reads its three rows by name. Claude Code reads the main session and advisor only from `settings.json`, so change those two in both places (`bin/test_peer_state.py` checks they match). pstack reads its roles from this table: a role's row is its "line".

# defaults: 3
# budget: large (xhigh)

| Task / role | Model | Effort |
|---|---|---|
| main session (orchestrator or solo) | opus | high |
| advisor | opus | - |
| planning peer | opus | xhigh |
| implementing peer | sonnet | high |
| research peer | opus | xhigh |
| verify skill (end of a phase or task) | sonnet | xhigh |
| adversarial review (the review agent) | opus | xhigh |
| feature, refactoring | opus | xhigh |
| bug-fix | opus | xhigh |
| perf-issue | opus | xhigh |
| hillclimb | opus | xhigh |
| judgment and prose | opus | xhigh |
| arena runners | opus, inherit-parent | high |
| arena cross-judge pool | opus, inherit-parent | high |
| swarm workers | opus | high |
| interrogate reviewers | opus, inherit-parent | high |

- `inherit-parent` or `auto`: the role runs on the parent chat model (omit `model` and spawn `generalPurpose`). Each entry in a panel list counts toward its fan-out.
- A role with no row keeps its skill's default.
- Never use `fable`, as a default or in any role, unless Alex asks for it in the chat. Drop a skill default that names it and use the role's other models.
