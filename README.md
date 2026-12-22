# AgentDash

AgentDash is a local dashboard for work tracked by Codex agents. A project holds a shared roadmap of objectives, including work assigned to subagents. Agents manage the roadmap with `$agentdash` or the objectives CLI. The dashboard shows queue order, status, assigned models, work time, and available token counts. The bundled `$persevere` skill helps an agent keep working until its task is verified or requires outside help.

## Quickstart

You’ll need Git, Python 3.10 or newer, and a browser. The terminal steps work without Codex.

1. **Clone the project and enter the checkout.** If you already cloned it, open a terminal in the AgentDash folder and skip to step 2.

   ```sh
   git clone https://github.com/danieldaugherty/agentdash.git
   cd agentdash
   ```

2. **Install the Codex skills.** Run this from the checkout. Codex can then find `$agentdash` and `$persevere` in other workspaces.

   ```sh
   ./install.sh
   ```

3. **Start the dashboard.** Leave this terminal running and open [http://127.0.0.1:8765/](http://127.0.0.1:8765/). On a fresh install, the dashboard starts empty.

   ```sh
   python3 server.py
   ```

4. **Add your first objective.** Open a second terminal in the AgentDash folder and run:

   ```sh
   python3 objectives.py project create
   python3 objectives.py add quickstart-check "Check that an objective appears in the dashboard"
   ```

5. **Find the objective.** Return to the browser and select the project named by the first command, usually `agentdash`. Within five seconds, **Check that an objective appears in the dashboard** should show up under **Queued**. Once you see it, mark it done in the second terminal:

   ```sh
   python3 objectives.py update quickstart-check --state complete
   ```

To add real work, open Codex in the workspace you want to track and follow [Track a roadmap](#track-a-roadmap). Press **Ctrl+C** in the server terminal when you’re done using the dashboard.

### Installation details

The installer links `agentdash` and `persevere` into `~/.agents/skills`. Rerunning it accepts links that already point to this checkout. If a skill name is taken by a different directory or link, the installer reports the conflict. Keep the checkout at its installed location while using the links. If your Codex session still lacks a newly installed skill, restart it. [Codex skill locations](https://developers.openai.com/codex/skills#where-codex-loads-local-skills)

To use another port, run `python3 server.py --port 8766` and open [port 8766](http://127.0.0.1:8766/). The server listens on loopback.

## Track a roadmap

In a Codex thread for the project, send a prompt such as:

> $agentdash Add the upcoming work from our roadmap to AgentDash. Create one queued objective per concrete deliverable, preserve execution order, and reuse existing objectives.

The agent can list projects, select one, or create a named project. The first objective can create the default project automatically. The default name comes from the Git repository directory, or the current directory outside Git. Standard Git worktrees share the repository’s default project. Project selection is per Codex thread, or per local workspace when running the CLI outside Codex.

For direct CLI use, run `objectives.py` from the workspace you’re tracking. Use the script’s absolute path from another checkout so AgentDash derives the default project from the working directory.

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

## Use Persevere

Start a task in Codex with a prompt such as:

> $persevere Implement CSV export and verify it against a sample project.

The skill asks the agent to review each proposed stop against the requested outcome. The review helper takes a stopping justification and a list of outstanding requirements. It returns **complete** when all requirements are accounted for, **blocked** when every remaining requirement needs outside help, or **continue** when the agent can still make progress. The agent is responsible for verifying its report against the actual work.

For automatic enforcement in AgentDash, open Codex in the checkout as a trusted project, then use `/hooks` to review and trust the entries in `.codex/hooks.json`. These hooks act on tasks that activate `$persevere`. The installer makes the skill available in other workspaces. Automatic enforcement in those workspaces requires a hook configuration that Codex loads and trusts there. [Codex hook trust](https://developers.openai.com/codex/hooks#review-and-trust-hooks)

The [Persevere skill](.agents/skills/persevere/SKILL.md) describes the JSON review format and what to do with each result.

## Storage and configuration

| Setting | Default | Purpose |
| --- | --- | --- |
| `AGENTDASH_DB` | `~/.agentdash/objectives.sqlite` | Projects, objective state, and project selections. Use the same path for the CLI and dashboard to share data. |
| `CODEX_HOME` | `~/.codex` | Codex data read for optional agent and turn telemetry. |
| `PERSEVERE_DB` | `~/.local/state/persevere/reviews.sqlite` | Persevere activation and review decisions. Use the same path in the skill and hooks if you override it. |

The objective CLI and Persevere helper run independently of the dashboard server. An older AgentDash store migrates its boards on first access. Boards with a recorded workspace join that workspace’s project. Boards without workspace metadata become their own projects. Existing objective state and metrics carry over.

To remove the user-wide installation, remove the two symlinks in `~/.agents/skills` after confirming they point at this checkout. The databases are stored separately.

## Project files

| Path | Purpose |
| --- | --- |
| [install.sh](install.sh) | Links the bundled skills into the current user’s Codex skill directory. |
| [objectives.py](objectives.py) | Project and objective CLI, SQLite storage, and migrations. |
| [server.py](server.py) | Local HTTP server, dashboard read and edit endpoints, and Codex telemetry adapter. |
| [web/](web/) | Dashboard HTML, CSS, and JavaScript. |
| [AgentDash skill](.agents/skills/agentdash/SKILL.md) | Workflow for tracking roadmaps and delegating objectives. |
| [Persevere skill](.agents/skills/persevere/SKILL.md) | Stop review instructions and helper. |
| [Codex hooks](.codex/hooks.json) | Optional lifecycle enforcement for active Persevere tasks. |
