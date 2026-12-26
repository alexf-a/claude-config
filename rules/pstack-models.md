# Models and effort per task

The one table of which Claude model and effort each task uses. `opus` and `sonnet` are Agent tool aliases; `settings.json` (`env`) pins the version each one runs, and sets the model and effort of the main session. pstack reads its roles from this table: a role's row is its "line". `/setup-pstack` overwrites this file, so restore the first two rows after running it.

# defaults: 3
# budget: large (xhigh)

| Task / role | Model | Effort |
|---|---|---|
| verify skill (end of a phase or task) | sonnet | xhigh |
| adversarial review (the review agent) | opus | high |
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
