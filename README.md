# AgentDash

AgentDash is a local dashboard for work tracked by Codex agents. A project holds a shared roadmap of objectives, including work assigned to subagents. Agents manage the roadmap with `$agentdash` or the objectives CLI. The dashboard shows queue order, status, assigned models, work time, and available token counts. The bundled `$persevere` skill helps an agent keep working until its task is verified or requires outside help.

![AgentDash overview showing objective priorities, statuses, agent activity, and token usage](docs/agentdash-overview.png)

## Quickstart

You’ll need Git, Python 3.10 or newer, and a browser. Use Codex to run the bundled skills.

```sh
git clone https://github.com/danieldaugherty/agentdash.git
cd agentdash
./install.sh
python3 server.py
```

Leave the server running and open [AgentDash](http://127.0.0.1:8765/).

### Trust the Codex hooks

Open a new Codex thread in any folder. Enter `/hooks` and mark all AgentDash and Persevere hooks as **Trusted**. The installer registers them in your user-wide Codex settings. [Codex hook trust](https://developers.openai.com/codex/hooks#review-and-trust-hooks)

| Skill | Hooks | Purpose |
| --- | --- | --- |
| AgentDash | `PostToolUse`, `Stop`, `SubagentStop` | Deliver pause requests after tool calls and give agents a chance to checkpoint before their turn ends. |
| Persevere | `Stop`, `SubagentStop` | Require a fresh stop review on tasks that activate Persevere. |
| Persevere | `UserPromptSubmit`, `SubagentStart`, `Interrupt` | Clear any unused stop review when a prompt starts, a subagent starts, or the user interrupts a thread. |

## Use AgentDash

Open Codex in the workspace you want to track and send a prompt such as this.

> $agentdash Add the upcoming work from our roadmap to AgentDash. Create one queued objective per concrete deliverable, preserve execution order, and reuse existing objectives.

The agent can list projects, select one, or create a named project. The first objective can create the default project automatically. The default name comes from the Git repository directory, or the current directory outside Git. Standard Git worktrees share the repository’s default project. Project selection is per Codex thread, or per local workspace when running the CLI outside Codex.

Select the project in the dashboard to see its objectives and queue order.

When an agent or subagent hits a blocker it cannot resolve, the skill tells it to record the reason and what would let work resume on the objective. It then moves to the next ready objective. You can review and edit the reason in the dashboard.

## Use Persevere

Start a task in Codex with a prompt such as this.

> $persevere Work on the objective roadmap.

The skill asks the agent to review each proposed stop against the requested outcome. The review helper takes a stopping justification and a list of outstanding requirements. It returns **complete** when all requirements are accounted for, **blocked** when every remaining requirement needs outside help, or **continue** when the agent can still make progress. The agent is responsible for verifying its report against the actual work.

For a roadmap, Persevere keeps up to six independent objectives in flight when parallel delegation is authorized and available. Each completion frees a slot for the next ready objective. The run continues through the requested queue, subject to dependencies and any lower limits. For an entire AgentDash project roadmap, the review can check the live queue before allowing a stop.

The [Persevere skill](.agents/skills/persevere/SKILL.md) describes the JSON review format and what to do with each result.

## Installation details

The installer links `agentdash` and `persevere` into `~/.agents/skills` and registers both skills' hooks in your user-wide hook file, normally `~/.codex/hooks.json`. If you installed an earlier version, rerun `./install.sh` to register the hooks. Keep the AgentDash folder in place while using the links. If a skill name is taken by a different directory or link, the installer reports the conflict. [Codex skill locations](https://developers.openai.com/codex/skills#where-codex-loads-local-skills)

To use another port, run `python3 server.py --port 8766` and open [port 8766](http://127.0.0.1:8766/). The server listens on loopback.

## Use the dashboard

The **Overview** combines primary and subagent objectives for the selected project. Filter by status, search by objective or agent, or open a row for details. In **Agents**, **Working now** lists running agents and subagents with links to their active objectives. When a subagent supports an objective in the same Codex turn, its row can show the parent objective as supporting work.

| Status | Meaning |
| --- | --- |
| **Queued** | Waiting for its turn. New objectives start unassigned unless an owner is specified. |
| **Pending** | The objective is `working` or `waiting` and keeps its place in priority order. |
| **Blocked** | Work requires a blocker to be resolved. The saved reason is visible in the list and task details. |
| **Complete** | The agent marked the objective finished. Assignment, work time, and usage remain available. |

- Lower priorities appear first, with creation order breaking ties. Drag a queued objective by its rank handle to change its place among queued objectives. **Move earlier** and **Move later** in task details provide the same control.
- In the objective list's **Priority** column, choose `crit`, `high`, `med`, or `low`. Changes save immediately. Choose **No label** to clear it. The numeric priority controls execution order.
- Use **Assigned model** and **Reasoning level** in task details to override routing for that objective. The reasoning menu follows the selected model. Choose **Use routing** to inherit project settings for either field. The activity panel shows the latest model reported by Codex.
- The objective list labels model overrides, default routes, and the latest agent turn. Task details also show older model entries where available.
- Use **Reopen objective** on a completed item to send it to the end of the queue and preserve its assignment, work time, and token total.
- Use **Mark blocked** in task details and enter a reason. The timer stops and the objective keeps its priority. Use **Edit reason** to update the blocker or **Unblock objective** to return the objective to the queue.
- Use **Pause objective** in task details or **Pause project work** beside the project picker. Both block new claims for the affected work. With trusted AgentDash hooks, Codex delivers **Pause requested** after a supported tool call or as the assigned agent prepares to end its turn. Commands already running can finish. The timer stops when the agent saves a checkpoint. Resuming makes the work eligible at its existing priority. Objectives paused individually stay on hold when you resume the project.
- The **Runtime** column shows accumulated objective work time and updates while the objective is `working`. Agent turn time and latest-turn tokens come from Codex where available. Objective tokens are shown in task details and the token summary.

### Configure subagent routing

Open **Routing** and select a project. Choose the primary agent’s model and reasoning level in Codex.

The model pickers show models from the local Codex catalog. Choose **Custom model…** to enter a model ID yourself. For known models, the reasoning menu shows the supported levels.

Set a default subagent model and reasoning level. Add rules with conditions written in plain language, for example “The objective requires a cross-module refactor and coordination with other agents.” The agent evaluates the rules in order and applies the first one that fits. Blank rule settings inherit project defaults. An objective’s explicit **Assigned model** takes precedence.

The AgentDash skill reads the conditions before delegating. To inspect them, run `python3 objectives.py --project PROJECT resolve-subagent OBJECTIVE`. Add `--rule N` to see the effective settings for rule `N`, or use `--rule 0` for the defaults.

## Objectives CLI

For direct CLI use, run `objectives.py` from the workspace you’re tracking. Use the full path to the script when working outside the AgentDash folder so the default project name comes from your working directory.

```sh
python3 objectives.py project list
python3 objectives.py project create "Release readiness"
python3 objectives.py project use release-readiness
python3 objectives.py --project release-readiness add verify-import "Verify the CSV import with a sample export" --priority 10 --priority-label high
python3 objectives.py --project release-readiness list
python3 objectives.py --project release-readiness update verify-import --state working
python3 objectives.py --project release-readiness update verify-import --state blocked --blocked-reason "Need the sample export from the user"
python3 objectives.py --project release-readiness update verify-import --state queued
python3 objectives.py --project release-readiness update verify-import --state working
python3 objectives.py --project release-readiness update verify-import --state complete --note "Verified with two sample exports"
```

Use the project ID returned by `project create` or displayed by `project list`. Pass `--project` before a command to target a project without changing the current selection. Run `python3 objectives.py --help` or `python3 objectives.py update --help` for all options.

Use `update OBJECTIVE_ID --priority-label high` to set a label or `update OBJECTIVE_ID --priority-label ""` to clear it.

Each objective has a stable ID within its project. When delegating, give the subagent the project and objective IDs so it can update the same row. The subagent can claim it with `update OBJECTIVE_ID --owner "$CODEX_THREAD_ID" --state working` and the shared project selected. The CLI also accepts an explicit `--owner` outside Codex. Use `--name` for the agent’s display name and `--tokens` for the measured cumulative token count attributable to that objective.

Agents can check for pause requests in the `pause` field from `list`. After reaching a safe stopping point, the assigned agent can run `python3 objectives.py --project PROJECT checkpoint OBJECTIVE --note "Saved progress and the next step"` to acknowledge the pause and record progress for resuming.

## Storage and configuration

| Setting | Default | Purpose |
| --- | --- | --- |
| `AGENTDASH_DB` | `~/.agentdash/objectives.sqlite` | Projects, objective state, and project selections. Use the same path for the CLI and dashboard to share data. |
| `CODEX_HOME` | `~/.codex` | Codex data read for optional agent and turn telemetry. |
| `PERSEVERE_DB` | `~/.local/state/persevere/reviews.sqlite` | Persevere activation and review decisions. Use the same path in the skill and hooks if you override it. |

The objective CLI and Persevere helper run independently of the dashboard server. An older AgentDash store migrates its boards on first access. Boards with a recorded workspace join that workspace’s project. Boards without workspace metadata become their own projects. Existing objective state and metrics carry over.

To remove the user-wide installation, delete the AgentDash and Persevere entries from your user hook file and remove the two symlinks in `~/.agents/skills` after confirming they point at the AgentDash folder. The databases are stored separately.

## Project files

| Path | Purpose |
| --- | --- |
| [install.sh](install.sh) | Installs the bundled skills and registers their user-wide Codex hooks. |
| [objectives.py](objectives.py) | Project and objective CLI, SQLite storage, and migrations. |
| [routing.py](routing.py) | Subagent defaults, conditional rules, and effective model resolution. |
| [server.py](server.py) | Local HTTP server, dashboard read and edit endpoints, and Codex telemetry adapter. |
| [web/](web/) | Dashboard HTML, CSS, and JavaScript. |
| [AgentDash skill](.agents/skills/agentdash/SKILL.md) | Workflow for tracking roadmaps and delegating objectives. |
| [Persevere skill](.agents/skills/persevere/SKILL.md) | Stop review instructions and helper. |
| [Pause hook](.agents/skills/agentdash/scripts/pause_hook.py) | Delivers pause requests to assigned Codex agents at tool and stop boundaries. |
| [Hook installer](.agents/skills/persevere/scripts/install_hooks.py) | Registers the Codex hooks used by AgentDash and Persevere. |
