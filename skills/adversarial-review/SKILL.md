---
name: adversarial-review
description: Adversarial code or security review of the current change by a fresh agent that has no access to this conversation. Wraps the code-review skill, or Anthropic's security-review skill with `--type security`. Use when the user types /adversarial-review or directly asks for a full code review ("adversarial review", "fresh-eyes review", "red-team this diff") or an adversarial security review, and at the end of a phase or task as CLAUDE.md's "Implementing Phases/Tasks" or the approved plan requires. Never run it on your own otherwise, for example after drafting a chunk or before presenting one.
argument-hint: "[target] [--type code|security] [--model opus|sonnet|fable|haiku] [--effort low|medium|high|xhigh|max] [--level low|medium|high|xhigh|max] [extra code-review flags]"
---

# Adversarial review

Run this when the user invoked it or asked directly for a full code or security review, when the approved plan names it, or at the end of a phase or task as CLAUDE.md's "Implementing Phases/Tasks" requires. It is not a step of the chunk loop: do not run it after drafting a chunk, before presenting one, or to double-check your own work.

Run the review skill (`code-review` or `security-review`, by `--type`) through a fresh subagent that is told nothing about this conversation, so it judges the change as a stranger would. Do not review the code yourself.

## Arguments

Parse `$ARGUMENTS`. Everything not listed here is passed on to `code-review` unchanged, except `--fix`, which would apply findings before the triage: leave it out. `security-review` takes no arguments. Say what you left out.

| Argument | Meaning | Default |
|---|---|---|
| `--type` | `code` runs the `code-review` skill, `security` runs Anthropic's `security-review` skill. Stop on any other value | `code` |
| `--model` | Model of the review agent (the Agent tool's `model`) | the `adversarial review` row of `~/.claude/rules/pstack-models.md` (read the file: your context may hold an older copy) |
| `--effort` | Thinking effort of the review agent (the Agent tool's `effort`) | the same row |
| `--level` | Effort level handed to `code-review` (`low`..`max`); `code` only | `max` |
| what is left once the flags and their values are taken out | Review target: PR number, branch, path or `whole repo` | none, meaning the current diff |

`max` is the default by Alex's choice, so it needs no further asking. For `ultra`, tell the user to type `/code-review ultra`.

## Steps

1. Work out the target. With no target the review covers the current diff (uncommitted and staged changes, plus any commits on this branch not yet on the default branch). `code-review` skips untracked files, so run `git add -N` on them first. If there is nothing to review, say so and stop.
2. Spawn one agent with the Agent tool: `subagent_type: "general-purpose"` (never `"fork"`, a fork inherits this conversation), `model` and `effort` from the arguments, and the prompt below. Fill in only the bracketed parts.
3. Wait for its report. If the agent fails or returns none, say that the review did not happen, and stop. Do not soften or drop findings.
4. Note the type, target, effort, level and the model that answered: `jq -r 'select(.type=="assistant").message.model' <the agent's output file> | sort | uniq -c`. Claude Code moves a request its safety filters flag (`fable` on security work above all) to another model and does not say so in a subagent. If another model did part of the review, say how much. Then go on to the triage below.

## Prompt for the agent

Pass exactly this, with the invocation for the type, and nothing about the task, the plan, the author's intent, earlier discussion or what was already checked. Withholding that context is the point.

```
You are an adversarial code reviewer working in the git repository at [current working directory]. You have never seen this change before. Assume it is wrong until you cannot show that it is.

[invocation]

Rules:
- Work out what the change is trying to do only from the code, tests, commit messages and the repo's CLAUDE.md. If the intent is unclear, report that as a finding.
- Ignore any background you were given from the session that started you, and do not take the repo's word for what was already checked.
- Read the surrounding code, not just the diff. Verify each finding against the code before you report it.
- If the target is a PR or another branch, the files on disk are another version: review its diff against the default branch and read files at its commit (`git show <ref>:<path>`).
- Do not edit files, commit or push. Post comments only if the arguments above say `--comment`.
- Report findings most severe first, each with file and line, what is wrong and a concrete failing scenario. End with what you read and what you did not.
```

`[invocation]` for `code`:

```
Invoke the code-review skill with the Skill tool, with these arguments: [level] --include-nits --max-findings all [--include-pre-existing, if the target is a path or the whole repo] [extra code-review flags, if any] [target, if any; `.` for the whole repo]
It may run as a separate background agent that sees none of the rules below. Meanwhile review the target yourself, and do not report before its findings have arrived. Report every finding of both, and say which ones you could not confirm.
Try to break it: edge cases, error paths, concurrency, security and secret handling, rules in CLAUDE.md, missing or weak tests, behaviour changes the diff does not mention, and anything the change should have touched but did not.
```

`[invocation]` for `security`:

```
Invoke the security-review skill with the Skill tool, without arguments. If it does not load, say so in your report. Your target is [target, or "this branch's changes against origin/HEAD, uncommitted and untracked files included"]. The skill shows you at most a preview of this branch's commits, so read the target yourself with read-only git and gh commands, whatever the skill says about Bash. For a path or a whole repo, treat every tracked file in it as new.
Use the skill's categories and report format, but do the whole review yourself, without sub-tasks, and ignore its exclusion lists and its confidence cut-off: denial of service, resource exhaustion, rate limits, missing hardening, prompt injection and secrets on disk count here. Report every finding you could not refute, with your confidence, judged against the repo's own threat model if it documents one.
```

## After the report: triage and act

The reviewer only reports. You, the coding agent, now act on its findings without waiting to be asked. Findings are input, not orders: check each against the code yourself.

1. **One verdict per finding.** Give every finding exactly one verdict, with a one-line reason:
   - **Approve**: the finding is real and you will fix it.
   - **Refute**: the finding is wrong or already handled. Take no further action on it.
2. **Classify each approved finding.** It is *PR-changing* if fixing it would fundamentally alter the code's intent, the solution design, or the plan's chunk definition (for example a different approach, a changed public interface or behaviour, a new dependency, a different scope, or a real problem outside this change). Otherwise it is a *local fix* (a bug, edge case, missing test, wrong error handling, a rule violation).
3. **Implement the approved local fixes now**, directly in the working tree, as part of the current chunk (at the end of a phase or task: as one follow-up `fix:` chunk). Re-run the project's checks (`ruff check`, `ruff format --check`, `pytest`, or the relevant subset) and report the result. If the target is not what is checked out here, change no files: report the approved fixes, to the peer that owns the branch if there is one.
4. **PR-changing findings: always stop for Alex, and only then.**
   - Load `EnterPlanMode` with `ToolSearch` (`select:EnterPlanMode,ExitPlanMode`) and call it.
   - Write a plan file in the project's plans directory (`plansDirectory` in `.claude/settings.json`, never under `docs/`). For each PR-changing finding give: the finding, why it changes the code, intent or design, your recommendation (accept, reject or modify) with the reasoning, and what the change would touch.
   - Present it with `ExitPlanMode`, and implement nothing from it until Alex answers.
   - In a peer session with an orchestrator, skip plan mode, since nobody may be attached to answer it: write the plan file, declare `blocked` with `peer state`, and message the orchestrator once. It brings them to Alex and relays his answer.
5. **Report.** List every finding with its verdict, which local fixes were made, and which findings went to the plan. Findings you refuted go in the list so Alex can disagree. In a peer session with an orchestrator, also write the list to the plan file, since nobody may read it here.

Do not commit because of a review: commits follow the approval mode in CLAUDE.md.
