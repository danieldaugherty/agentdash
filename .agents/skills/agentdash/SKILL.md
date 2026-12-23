---
name: agentdash
description: Manage shared AgentDash projects, roadmap objectives, execution order, and agent assignments. Use when asked to track work in AgentDash or when joining an AgentDash-tracked project.
---

# Track projects and objectives in AgentDash

Use the `objectives.py` CLI three directory levels above this skill folder. Resolve the skill link if it was installed in another workspace. Run the CLI by absolute path from the workspace you want to track so default naming uses that workspace.

Run `project list` to see projects, the current selection, and the default name. Use `project use <project-id>` to select an existing project for this agent. If no existing project matches, use `project create` for the Git project or current directory name, or `project create "<name>"` for a separately named project. For a single command, pass `--project <project-id>` before the command.

```sh
python3 objectives.py project list
python3 objectives.py project create
python3 objectives.py list
python3 objectives.py add check-parser "Verify that the import parser preserves column order" --priority 10 --priority-label high
python3 objectives.py update check-parser --state working
python3 objectives.py update check-parser --state blocked --blocked-reason "Need the sample export from the user"
python3 objectives.py update check-parser --state queued
python3 objectives.py update check-parser --state working
python3 objectives.py update check-parser --state complete --note "Verified with two sample exports"
```

- List existing objectives and reuse their IDs. Record a verifiable outcome for each roadmap item. A steering message such as “continue” means resume the existing objective.
- Register roadmap work as queued and unassigned unless an agent has explicitly been assigned. Lower priorities run first. Start the timer and claim unassigned work with `working` when work begins. Mark work complete after checking the outcome.
- Use `--priority-label` with `add` or `update` for `crit`, `high`, `med`, or `low` when the user or roadmap supplies a priority label. Clear it with `--priority-label ""`. The numeric priority and queue order determine what runs next.
- When an objective requires input, access, or another action you cannot supply, update it immediately with `--project <project-id> update <objective-id> --state blocked --blocked-reason "<what prevents progress and what would let it resume>"`. Include `--note` for saved progress or verification results. Do this before reporting the blocker or moving on. Subagents update their assigned objective and tell their parent the saved reason. Requeue the objective once the blocker clears.
- On a roadmap run, recheck the queue after each completion or blocker and assign the next ready objective to any free work slot. Treat a concurrency limit as the maximum number of active objectives. Keep processing the requested queue across batches.
- Check the `pause` field from `list` before starting or delegating an objective, and at safe boundaries between tool calls or batches. A value of `objective` or `project` is a user pause. If coordinating delegated work, relay the request to the affected agents so they can each checkpoint their assigned objective.
- The installed AgentDash Codex hooks deliver pending pause requests to the objective's assigned agent after supported tool calls and before the turn ends. When you receive a request, use the checkpoint workflow below. Claim each objective with your Codex thread ID so the request reaches your agent or subagent.
- On a pause request, finish the current safe step and leave the workspace in a resumable state. Save the changed file or artifact paths, verification results, and the exact next step with `--project <project-id> checkpoint <objective-id> --note "<progress and next step>"`. Include cumulative `--tokens` if available. The checkpoint stops the work timer and preserves the objective's priority. If the current step already finished and verified the whole objective, mark it complete. If the pause was lifted during the checkpoint, reread the objective before continuing.
- Leave paused objectives on hold. Continue with other ready objectives within the user's requested scope. When a checkpointed objective is resumed, read its saved progress before claiming it again.
- Check the current queue order before starting or delegating. Before authorized delegation, run `--project <project-id> resolve-subagent <objective-id>`. Add `--agent-name <planned-name>` if you have a name for the planned subagent.
- If the result has `requires_rule_selection`, read the written conditions against the objective and your planned assignment. Use the first applicable rule and rerun the command with `--rule <number>`. Use `--rule 0` when no condition applies. Treat the text as criteria for choosing settings. Use the resulting model and reasoning level where the runtime supports them.
- Pass the project and objective IDs when delegating. Put `AgentDash project: <project-id>` and `AgentDash objective: <objective-id>` on separate lines in the brief so the dashboard can show the link before the subagent claims it. The subagent adopts the objective with `--project <project-id> update <objective-id> --owner "$CODEX_THREAD_ID" --state working`. Use a stable explicit agent ID when the thread ID is unavailable. Use `--name` when known. Add a new ID for a distinct objective.
- A reopened objective returns to the queue with its previous work time and usage. Update the existing ID when you verify the revised outcome.
- Use `--tokens` for the cumulative total when it can be attributed to that objective. AgentDash times recorded working intervals automatically.
