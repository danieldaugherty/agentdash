# AgentDash

AgentDash is a local dashboard for work tracked by Codex agents. A project holds a shared roadmap of objectives, including work assigned to subagents. Agents manage the roadmap with `$agentdash` or the objectives CLI. The dashboard shows queue order, status, assigned models, work time, and available token counts. The bundled `$persevere` skill helps an agent keep working until its task is verified or requires outside help.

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

Open a new Codex thread in any folder. Enter `/hooks` and mark all five Persevere hooks as **Trusted**. The installer registers them in your user-wide Codex settings. [Codex hook trust](https://developers.openai.com/codex/hooks#review-and-trust-hooks)

`$agentdash` tracks work through the objectives CLI. These hooks support automatic stop reviews for tasks that activate `$persevere`.

| Hook | What Persevere uses it for |
| --- | --- |
| `UserPromptSubmit` | Clears any unused review when the user sends a new prompt. |
| `Stop` | Requires a fresh review before the main agent can stop. |
| `SubagentStart` | Clears any unused review for the subagent when it starts. |
| `SubagentStop` | Requires a fresh review before an active Persevere subagent can stop. |
| `Interrupt` | Clears any unused review when the user interrupts the thread. |

## Use AgentDash

Open Codex in the workspace you want to track and send a prompt such as this.

> $agentdash Add the upcoming work from our roadmap to AgentDash. Create one queued objective per concrete deliverable, preserve execution order, and reuse existing objectives.

The agent can list projects, select one, or create a named project. The first objective can create the default project automatically. The default name comes from the Git repository directory, or the current directory outside Git. Standard Git worktrees share the repository’s default project. Project selection is per Codex thread, or per local workspace when running the CLI outside Codex.

Select the project in the dashboard to see its objectives and queue order.

## Use Persevere

Start a task in Codex with a prompt such as this.

> $persevere Work on the objective roadmap.

The skill asks the agent to review each proposed stop against the requested outcome. The review helper takes a stopping justification and a list of outstanding requirements. It returns **complete** when all requirements are accounted for, **blocked** when every remaining requirement needs outside help, or **continue** when the agent can still make progress. The agent is responsible for verifying its report against the actual work.

For a roadmap, Persevere keeps up to six independent objectives in flight when parallel delegation is authorized and available. Each completion frees a slot for the next ready objective. The run continues through the requested queue, subject to dependencies and any lower limits. For an entire AgentDash project roadmap, the review can check the live queue before allowing a stop.

The [Persevere skill](.agents/skills/persevere/SKILL.md) describes the JSON review format and what to do with each result.

## Installation details

The installer links `agentdash` and `persevere` into `~/.agents/skills` and adds Persevere to your user-wide hook file, normally `~/.codex/hooks.json`. If you installed an earlier version, rerun `./install.sh` to register the hooks. Keep the AgentDash folder in place while using the links. If a skill name is taken by a different directory or link, the installer reports the conflict. [Codex skill locations](https://developers.openai.com/codex/skills#where-codex-loads-local-skills)

To use another port, run `python3 server.py --port 8766` and open [port 8766](http://127.0.0.1:8766/). The server listens on loopback.

## Use the dashboard

The **Overview** combines primary and subagent objectives for the selected project. Filter by status, search by objective or agent, or open a row for details. The **Agents** view shows assignments, models, and latest recorded turn activity.

| Status | Meaning |
| --- | --- |
| **Queued** | Waiting for its turn. Lower priorities go first, with creation order breaking ties. |
| **Pending** | The objective is `working` or `waiting`. **Now** marks work with an active objective timer. |
| **Complete** | The agent marked the objective finished. Assignment, work time, and usage remain available. |

- Drag a queued objective by its rank handle to change its place in the queue. **Move earlier** and **Move later** in task details provide the same control without dragging.
- Use **Assigned model** in task details to record the model for the next execution. The agent applies that choice when the runtime supports it. The agent’s model in the activity panel comes from Codex telemetry.
- Use **Reopen objective** on a completed item to send it to the end of the queue and preserve its assignment, work time, and token total.
- Objective time accumulates while the objective is `working`. Agent turn time and latest-turn tokens come from Codex where available. The token summary totals reported objective counts.

## Objectives CLI

For direct CLI use, run `objectives.py` from the workspace you’re tracking. Use the full path to the script when working outside the AgentDash folder so the default project name comes from your working directory.

```sh
python3 objectives.py project list
python3 objectives.py project create "Release readiness"
python3 objectives.py project use release-readiness
python3 objectives.py --project release-readiness add verify-import "Verify the CSV import with a sample export" --priority 10
python3 objectives.py --project release-readiness list
python3 objectives.py --project release-readiness update verify-import --state working
python3 objectives.py --project release-readiness update verify-import --state waiting --note "Waiting for the sample export"
python3 objectives.py --project release-readiness update verify-import --state complete --note "Verified with two sample exports"
```

Use the project ID returned by `project create` or displayed by `project list`. Pass `--project` before a command to target a project without changing the current selection. Run `python3 objectives.py --help` or `python3 objectives.py update --help` for all options.

Each objective has a stable ID within its project. When delegating, give the subagent the project and objective IDs so it can update the same row. The subagent can claim it with `update OBJECTIVE_ID --owner "$CODEX_THREAD_ID" --state working` and the shared project selected. The CLI also accepts an explicit `--owner` outside Codex. Use `--name` for the agent’s display name and `--tokens` for the measured cumulative token count attributable to that objective.

## Storage and configuration

| Setting | Default | Purpose |
| --- | --- | --- |
| `AGENTDASH_DB` | `~/.agentdash/objectives.sqlite` | Projects, objective state, and project selections. Use the same path for the CLI and dashboard to share data. |
| `CODEX_HOME` | `~/.codex` | Codex data read for optional agent and turn telemetry. |
| `PERSEVERE_DB` | `~/.local/state/persevere/reviews.sqlite` | Persevere activation and review decisions. Use the same path in the skill and hooks if you override it. |

The objective CLI and Persevere helper run independently of the dashboard server. An older AgentDash store migrates its boards on first access. Boards with a recorded workspace join that workspace’s project. Boards without workspace metadata become their own projects. Existing objective state and metrics carry over.

To remove the user-wide installation, delete the Persevere entries from your user hook file and remove the two symlinks in `~/.agents/skills` after confirming they point at the AgentDash folder. The databases are stored separately.

## Project files

| Path | Purpose |
| --- | --- |
| [install.sh](install.sh) | Installs the bundled skills and registers the user-wide Persevere hooks. |
| [objectives.py](objectives.py) | Project and objective CLI, SQLite storage, and migrations. |
| [server.py](server.py) | Local HTTP server, dashboard read and edit endpoints, and Codex telemetry adapter. |
| [web/](web/) | Dashboard HTML, CSS, and JavaScript. |
| [AgentDash skill](.agents/skills/agentdash/SKILL.md) | Workflow for tracking roadmaps and delegating objectives. |
| [Persevere skill](.agents/skills/persevere/SKILL.md) | Stop review instructions and helper. |
| [Hook installer](.agents/skills/persevere/scripts/install_hooks.py) | Registers the Codex lifecycle hooks used by Persevere. |
