"""Serve AgentDash objectives and optional Codex telemetry."""

import argparse
from contextlib import closing
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit

from objectives import (
    PRIORITY_LABELS, codex_home, db_uri, get_objective, legacy_project, list_projects, open_store, project_row,
    pause_scope, project_paused, read_objectives, reopen_objective, reorder_queue, selected_project,
    set_objective_pause, set_objective_priority_label, set_project_pause, update_objective, workspace_root,
)
from routing import REASONING, codex_models, configuration, read_policy, resolve_policy, save_policy, verify_effort

WEB = Path(__file__).resolve().parent / "web"
CODEX_HOME = codex_home()
WORKSPACE = workspace_root(Path.cwd())
TAIL_BYTES = 2 * 1024 * 1024
ASSETS = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css", "/favicon.svg": "favicon.svg"}
OBJECTIVE_STATES = {
    "queued": ("queued", "Waiting in queue"),
    "working": ("pending", "In progress"),
    "waiting": ("pending", "Waiting"),
    "blocked": ("blocked", "Blocked"),
    "complete": ("complete", "Finished"),
}
DELEGATION_PROJECT = re.compile(r"^AgentDash project:[ \t]*([a-z0-9-]+)[ \t]*$", re.MULTILINE)
DELEGATION_OBJECTIVE = re.compile(r"^AgentDash objective:[ \t]*([a-z0-9-]+)[ \t]*$", re.MULTILINE)


def decode(value):
    try:
        return json.loads(value or "null")
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=160)
def rollout_usage(path, mtime_ns, size, start, end, turn_id):
    """Read a bounded slice of one turn and use its latest cumulative usage."""
    stop = min(size, end or size)
    offset = max(start or 0, stop - TAIL_BYTES)
    if offset >= stop:
        return None, None
    with path.open("rb") as file:
        file.seek(offset)
        chunk = file.read(stop - offset)
    lines = chunk.splitlines()
    if offset > (start or 0):
        lines = lines[1:]
    for line in reversed(lines):
        if b'"token_usage_record"' not in line:
            continue
        record = decode(line)
        if not isinstance(record, dict) or record.get("type") != "token_usage_record":
            continue
        payload = record.get("payload") or {}
        if payload.get("turn_id") == turn_id:
            usage = payload.get("turn_token_usage") or {}
            if isinstance(usage.get("total_tokens"), int):
                return usage["total_tokens"], payload.get("model")
    return None, None


def turn_usage(thread, turn):
    if not turn or not thread["rollout_path"]:
        return None, None
    try:
        path = Path(thread["rollout_path"]).resolve()
        if not path.is_relative_to(CODEX_HOME) or path.suffix != ".jsonl":
            return None, None
        info = path.stat()
        return rollout_usage(
            path, info.st_mtime_ns, info.st_size, turn["rollout_byte_offset"],
            turn["rollout_end_byte_offset"], turn["turn_id"],
        )
    except OSError:
        return None, None


def timing(turn):
    if not turn:
        return None, None
    start = turn["started_at"]
    if turn["status"] == "inProgress":
        return (0, start * 1000) if start is not None else (None, None)
    duration = turn["duration_ms"]
    return duration / 1000 if duration is not None else None, None


def codex_agents(owners):
    """Read tracked agents and their currently running descendants."""
    path = CODEX_HOME / "state_5.sqlite"
    if not owners or not path.is_file():
        return {}
    history = CODEX_HOME / "thread_history_1.sqlite"
    agents = {}
    with closing(sqlite3.connect(db_uri(path), uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        has_history = history.is_file()
        if has_history:
            db.execute("ATTACH DATABASE ? AS history", (db_uri(history),))
        parents, children = {}, {}
        for edge in db.execute("SELECT parent_thread_id, child_thread_id, status FROM thread_spawn_edges"):
            parents[edge["child_thread_id"]] = edge["parent_thread_id"]
            if edge["status"] == "open":
                children.setdefault(edge["parent_thread_id"], []).append(edge["child_thread_id"])
        candidates = set(owners)
        frontier = list(owners)
        for owner in frontier:
            for child in children.get(owner, []):
                if child not in candidates:
                    candidates.add(child)
                    frontier.append(child)
        for owner in frontier:
            row = db.execute("""
                SELECT id, rollout_path, model, agent_nickname, agent_path, first_user_message, archived
                FROM threads WHERE id=?
            """, (owner,)).fetchone()
            if row is None:
                continue
            latest = db.execute("""
                SELECT * FROM history.thread_turns WHERE thread_id=?
                ORDER BY rollout_ordinal DESC LIMIT 1
            """, (row["id"],)).fetchone() if has_history else None
            state = latest["status"] if latest else None
            if owner not in owners and (state != "inProgress" or row["archived"]):
                continue
            tokens, model = turn_usage(row, latest)
            seconds, started_at = timing(latest)
            ancestors = []
            parent = parents.get(owner)
            while parent and parent != owner and parent not in ancestors:
                ancestors.append(parent)
                parent = parents.get(parent)
            parent = parents.get(owner)
            delegation = None
            if parent and state == "inProgress":
                delegation = delegated_objective(db, row, latest)
            agents[row["id"]] = {
                "id": row["id"], "parentId": parent,
                "name": row["agent_nickname"] or row["agent_path"] or ("Subagent" if parent else "Primary agent"),
                "model": model or row["model"],
                "status": {
                    "inProgress": "Running", "completed": "Finished",
                    "failed": "Failed", "interrupted": "Interrupted",
                }.get(state, "Idle"),
                "hasTurn": latest is not None, "tokens": tokens, "seconds": seconds, "startedAt": started_at,
                "objectiveId": None, "activeObjectiveIds": [],
                "rootTurn": (dict(latest).get("root_turn_id") or latest["turn_id"]) if latest else None,
                "ancestors": ancestors, "delegation": delegation,
            }
    return agents


def delegated_objective(db, thread, turn):
    item_id = dict(turn).get("first_user_item_id")
    item = db.execute("""
        SELECT item_json FROM history.thread_items WHERE thread_id=? AND turn_id=? AND item_id=?
    """, (thread["id"], turn["turn_id"], item_id)).fetchone() if item_id else None
    if item:
        entry = decode(item["item_json"])
        content = entry.get("content") if isinstance(entry, dict) else None
        message = "\n".join(
            part["text"] for part in content
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str)
        ) if isinstance(content, list) else ""
    else:
        earlier = db.execute("""
            SELECT 1 FROM history.thread_turns WHERE thread_id=? AND rollout_ordinal<? LIMIT 1
        """, (thread["id"], turn["rollout_ordinal"])).fetchone()
        message = "" if earlier else thread["first_user_message"] or ""
    project = DELEGATION_PROJECT.search(message)
    objective = DELEGATION_OBJECTIVE.search(message)
    if project and objective:
        return project[1], objective[1]
    return None


def objective_items(rows, policy, models, paused_project=False):
    ordered = sorted(rows, key=lambda entry: entry["state"] == "complete")
    for rank, row in enumerate(ordered, 1):
        state = row["state"]
        pause = pause_scope(row, paused_project)
        pausing = bool(pause and state == "working" and row["started_at_ms"] is not None)
        status, detail = OBJECTIVE_STATES[state]
        if pause and state != "blocked":
            status, detail = "pending", "Pause requested" if pausing else "Paused"
        yield {
            "id": row["id"], "ownerId": row["owner_id"], "title": row["title"], "model": row["model"],
            "recordedModel": row["recorded_model"],
            "reasoning": row["reasoning"],
            "kind": row["note"] or "", "status": status, "state": detail, "blockedReason": row["blocked_reason"],
            "pause": pause, "pauseRequested": pausing,
            "rank": rank if state != "complete" else None, "priorityLabel": row["priority_label"],
            "tokens": row["tokens"],
            "seconds": row["work_ms"] / 1000 if state in ("working", "complete", "waiting") or row["work_ms"] else None,
            "startedAt": row["started_at_ms"],
            "subagentPlan": {"hasRules": bool(policy["rules"]), **resolve_policy(policy, row, models=models)},
        }


def attach_objectives(project, rows, items, agents, owners):
    agents = {
        key: agent for key, agent in agents.items()
        if key in owners or not agent["delegation"] or agent["delegation"][0] == project
    }
    for owner in owners:
        if owner not in agents:
            agents[owner] = {
                "id": owner, "parentId": None,
                "name": "Local agent" if owner.startswith("local:") else owner, "model": None, "status": "Idle",
                "hasTurn": False, "tokens": None, "seconds": None, "startedAt": None,
                "objectiveId": None, "activeObjectiveIds": [],
                "rootTurn": None, "ancestors": [], "delegation": None,
            }
    named = set()
    for row in sorted(rows, key=lambda item: item["updated_at_ms"], reverse=True):
        owner = row["owner_id"]
        if owner in agents and row["owner_name"] and owner not in named:
            agents[owner]["name"] = row["owner_name"]
            named.add(owner)
    for item in sorted(items, key=lambda entry: entry["startedAt"] is None):
        agent = agents.get(item["ownerId"])
        if agent is None:
            continue
        if agent["objectiveId"] is None:
            agent["objectiveId"] = item["id"]
        if item["startedAt"] is not None:
            agent["activeObjectiveIds"].append(item["id"])
            if not agent["hasTurn"]:
                agent["status"] = "Running"
                agent["seconds"] = 0
                agent["startedAt"] = agent["startedAt"] or item["startedAt"]

    open_items = {
        item["id"] for item in items
        if item["status"] not in ("complete", "blocked") and (not item["pause"] or item["pauseRequested"])
    }
    for agent in agents.values():
        if agent["status"] != "Running":
            agent["activeObjectiveIds"] = []
            continue
        delegated = agent["delegation"]
        if delegated and delegated[0] == project and delegated[1] in open_items:
            agent["activeObjectiveIds"] = [delegated[1]]
        elif not agent["activeObjectiveIds"] and not delegated and agent["rootTurn"]:
            for parent in agent["ancestors"]:
                ancestor = agents.get(parent)
                if (ancestor and ancestor["status"] == "Running" and ancestor["rootTurn"] == agent["rootTurn"]
                        and len(ancestor["activeObjectiveIds"]) == 1):
                    agent["activeObjectiveIds"] = ancestor["activeObjectiveIds"].copy()
                    agent["supporting"] = True
                    break
    for agent in agents.values():
        for key in ("hasTurn", "rootTurn", "ancestors", "delegation"):
            agent.pop(key)
    return list(agents.values())


def read_live(selected=None, legacy=None):
    models = codex_models(CODEX_HOME)
    data = {
        "projects": [], "projectId": None, "items": [], "agents": [], "routing": None,
        "routingOptions": {"reasoning": REASONING, "models": models},
        "projectPaused": False, "priorityLabels": PRIORITY_LABELS,
    }
    with open_store() as db:
        if db is None:
            return data
        db.execute("BEGIN")
        projects = data["projects"] = list_projects(db)
        if not projects:
            return data
        available = {row["id"] for row in projects}
        if legacy and not selected:
            migrated = legacy_project(db, legacy)
            selected = migrated["project_id"] if migrated else None
        default = selected_project(db, WORKSPACE)
        project = selected if selected in available else default["id"] if default else projects[0]["id"]
        paused_project = data["projectPaused"] = project_paused(db, project)
        rows = read_objectives(db, project)
        policy = read_policy(db, project)
        owners = dict.fromkeys(row["owner_id"] for row in rows if row["owner_id"])
        members = db.execute("SELECT agent_id FROM project_selections WHERE project_id=? ORDER BY agent_id", (project,))
        owners.update(dict.fromkeys(row["agent_id"] for row in members))

    items = list(objective_items(rows, policy, models, paused_project))
    telemetry = {}
    try:
        telemetry = codex_agents(owners)
    except sqlite3.Error:
        pass
    return {
        **data, "projectId": project, "items": items, "routing": policy,
        "agents": attach_objectives(project, rows, items, telemetry, owners),
    }


def edit_objective(command):
    project, key = command.get("project"), command.get("id")
    if not all(isinstance(value, str) and value for value in (project, key)):
        raise ValueError("Choose a project and objective.")
    action = command.get("action")
    models = codex_models(CODEX_HOME) if action == "settings" else ()
    with open_store() as db:
        if db is None:
            raise LookupError("Objective not found in this project.")
        with db:
            db.execute("BEGIN IMMEDIATE")
            item = get_objective(db, project, key)
            if item is None:
                raise LookupError("Objective not found in this project.")
            now = int(time.time() * 1000)
            if action == "reorder":
                target, position = command.get("target"), command.get("position")
                if not isinstance(target, str) or position not in ("before", "after"):
                    raise ValueError("Choose where to move the objective.")
                reorder_queue(db, project, key, target, position, now)
            elif action == "reopen":
                reopen_objective(db, project, key, now)
            elif action == "priority-label":
                if command.get("previousPriorityLabel") != item["priority_label"]:
                    raise ValueError("The priority label changed. Review it and try again.")
                set_objective_priority_label(db, item, command.get("priorityLabel"), now)
            elif action == "block":
                update_objective(db, item, {"state": "blocked", "blocked_reason": command.get("reason")}, None, now)
            elif action == "unblock":
                if item["state"] != "blocked":
                    raise ValueError("This objective is no longer blocked.")
                update_objective(db, item, {"state": "queued"}, None, now)
            elif action in ("pause", "resume"):
                if item["state"] == "complete":
                    raise ValueError("Reopen the objective before pausing it.")
                set_objective_pause(db, project, key, action == "pause", now)
            elif action in ("model", "settings"):
                if command.get("previousModel") != item["model"] or (
                    action == "settings" and command.get("previousReasoning") != item["reasoning"]
                ):
                    raise ValueError("These objective settings changed. Review the current values and try again.")
                reasoning = item["reasoning"]
                settings = configuration({
                    "model": command.get("model"),
                    "reasoning": command.get("reasoning") if action == "settings" else reasoning or "",
                })
                if action == "settings":
                    verify_effort(settings, models, read_policy(db, project)["default"]["model"])
                    reasoning = settings["reasoning"] or None
                db.execute("""
                    UPDATE objectives SET model=?, reasoning=?, updated_at_ms=? WHERE project_id=? AND id=?
                """, (settings["model"] or None, reasoning, now, project, key))
            else:
                raise ValueError("Unknown objective action.")


def edit_routing(command):
    project = command.get("project")
    if not isinstance(project, str) or not project:
        raise ValueError("Choose a project.")
    models = codex_models(CODEX_HOME)
    with open_store() as db:
        if db is None:
            raise LookupError("Project not found.")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if project_row(db, project) is None:
                raise LookupError("Project not found.")
            return save_policy(db, project, command, models)


def edit_work(command):
    action = command.get("action")
    project = command.get("project")
    if action not in ("pause", "resume"):
        raise ValueError("Choose pause or resume.")
    if not isinstance(project, str) or not project:
        raise ValueError("Choose a project.")
    with open_store() as db:
        if db is None:
            raise LookupError("Project not found.")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if project_row(db, project) is None:
                raise LookupError("Project not found.")
            set_project_pause(db, project, action == "pause", int(time.time() * 1000))


class DashboardHandler(BaseHTTPRequestHandler):
    def local_host(self):
        return self.headers.get("Host") in {
            f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}",
        }

    def send_json(self, code, data):
        self.send_content(code, json.dumps(data, ensure_ascii=True).encode(), "application/json")

    def send_content(self, code, body, mime):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/live":
            # Prevent other origins from requesting data through this local listener.
            if not self.local_host():
                self.send_error(403)
                return
            try:
                query = parse_qs(url.query)
                result = read_live(query.get("project", [None])[0], query.get("session", [None])[0])
                self.send_json(200, result)
            except (sqlite3.Error, OSError, KeyError) as error:
                self.log_error("Live data unavailable: %s", type(error).__name__)
                self.send_json(503, {"message": "The AgentDash objective store is unavailable. Check that it is readable and try again."})
            return
        filename = ASSETS.get(url.path)
        if filename:
            path = WEB / filename
            mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
            self.send_content(200, path.read_bytes(), mime + "; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/objectives", "/api/routing", "/api/work"):
            self.send_error(404)
            return
        if not self.local_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            self.send_json(403, {"message": "Open AgentDash locally to edit the project."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 262144 if path == "/api/routing" else 4096
            if self.headers.get_content_type() != "application/json" or not 0 < length <= limit:
                raise ValueError
            command = json.loads(self.rfile.read(length))
            if not isinstance(command, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            self.send_json(400, {"message": "Invalid project update."})
            return
        try:
            if path == "/api/routing":
                self.send_json(200, {"routing": edit_routing(command)})
            else:
                if path == "/api/work":
                    edit_work(command)
                else:
                    edit_objective(command)
                self.send_json(200, {"ok": True})
        except LookupError as error:
            self.send_json(404, {"message": str(error)})
        except ValueError as error:
            self.send_json(409, {"message": str(error)})
        except (OSError, sqlite3.Error):
            self.send_json(503, {"message": "The objective store is unavailable. Try again."})

    def log_request(self, code="-", size="-"):
        if isinstance(code, int) and code >= 400:
            super().log_request(code, size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler) as server:
        print(f"AgentDash is running at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
