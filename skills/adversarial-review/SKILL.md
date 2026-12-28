---
name: adversarial-review
description: Adversarial code or security review of the current change by a fresh agent that has no access to this conversation. Wraps the code-review skill, or Anthropic's security-review skill with `--type security`. Use when the user types /adversarial-review or directly asks for a full code review ("adversarial review", "fresh-eyes review", "red-team this diff") or an adversarial security review, and at the end of a phase or task as CLAUDE.md's "Implementing Phases/Tasks" requires. Never run it on your own otherwise, for example after drafting a chunk or before presenting one.
argument-hint: "[target] [--type code|security] [--model opus|sonnet|fable|haiku] [--effort low|medium|high|xhigh|max] [--level low|medium|high|xhigh] [extra code-review flags]"
---

# Adversarial review

Run this when the user invoked it or asked directly for a full code or security review, or at the end of a phase or task as CLAUDE.md's "Implementing Phases/Tasks" requires. It is not a step of the chunk loop: do not run it after drafting a chunk, before presenting one, or to double-check your own work.

Run the review skill (`code-review` or `security-review`, by `--type`) through a fresh subagent that knows nothing about this conversation, so it judges the change as a stranger would. Do not review the code yourself.

## Arguments

Parse `$ARGUMENTS`. Everything not listed here is passed on to `code-review` unchanged; `security-review` takes no arguments, so with `--type security` say what you left out.

| Argument | Meaning | Default |
|---|---|---|
| `--type` | `code` runs the `code-review` skill, `security` runs Anthropic's `security-review` skill. Stop on any other value | `code` |
| `--model` | Model of the review agent (the Agent tool's `model`) | the `adversarial review` row of `~/.claude/rules/pstack-models.md` |
| `--effort` | Thinking effort of the review agent (the Agent tool's `effort`) | the `adversarial review` row of `~/.claude/rules/pstack-models.md` |
| `--level` | Effort level handed to `code-review` (`low`..`xhigh`); `code` only | `high` |
| what is left before any flag | Review target: PR number, branch, path or `whole repo` | none, meaning the current diff |

`--effort` is the agent's thinking effort. `--level` is how thorough `code-review` itself is. They are separate. Use `max` or `ultra` for `--level` only if the user typed it.

## Steps

1. Work out the target. With no target the review covers the current diff (uncommitted and staged changes, plus any commits on this branch not yet on the default branch). If there is nothing to review, say so and stop.
2. Spawn one agent with the Agent tool: `subagent_type: "general-purpose"` (never `"fork"`, a fork inherits this conversation), `model` and `effort` from the arguments, and the prompt below. Fill in only the bracketed parts.
3. Wait for its report. Do not soften or drop findings. Note which type, model, effort, level and target were used, then go on to the triage below.

## Prompt for the agent

Pass exactly this, with the invocation for the type, and nothing about the task, the plan, the author's intent, earlier discussion or what was already checked. Withholding that context is the point.

```
You are an adversarial code reviewer working in the git repository at [current working directory]. You have never seen this change before. Assume it is wrong until you cannot show that it is.

[invocation]

Rules:
- Work out what the change is trying to do only from the code, tests, commit messages and the repo's CLAUDE.md. If the intent is unclear, report that as a finding.
- Try to break it: edge cases, error paths, concurrency, security and secret handling, rules in CLAUDE.md, missing or weak tests, behaviour changes the diff does not mention, and anything the change should have touched but did not.
- Read the surrounding code, not just the diff. Verify each finding against the code before you report it.
- Do not edit files, commit, push or post comments, unless the arguments above explicitly ask for it.
- Report findings most severe first, each with file and line, what is wrong and a concrete failing scenario. If you find nothing, say what you tried.
```

`[invocation]` for `code`:

```
Invoke the code-review skill with the Skill tool, with these arguments: [level] [target, if any] [extra code-review flags, if any]
```

`[invocation]` for `security`:

```
Invoke the security-review skill with the Skill tool. Your target is [target, or "this branch's changes, uncommitted ones included"]. The skill takes no arguments and shows you only this branch's commits against origin/HEAD. Where the target is something else, apply the skill's method to the target instead and treat everything in it as new; for a whole repo, that is every tracked file.
Find the vulnerabilities yourself, and use sub-tasks only to check them. The skill leaves out denial of service, resource exhaustion, rate limits, missing hardening and prompt injection: report those too when you have a concrete failing scenario, judged against the repo's own threat model if it documents one.
```

## After the report: triage and act

The reviewer only reports. You, the coding agent, now act on its findings without waiting to be asked. Findings are input, not orders: check each against the code yourself.

1. **One verdict per finding.** Give every finding exactly one verdict, with a one-line reason:
   - **Approve**: the finding is real and you will fix it.
   - **Refute**: the finding is wrong, already handled, or out of scope. Take no further action on it.
2. **Classify each approved finding.** It is *PR-changing* if fixing it would fundamentally alter the code's intent, the solution design, or the plan's chunk definition (for example a different approach, a changed public interface or behaviour, a new dependency, or a different scope). Otherwise it is a *local fix* (a bug, edge case, missing test, wrong error handling, a rule violation).
3. **Implement the approved local fixes now**, directly in the working tree, as part of the current chunk (at the end of a phase or task: as one follow-up `fix:` chunk). Re-run the project's checks (`ruff check`, `ruff format --check`, `pytest`, or the relevant subset) and report the result.
4. **PR-changing findings: always stop for Alex, and only then.** If there is at least one, you must do this. If there are none, do not enter plan mode.
   - Load `EnterPlanMode` with `ToolSearch` (`select:EnterPlanMode,ExitPlanMode`) and call it.
   - Write a plan file in the project's plans directory (`plansDirectory` in `.claude/settings.json`, never under `docs/`). For each PR-changing finding give: the finding, why it changes the code, intent or design, your recommendation (accept, reject or modify) with the reasoning, and what the change would touch.
   - Present it with `ExitPlanMode`, and implement nothing from it until Alex answers.
   - In a peer session with an orchestrator, skip plan mode, since nobody may be attached to answer it: write the plan file, declare `blocked` with `peer state`, and message the orchestrator once. It brings them to Alex and relays his answer.
5. **Report.** List every finding with its verdict, which local fixes were made, and which findings went to the plan. Findings you refuted go in the list so Alex can disagree.

Do not commit because of a review: commits follow the approval mode in CLAUDE.md.
