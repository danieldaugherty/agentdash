"""Serve AgentDash objectives and optional Codex telemetry."""

import argparse
from contextlib import closing
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit

from objectives import (
    codex_home, db_uri, get_objective, legacy_project, list_projects, open_store,
    read_objectives, reopen_objective, reorder_queue, selected_project, workspace_root,
)

WEB = Path(__file__).resolve().parent / "web"
CODEX_HOME = codex_home()
WORKSPACE = workspace_root(Path.cwd())
TAIL_BYTES = 2 * 1024 * 1024
ASSETS = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css", "/favicon.svg": "favicon.svg"}
OBJECTIVE_STATES = {
    "queued": ("queued", "Waiting in queue"),
    "working": ("pending", "In progress"),
    "waiting": ("pending", "Waiting"),
    "complete": ("complete", "Finished"),
}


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
        for owner in owners:
            row = db.execute("""
                SELECT t.id, t.rollout_path, t.model, t.agent_nickname, t.agent_path,
                    (SELECT parent_thread_id FROM thread_spawn_edges WHERE child_thread_id=t.id LIMIT 1) AS parent
                FROM threads t WHERE t.id=?
            """, (owner,)).fetchone()
            if row is None:
                continue
            latest = db.execute("""
                SELECT * FROM history.thread_turns WHERE thread_id=?
                ORDER BY rollout_ordinal DESC LIMIT 1
            """, (row["id"],)).fetchone() if has_history else None
            tokens, model = turn_usage(row, latest)
            seconds, started_at = timing(latest)
            state = latest["status"] if latest else None
            agents[row["id"]] = {
                "id": row["id"], "parentId": row["parent"],
                "name": row["agent_nickname"] or row["agent_path"] or ("Subagent" if row["parent"] else "Primary agent"),
                "model": model or row["model"],
                "status": {
                    "inProgress": "Running", "completed": "Finished",
                    "failed": "Failed", "interrupted": "Interrupted",
                }.get(state, "Idle"),
                "hasTurn": latest is not None, "tokens": tokens, "seconds": seconds, "startedAt": started_at,
                "objectiveId": None,
            }
    return agents


def objective_items(rows):
    stage = {"working": 0, "queued": 1, "waiting": 2, "complete": 3}
    queue_rank = 0
    for row in sorted(rows, key=lambda entry: stage[entry["state"]]):
        state = row["state"]
        if state == "queued":
            queue_rank += 1
        status, detail = OBJECTIVE_STATES[state]
        yield {
            "id": row["id"], "ownerId": row["owner_id"], "title": row["title"], "model": row["model"],
            "kind": row["note"] or "", "status": status, "state": detail,
            "rank": 0 if state == "working" else queue_rank if state == "queued" else None,
            "tokens": row["tokens"],
            "seconds": row["work_ms"] / 1000 if state in ("working", "complete", "waiting") or row["work_ms"] else None,
            "startedAt": row["started_at_ms"],
        }


def attach_objectives(rows, items, agents, owners):
    for owner in owners:
        if owner not in agents:
            agents[owner] = {
                "id": owner, "parentId": None,
                "name": "Local agent" if owner.startswith("local:") else owner, "model": None, "status": "Idle",
                "hasTurn": False, "tokens": None, "seconds": None, "startedAt": None,
                "objectiveId": None,
            }
    named = set()
    for row in sorted(rows, key=lambda item: item["updated_at_ms"], reverse=True):
        owner = row["owner_id"]
        agent = agents[owner]
        if row["owner_name"] and owner not in named:
            agent["name"] = row["owner_name"]
            named.add(owner)
    for item in items:
        agent = agents[item["ownerId"]]
        if agent["objectiveId"] is not None:
            continue
        agent["objectiveId"] = item["id"]
        if not agent["hasTurn"] and item["startedAt"]:
            agent["status"] = "Running"
            agent["seconds"] = 0
            agent["startedAt"] = item["startedAt"]

    for agent in agents.values():
        del agent["hasTurn"]
    return list(agents.values())


def read_live(selected=None, legacy=None):
    data = {"projects": [], "projectId": None, "items": [], "agents": []}
    with open_store() as db:
        if db is None:
            return data
        projects = data["projects"] = list_projects(db)
        if not projects:
            return data
        available = {row["id"] for row in projects}
        if legacy and not selected:
            migrated = legacy_project(db, legacy)
            selected = migrated["project_id"] if migrated else None
        default = selected_project(db, WORKSPACE)
        project = selected if selected in available else default["id"] if default else projects[0]["id"]
        rows = read_objectives(db, project)
        owners = dict.fromkeys(row["owner_id"] for row in rows)
        members = db.execute("SELECT agent_id FROM project_selections WHERE project_id=? ORDER BY agent_id", (project,))
        owners.update(dict.fromkeys(row["agent_id"] for row in members))

    items = list(objective_items(rows))
    telemetry = {}
    try:
        telemetry = codex_agents(owners)
    except sqlite3.Error:
        pass
    return {
        **data, "projectId": project, "items": items,
        "agents": attach_objectives(rows, items, telemetry, owners),
    }


def edit_objective(command):
    project, key = command.get("project"), command.get("id")
    if not all(isinstance(value, str) and value for value in (project, key)):
        raise ValueError("Choose a project and objective.")
    action = command.get("action")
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
            elif action == "model":
                model = command.get("model")
                if not isinstance(model, str) or len(model) > 120 or any(ord(char) < 32 for char in model):
                    raise ValueError("Enter a model name of up to 120 characters.")
                if command.get("previousModel") != item["model"]:
                    raise ValueError("The assigned model changed. Review the current model and try again.")
                db.execute("""
                    UPDATE objectives SET model=?, updated_at_ms=? WHERE project_id=? AND id=?
                """, (model.strip() or None, now, project, key))
            else:
                raise ValueError("Unknown objective action.")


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
        if urlsplit(self.path).path != "/api/objectives":
            self.send_error(404)
            return
        if not self.local_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            self.send_json(403, {"message": "Open AgentDash locally to edit objectives."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < length <= 4096:
                raise ValueError
            command = json.loads(self.rfile.read(length))
            if not isinstance(command, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            self.send_json(400, {"message": "Invalid objective update."})
            return
        try:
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
