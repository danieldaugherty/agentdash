"""Deliver AgentDash pause requests at Codex tool and stop boundaries."""

from contextlib import closing
import json
from pathlib import Path
import shlex
import sqlite3
import sys

OBJECTIVES = Path(__file__).resolve().parents[4] / "objectives.py"
sys.path.insert(0, str(OBJECTIVES.parent))
from objectives import db_uri, store_path

EVENTS = ("PostToolUse", "Stop", "SubagentStop")


def pending_checkpoints(agent):
    path = store_path()
    if not path.is_file():
        return []
    with closing(sqlite3.connect(db_uri(path), uri=True, timeout=0.25)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] < 7:
            return []
        return db.execute("""
            SELECT o.project_id, o.id
            FROM objectives o
            LEFT JOIN project_pause p ON p.project_id = o.project_id
            WHERE o.owner_id = ? AND o.state = 'working' AND o.started_at_ms IS NOT NULL
              AND (o.paused_at_ms IS NOT NULL OR p.paused_at_ms IS NOT NULL)
            ORDER BY o.project_id, o.priority, o.id
        """, (agent,)).fetchall()


def handle_hook(event):
    name = event.get("hook_event_name")
    if name not in EVENTS or (name != "PostToolUse" and event.get("stop_hook_active")):
        return {}
    agent = event.get("agent_id")
    if name != "SubagentStop" and not event.get("agent_type") and agent is None:
        agent = event.get("session_id")
    if not isinstance(agent, str) or not agent:
        return {}
    checkpoints = pending_checkpoints(agent)
    if not checkpoints:
        return {}
    commands = [
        shlex.join(["python3", "-B", str(OBJECTIVES), "--project", project, "checkpoint", objective])
        + ' --note "<what was saved, verification, and the next step>"'
        for project, objective in checkpoints
    ]
    message = (
        "The user requested an AgentDash pause for the objectives below. "
        "At the next safe stopping point, save progress and checkpoint each affected objective. "
        "If your current step finished and verified the whole objective, mark it complete. "
        "If the pause has been lifted, reread the objective before resuming. "
        "Continue with other ready work within the user's request, or report the pause and end the turn.\n"
        + "\n".join(commands)
    )
    if name == "PostToolUse":
        return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": message}}
    return {"decision": "block", "reason": message}


def main():
    try:
        event = json.load(sys.stdin)
        result = handle_hook(event) if isinstance(event, dict) else {}
    except (OSError, ValueError, sqlite3.Error):
        result = {}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
