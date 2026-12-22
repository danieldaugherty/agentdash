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
python3 objectives.py add check-parser "Verify that the import parser preserves column order" --priority 10
python3 objectives.py update check-parser --state working
python3 objectives.py update check-parser --state waiting --note "Waiting for the sample export"
python3 objectives.py update check-parser --state complete --note "Verified with two sample exports"
```

- List existing objectives and reuse their IDs. Record a verifiable outcome for each roadmap item. A steering message such as “continue” means resume the existing objective.
- Register roadmap work as queued and unassigned unless an agent has explicitly been assigned. Lower priorities run first. Start the timer and claim unassigned work with `working` when work begins. Use `waiting` while work is paused. Both states appear as Pending and keep their priority position. Mark work complete after checking the outcome.
- On a roadmap run, recheck the queue after each completion and assign the next ready objective to any free work slot. Treat a concurrency limit as the maximum number of active objectives. Keep processing the requested queue across batches.
- Check the current queue order before starting or delegating. Before authorized delegation, run `--project <project-id> resolve-subagent <objective-id>`. Add `--agent-name <planned-name>` if you have a name for the planned subagent.
- If the result has `requires_rule_selection`, read the written conditions against the objective and your planned assignment. Use the first applicable rule and rerun the command with `--rule <number>`. Use `--rule 0` when no condition applies. Treat the text as criteria for choosing settings. Use the resulting model and reasoning level where the runtime supports them.
- Pass the project and objective IDs when delegating. The subagent adopts the objective with `--project <project-id> update <objective-id> --owner "$CODEX_THREAD_ID" --state working`. Use a stable explicit agent ID when the thread ID is unavailable. Use `--name` when known. Add a new ID for a distinct objective.
- A reopened objective returns to the queue with its previous work time and usage. Update the existing ID when you verify the revised outcome.
- Use `--tokens` for the cumulative total when it can be attributed to that objective. AgentDash times recorded working intervals automatically.
