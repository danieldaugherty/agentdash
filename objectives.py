"""Record explicit objectives for AgentDash."""

import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time

from routing import REASONING, SCHEMA as ROUTING_SCHEMA, codex_models, read_policy, resolve_policy, verify_effort

LEGACY_STATES = ("queued", "working", "waiting", "complete")
STATES = (*LEGACY_STATES, "blocked")
PRIORITY_LABELS = ("crit", "high", "med", "low")
KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
OBJECTIVES = """
CREATE TABLE IF NOT EXISTS objectives (
    project_id TEXT NOT NULL REFERENCES projects(id),
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    owner_id TEXT,
    owner_name TEXT,
    model TEXT,
    state TEXT NOT NULL CHECK (state IN ({states})),
    priority INTEGER NOT NULL CHECK (priority > 0),
    note TEXT,
    tokens INTEGER,
    work_ms INTEGER NOT NULL DEFAULT 0,
    started_at_ms INTEGER,
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    {extra}
    PRIMARY KEY (project_id, id)
)
"""


def store_path():
    default = Path.home() / ".agentdash" / "objectives.sqlite"
    return Path(os.environ.get("AGENTDASH_DB", default)).expanduser().resolve()


def codex_home():
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser().resolve()


def db_uri(path):
    return path.as_uri() + "?mode=ro"


def workspace_root(directory):
    directory = Path(directory).resolve()
    try:
        roots = subprocess.run(
            ["git", "-C", str(directory), "rev-parse", "--path-format=absolute",
             "--show-toplevel", "--git-common-dir"],
            capture_output=True, text=True, check=True, timeout=2,
        ).stdout.splitlines()
        if len(roots) == 2:
            git_dir = Path(roots[1])
            return (git_dir.parent if git_dir.name == ".git" else Path(roots[0])).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return directory


def agent_id(workspace):
    return os.environ.get("CODEX_THREAD_ID") or f"local:{workspace}"


def codex_workspaces():
    path = codex_home() / "state_5.sqlite"
    if not path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(db_uri(path), uri=True, timeout=2)) as db:
            return dict(db.execute("SELECT id, cwd FROM threads"))
    except sqlite3.Error:
        return {}


def project_row(db, project):
    return db.execute("SELECT * FROM projects WHERE id=?", (project,)).fetchone()


def default_project(db, workspace):
    return db.execute("SELECT * FROM projects WHERE workspace=?", (str(workspace),)).fetchone()


def create_project(db, name, workspace=None):
    name = " ".join(name.split())
    if not 1 <= len(name) <= 82:
        raise ValueError("Use a project name between 1 and 82 characters.")
    slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:56].rstrip("-") or "project"
    project = slug
    suffix = 2
    while project_row(db, project):
        project = f"{slug}-{suffix}"
        suffix += 1
    db.execute("INSERT INTO projects VALUES (?, ?, ?)", (project, name, str(workspace) if workspace else None))
    return project_row(db, project)


def ensure_default_project(db, workspace):
    return default_project(db, workspace) or create_project(db, workspace.name or "Workspace", workspace)


def set_project(db, agent, project):
    db.execute("""
        INSERT INTO project_selections VALUES (?, ?)
        ON CONFLICT(agent_id) DO UPDATE SET project_id=excluded.project_id
    """, (agent, project))


def legacy_project(db, board):
    return db.execute("SELECT project_id FROM legacy_boards WHERE board_id=?", (board,)).fetchone()


def selected_project(db, workspace, explicit=None):
    if explicit:
        project = project_row(db, explicit)
        if project is None:
            raise ValueError(f"Unknown project {explicit}. Run 'project list' to see available projects.")
        return project
    return db.execute("""
        SELECT p.* FROM project_selections s JOIN projects p ON p.id=s.project_id WHERE s.agent_id=?
    """, (agent_id(workspace),)).fetchone() or default_project(db, workspace)


def migrate_boards(db):
    workspaces = codex_workspaces()
    roots = {}
    boards = {}
    rows = db.execute("SELECT * FROM session_objectives ORDER BY created_at_ms, session_id, id").fetchall()
    for row in rows:
        board = row["session_id"]
        if board not in boards:
            directory = workspaces.get(board)
            if directory:
                if directory not in roots:
                    roots[directory] = workspace_root(directory)
                project = ensure_default_project(db, roots[directory])
            else:
                project = create_project(db, board[:82] or "Imported project")
            boards[board] = project["id"]
            db.execute("INSERT INTO legacy_boards VALUES (?, ?)", (board, project["id"]))
        fields = dict(row)
        fields["project_id"] = project = boards[board]
        key = row["id"]
        suffix = 2
        while get_objective(db, project, key):
            tail = f"-{suffix}"
            key = row["id"][:64 - len(tail)] + tail
            suffix += 1
        fields["id"] = key
        db.execute("""
            INSERT INTO objectives VALUES (:project_id, :id, :title, :owner_id, :owner_name, :model,
                :state, :priority, :note, :tokens, :work_ms, :started_at_ms, :created_at_ms, :updated_at_ms)
        """, fields)


def create_objectives_table(db, states=LEGACY_STATES, extra=""):
    db.execute(OBJECTIVES.format(states=", ".join(repr(state) for state in states), extra=extra))


def initialize_projects(db):
    old = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='objectives'").fetchone()
    if old:
        db.execute("ALTER TABLE objectives RENAME TO session_objectives")
    db.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace TEXT UNIQUE)")
    db.execute("""CREATE TABLE project_selections (
        agent_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id)
    )""")
    db.execute("""CREATE TABLE legacy_boards (
        board_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id)
    )""")
    create_objectives_table(db)
    if old:
        migrate_boards(db)
        db.execute("DROP TABLE session_objectives")


def migrate_queued_assignments(db, rebuild):
    if rebuild:
        db.execute("ALTER TABLE objectives RENAME TO owned_objectives")
        create_objectives_table(db)
        db.execute("INSERT INTO objectives SELECT * FROM owned_objectives")
        db.execute("DROP TABLE owned_objectives")
    # Preserve the old planning placeholders without treating them as live assignments.
    db.execute("""
        CREATE TABLE legacy_primary_assignments AS
        SELECT project_id, id, owner_id, owner_name, model FROM objectives
        WHERE state='queued' AND owner_name='Primary agent'
          AND work_ms=0 AND started_at_ms IS NULL AND COALESCE(tokens, 0)=0
    """)
    db.execute("""
        UPDATE objectives SET owner_id=NULL, owner_name=NULL, model=NULL
        WHERE (project_id, id) IN (SELECT project_id, id FROM legacy_primary_assignments)
    """)


def migrate_blocked_objectives(db):
    db.execute("ALTER TABLE objectives RENAME TO objectives_v7")
    create_objectives_table(db, STATES, """
        recorded_model TEXT,
        reasoning TEXT,
        paused_at_ms INTEGER,
        blocked_reason TEXT CHECK (
            (state = 'blocked' AND blocked_reason IS NOT NULL AND length(trim(blocked_reason)) > 0)
            OR (state != 'blocked' AND blocked_reason IS NULL)
        ),
    """)
    columns = (
        "project_id, id, title, owner_id, owner_name, model, state, priority, note, tokens, work_ms, "
        "started_at_ms, created_at_ms, updated_at_ms, recorded_model, reasoning, paused_at_ms"
    )
    db.execute(f"INSERT INTO objectives ({columns}) SELECT {columns} FROM objectives_v7")
    db.execute("DROP TABLE objectives_v7")


def initialize(db):
    if db.execute("PRAGMA user_version").fetchone()[0] >= 9:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            initialize_projects(db)
        if version < 2:
            db.execute(ROUTING_SCHEMA)
        if version < 3:
            migrate_queued_assignments(db, rebuild=version > 0)
        if version < 4:
            db.execute("ALTER TABLE objectives ADD COLUMN recorded_model TEXT")
        if version < 5:
            db.execute("ALTER TABLE objectives ADD COLUMN reasoning TEXT")
        if version < 6:
            db.execute("ALTER TABLE objectives ADD COLUMN paused_at_ms INTEGER")
        if version < 7:
            db.execute("""CREATE TABLE project_pause (
                project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                paused_at_ms INTEGER NOT NULL
            )""")
            if version == 6:
                db.execute("INSERT INTO project_pause SELECT projects.id, work_pause.paused_at_ms FROM projects CROSS JOIN work_pause")
                db.execute("DROP TABLE work_pause")
        if version < 8:
            migrate_blocked_objectives(db)
        if version < 9:
            labels = ", ".join(repr(label) for label in PRIORITY_LABELS)
            db.execute(f"ALTER TABLE objectives ADD COLUMN priority_label TEXT CHECK (priority_label IN ({labels}))")
            db.execute("PRAGMA user_version=9")


@contextmanager
def open_store(write=False):
    path = store_path()
    if not write and not path.is_file():
        yield None
        return
    if write:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=8)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        initialize(db)
        yield db


def list_projects(db):
    return [dict(row) for row in db.execute("SELECT id, name FROM projects ORDER BY name COLLATE NOCASE, id")]


def read_objectives(db, project):
    return [dict(row) for row in db.execute(
        "SELECT * FROM objectives WHERE project_id=? ORDER BY priority, created_at_ms, id", (project,)
    )]


def project_paused(db, project):
    return db.execute("SELECT 1 FROM project_pause WHERE project_id=?", (project,)).fetchone() is not None


def pause_scope(item, paused_project):
    if item["state"] == "complete":
        return None
    if item["paused_at_ms"] is not None:
        return "objective"
    return "project" if paused_project else None


def set_project_pause(db, project, paused, now):
    if paused:
        db.execute("INSERT OR IGNORE INTO project_pause VALUES (?, ?)", (project, now))
    elif db.execute("DELETE FROM project_pause WHERE project_id=?", (project,)).rowcount:
        db.execute("""
            UPDATE objectives SET state='queued', updated_at_ms=?
            WHERE project_id=? AND state='working' AND started_at_ms IS NULL AND paused_at_ms IS NULL
        """, (now, project))


def set_objective_pause(db, project, key, paused, now):
    if paused:
        db.execute("""
            UPDATE objectives SET paused_at_ms=?, updated_at_ms=?
            WHERE project_id=? AND id=? AND state!='complete' AND paused_at_ms IS NULL
        """, (now, now, project, key))
    else:
        db.execute("""
            UPDATE objectives SET paused_at_ms=NULL, updated_at_ms=?,
                state=CASE WHEN state='working' AND started_at_ms IS NULL AND
                    NOT EXISTS (SELECT 1 FROM project_pause WHERE project_id=?) THEN 'queued' ELSE state END
            WHERE project_id=? AND id=? AND paused_at_ms IS NOT NULL
        """, (now, project, project, key))


def check_work_available(item, paused_project):
    if paused_project:
        raise ValueError("Work is paused in this project.")
    if item["paused_at_ms"] is not None:
        raise ValueError("This objective is paused.")
    if item["state"] == "blocked":
        raise ValueError("Return this blocked objective to the queue before starting work.")


def checkpoint(db, args, project, actor, now):
    item = get_objective(db, project, args.id)
    if item is None:
        raise ValueError(f"No objective {args.id} in project {project}.")
    if not pause_scope(item, project_paused(db, project)):
        raise ValueError("The objective has no active pause request.")
    if item["owner_id"] != actor:
        raise ValueError("Only the assigned agent can checkpoint this objective.")
    note = args.note.strip()
    if not note:
        raise ValueError("Record what was saved and what remains for the next run.")
    if item["state"] == "queued" and item["started_at_ms"] is None and item["note"] == note:
        return item
    if item["state"] != "working":
        raise ValueError("Only work in progress can be checkpointed.")
    db.execute("""
        UPDATE objectives SET state='queued', work_ms=work_ms + COALESCE(MAX(0, ? - started_at_ms), 0),
            started_at_ms=NULL, note=?, tokens=COALESCE(?, tokens), updated_at_ms=?
        WHERE project_id=? AND id=?
    """, (now, note, args.tokens, now, project, args.id))
    return get_objective(db, project, args.id)


def normalize_priority_label(value):
    if value not in ("", *PRIORITY_LABELS):
        raise ValueError("Choose crit, high, med, or low. Leave the label blank to clear it.")
    return value or None


def add(db, args, project, owner, now):
    title = " ".join(args.title.split())
    if not title or len(title) > 240:
        raise ValueError("Use an objective title between 1 and 240 characters.")
    if title.casefold().strip(" .!?") in {"continue", "continue please", "keep going", "proceed", "resume"}:
        raise ValueError("Describe a concrete outcome for this objective.")
    existing = get_objective(db, project, args.id)
    if existing:
        if existing["title"] != title:
            raise ValueError(f"Objective {args.id} already exists with a different title.")
        return existing
    priority = args.priority
    if priority is None:
        priority = db.execute(
            "SELECT COALESCE(MAX(priority), 0) + 1 FROM objectives WHERE project_id=?", (project,)
        ).fetchone()[0]
    if args.reasoning:
        verify_effort({"model": args.model, "reasoning": args.reasoning}, codex_models(codex_home()),
                      read_policy(db, project)["default"]["model"])
    db.execute(
        """INSERT INTO objectives (
            project_id, id, title, owner_id, owner_name, model, reasoning, state, priority,
            priority_label, note, created_at_ms, updated_at_ms
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)""",
        (project, args.id, title, owner, args.name, args.model, args.reasoning or None, priority,
         normalize_priority_label(args.priority_label or ""), args.note, now, now),
    )
    return get_objective(db, project, args.id)


def get_objective(db, project, key):
    return db.execute("SELECT * FROM objectives WHERE project_id=? AND id=?", (project, key)).fetchone()


def set_objective_priority_label(db, item, value, now):
    label = normalize_priority_label(value)
    if label == item["priority_label"]:
        return item
    project, key = item["project_id"], item["id"]
    db.execute("""
        UPDATE objectives SET priority_label=?, updated_at_ms=? WHERE project_id=? AND id=?
    """, (label, now, project, key))
    return get_objective(db, project, key)


def reorder_queue(db, project, key, target, position, now):
    active = [row for row in read_objectives(db, project) if row["state"] != "complete"]
    queue = [row["id"] for row in active if row["state"] == "queued"]
    if key not in queue or target not in queue:
        raise ValueError("The queue changed. Refresh and try again.")
    if key == target:
        return
    queue.remove(key)
    queue.insert(queue.index(target) + (position == "after"), key)
    queued = iter(queue)
    priorities = [row["priority"] for row in active]
    if len(set(priorities)) != len(priorities):
        priorities = range(1, len(active) + 1)
    db.executemany("""
        UPDATE objectives SET priority=?, updated_at_ms=?
        WHERE project_id=? AND id=? AND priority!=?
    """, (
        (priority, now, project, next(queued) if row["state"] == "queued" else row["id"], priority)
        for priority, row in zip(priorities, active)
    ))


def reopen_objective(db, project, key, now):
    changed = db.execute("""
        UPDATE objectives SET state='queued', started_at_ms=NULL, paused_at_ms=NULL, updated_at_ms=?, priority=(
            SELECT COALESCE(MAX(priority), 0) + 1 FROM objectives WHERE project_id=? AND state!='complete'
        )
        WHERE project_id=? AND id=? AND state='complete'
    """, (now, project, project, key))
    if changed.rowcount != 1:
        raise ValueError("This objective is no longer complete.")


def update_objective(db, previous, changes, actor, now):
    project = previous["project_id"]
    paused_project = project_paused(db, project)
    if changes.get("state") == "working":
        check_work_available(previous, paused_project)
    fields = {**previous, **changes}
    if fields["state"] == "blocked":
        if previous["state"] == "complete":
            raise ValueError("Reopen the objective before marking it blocked.")
        reason = fields["blocked_reason"]
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Enter a blocked reason.")
        fields["blocked_reason"] = reason.strip()
    else:
        if "blocked_reason" in changes:
            raise ValueError("A blocked reason requires the blocked status.")
        fields["blocked_reason"] = None
    if fields["state"] == "working" and not fields["owner_id"]:
        fields["owner_id"] = actor
    if "owner_name" not in changes and fields["owner_id"] != previous["owner_id"]:
        fields["owner_name"] = None
    if "reasoning" in changes:
        if fields["reasoning"]:
            verify_effort({"model": fields["model"], "reasoning": fields["reasoning"]}, codex_models(codex_home()),
                          read_policy(db, project)["default"]["model"])
        fields["reasoning"] = fields["reasoning"] or None
    if fields["state"] == "complete":
        fields["paused_at_ms"] = None
    if previous["started_at_ms"] is not None and fields["state"] != "working":
        fields["work_ms"] += max(0, now - previous["started_at_ms"])
        fields["started_at_ms"] = None
    elif fields["state"] == "working" and previous["started_at_ms"] is None and not pause_scope(fields, paused_project):
        fields["started_at_ms"] = now

    if fields != dict(previous):
        fields["updated_at_ms"] = now
        db.execute(
            """UPDATE objectives SET owner_id=:owner_id, owner_name=:owner_name, model=:model, reasoning=:reasoning,
                state=:state, blocked_reason=:blocked_reason, priority=:priority, note=:note, tokens=:tokens, work_ms=:work_ms,
                started_at_ms=:started_at_ms, paused_at_ms=:paused_at_ms, updated_at_ms=:updated_at_ms
                WHERE project_id=:project_id AND id=:id""", fields,
        )
    return get_objective(db, project, previous["id"])


def project_command(db, args, workspace):
    if args.action == "list":
        current = selected_project(db, workspace) if db else None
        return {
            "current": current["id"] if current else None,
            "defaultName": workspace.name or "Workspace",
            "projects": list_projects(db) if db else [],
        }
    if args.action == "use":
        project = selected_project(db, workspace, args.id)
    elif args.name:
        project = create_project(db, args.name)
    else:
        project = ensure_default_project(db, workspace)
    set_project(db, agent_id(workspace), project["id"])
    return dict(project)


def resolve_subagent(args, workspace):
    with open_store() as db:
        project = selected_project(db, workspace, args.project) if db else None
        item = get_objective(db, project["id"], args.id) if project else None
        if item is None:
            raise ValueError("Objective not found. Select its project with --project.")
        check_work_available(item, project_paused(db, project["id"]))
        policy = read_policy(db, project["id"])
        settings = resolve_policy(policy, item, args.rule or 0, codex_models(codex_home()))
        if args.rule is None and policy["rules"]:
            settings["requires_rule_selection"] = True
            settings["objective"] = {key: item[key] for key in ("id", "title", "note", "priority", "priority_label")}
            settings["planned_subagent"] = args.agent_name
            settings["rules"] = [
                {"number": number, "condition": rule["condition"]}
                for number, rule in enumerate(policy["rules"], 1)
            ]
        return settings


def run(args, workspace):
    if args.command == "resolve-subagent":
        return resolve_subagent(args, workspace)
    managing = args.command == "project"
    readonly = args.command == "list" or (managing and args.action == "list")
    with open_store(write=not readonly) as db:
        if readonly:
            if managing:
                return project_command(db, args, workspace)
            if db is None:
                if args.project:
                    raise ValueError(f"Unknown project {args.project}.")
                return []
            project = selected_project(db, workspace, args.project)
            if not project:
                return []
            paused_project = project_paused(db, project["id"])
            return [{**item, "pause": pause_scope(item, paused_project)} for item in read_objectives(db, project["id"])]
        with db:
            db.execute("BEGIN IMMEDIATE")
            if managing:
                return project_command(db, args, workspace)
            project = selected_project(db, workspace, args.project)
            if project is None:
                if args.command != "add":
                    raise ValueError("Choose an existing project using 'project list' and 'project use'.")
                project = ensure_default_project(db, workspace)
            now = int(time.time() * 1000)
            actor = agent_id(workspace)
            if args.command == "add":
                owner = args.owner or (actor if args.name else None)
                return dict(add(db, args, project["id"], owner, now))
            if args.command == "checkpoint":
                return dict(checkpoint(db, args, project["id"], actor, now))
            item = get_objective(db, project["id"], args.id)
            if item is None:
                raise ValueError(f"No objective {args.id} in project {project['id']}.")
            changes = {
                key: value for key, value in {
                    "owner_id": args.owner, "owner_name": args.name, "model": args.model, "reasoning": args.reasoning,
                    "state": args.state, "blocked_reason": args.blocked_reason, "priority": args.priority,
                    "note": args.note, "tokens": args.tokens,
                }.items() if value is not None
            }
            if changes or args.priority_label is None:
                item = update_objective(db, item, changes, actor, now)
            if args.priority_label is not None:
                item = set_objective_priority_label(db, item, args.priority_label, now)
            return dict(item)


def number(value, minimum=0):
    try:
        result = int(value)
        if minimum <= result <= 2**53 - 1:
            return result
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"Use an integer of at least {minimum} and at most {2**53 - 1}.")


def objective_key(value):
    if KEY.fullmatch(value):
        return value
    raise argparse.ArgumentTypeError("Use a stable ID with lowercase letters, digits, and hyphens.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", help="Project ID for this objective command.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List the project's recorded objectives.")
    projects = commands.add_parser("project", help="List, select, or create projects.")
    actions = projects.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="List available projects and the current selection.")
    use = actions.add_parser("use", help="Select a project for this agent.")
    use.add_argument("id")
    create = actions.add_parser("create", help="Create and select a project.")
    create.add_argument("name", nargs="?", help="Defaults to the Git project or working directory name.")
    resolve = commands.add_parser("resolve-subagent", help="Read subagent rules or resolve settings for a chosen rule.")
    resolve.add_argument("id", type=objective_key)
    resolve.add_argument("--agent-name", help="Planned subagent name for matching rules.")
    resolve.add_argument("--rule", type=number, help="Rule number selected by the agent. Use 0 for defaults.")
    add_parser = commands.add_parser("add", help="Register a new queued objective.")
    add_parser.add_argument("id", type=objective_key)
    add_parser.add_argument("title")
    update_parser = commands.add_parser("update", help="Update an objective by its stable ID.")
    update_parser.add_argument("id", type=objective_key)
    update_parser.add_argument("--state", choices=STATES)
    update_parser.add_argument("--blocked-reason", help="Reason an objective is blocked.")
    update_parser.add_argument("--tokens", type=number, help="Total measured tokens for this objective.")
    checkpoint_parser = commands.add_parser("checkpoint", help="Save progress and acknowledge a pause request.")
    checkpoint_parser.add_argument("id", type=objective_key)
    checkpoint_parser.add_argument("--note", required=True, help="What was saved and what remains to resume.")
    checkpoint_parser.add_argument("--tokens", type=number, help="Total measured tokens for this objective.")
    for action in (add_parser, update_parser):
        action.add_argument("--priority", type=lambda value: number(value, 1), help="Lower numbers go first.")
        action.add_argument("--priority-label", choices=("", *PRIORITY_LABELS),
                            help="Optional priority label. Use an empty value to clear it.")
        action.add_argument("--owner", help="Agent ID. Unassigned work is claimed when it starts.")
        action.add_argument("--name", help="Agent display name.")
        action.add_argument("--model", help="Model assigned to this objective.")
        action.add_argument("--reasoning", choices=("", *REASONING), help="Reasoning override. An empty value inherits routing.")
        action.add_argument("--note", help="Objective detail or reason work is waiting.")
    args = parser.parse_args()
    try:
        output = run(args, workspace_root(Path.cwd()))
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(2, f"AgentDash: {error}\n")
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
