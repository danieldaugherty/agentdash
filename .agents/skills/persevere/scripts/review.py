"""Review a proposed task stop and bridge the result to Codex lifecycle hooks."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

PROJECT = str(Path(__file__).resolve().parents[4])
STOP_EVENTS = ("Stop", "SubagentStop")
RESET_EVENTS = ("UserPromptSubmit", "SubagentStart", "Interrupt")
CONTINUE_REASON = (
    "$persevere is active. Review the requested outcome, pass your stopping justification "
    "and every outstanding requirement to the skill's review helper, and keep working "
    "if any authorized step can advance the task."
)


def text(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Provide a nonempty {key}.")
    return value.strip()


def payload():
    value = json.load(sys.stdin)
    if not isinstance(value, dict):
        raise ValueError("Provide a JSON object.")
    return value


def unfinished_objectives(project):
    script = Path(PROJECT) / "objectives.py"
    result = subprocess.run(
        [sys.executable, "-B", str(script), "--project", project, "list"],
        capture_output=True, text=True,
    )
    if result.returncode:
        raise ValueError(f"Could not read AgentDash project {project}. {result.stderr.strip()}")
    return [item for item in json.loads(result.stdout) if item["state"] != "complete"]


def review(report):
    text(report, "justification")
    outstanding = report.get("outstanding")
    if not isinstance(outstanding, list):
        raise ValueError("Provide outstanding as an array, empty when the task is complete.")
    actionable = []
    reported = set()
    reported_blockers = set()
    paused = []
    blocked = []
    for item in outstanding:
        if not isinstance(item, dict):
            raise ValueError("Each outstanding item must be a JSON object.")
        work = text(item, "work")
        objective = None
        if "objective_id" in item:
            objective = text(item, "objective_id")
            reported.add(objective)
        blocker = item.get("blocker")
        if blocker is None:
            action = {"work": work, "next_step": text(item, "next_step")}
            if objective:
                action["objective_id"] = objective
            actionable.append(action)
        else:
            if not isinstance(blocker, dict):
                raise ValueError("Provide blocker as an object with reason and requires.")
            text(blocker, "reason")
            text(blocker, "requires")
            if objective:
                reported_blockers.add(objective)
    if "roadmap_project" in report:
        project = text(report, "roadmap_project")
        agent = agent_id()
        for item in unfinished_objectives(project):
            objective_id = item["id"]
            if item["state"] == "blocked":
                blocked.append({"objective_id": objective_id, "work": item["title"], "reason": item["blocked_reason"]})
            elif item.get("pause"):
                actionable = [action for action in actionable if action.get("objective_id") != objective_id]
                pause_action = {"objective_id": objective_id, "work": item["title"]}
                if agent and item["owner_id"] == agent and item["state"] == "working" and item["started_at_ms"] is not None:
                    actionable.append({
                        **pause_action, "next_step": "Finish the current safe step and record an AgentDash checkpoint.",
                    })
                else:
                    paused.append({
                        **pause_action, "requires": "The user must resume the paused work in AgentDash.",
                    })
            elif objective_id in reported_blockers:
                actionable.append({
                    "objective_id": objective_id, "work": item["title"],
                    "next_step": "Save the reported blocker on this objective with AgentDash before stopping.",
                })
            elif objective_id not in reported:
                actionable.append({
                    "objective_id": objective_id, "work": item["title"],
                    "next_step": "Check this objective and advance it or report its concrete blocker.",
                })
    if actionable:
        return {"decision": "continue", "actionable": actionable}
    if paused or blocked:
        result = {"decision": "blocked"}
        if paused:
            result["paused"] = paused
        if blocked:
            result["blocked"] = blocked
        return result
    return {"decision": "blocked" if outstanding else "complete"}


def store_path():
    default = Path.home() / ".local" / "state" / "persevere" / "reviews.sqlite"
    return Path(os.environ.get("PERSEVERE_DB", default)).expanduser()


def open_store():
    path = store_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=3)
    db.execute("""
        CREATE TABLE IF NOT EXISTS active (
            project TEXT NOT NULL,
            agent TEXT NOT NULL,
            review TEXT,
            PRIMARY KEY (project, agent)
        )
    """)
    return db


def agent_id():
    return os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")


def set_review(agent, decision=None):
    if not agent:
        return
    result = decision if decision in ("complete", "blocked") else None
    with closing(open_store()) as db, db:
        db.execute("""
            INSERT INTO active (project, agent, review) VALUES (?, ?, ?)
            ON CONFLICT(project, agent) DO UPDATE SET review=excluded.review
        """, (PROJECT, agent, result))


def handle_hook(event):
    name = event.get("hook_event_name")
    if name not in (*STOP_EVENTS, *RESET_EVENTS) or not store_path().is_file():
        return {}
    agent = event.get("agent_id") or event.get("session_id")
    if not isinstance(agent, str) or not agent:
        return {}
    with closing(open_store()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT review FROM active WHERE project=? AND agent=?", (PROJECT, agent)).fetchone()
        if row is None:
            return {}
        decision = row[0] if name in STOP_EVENTS else None
        if decision == "complete":
            db.execute("DELETE FROM active WHERE project=? AND agent=?", (PROJECT, agent))
        else:
            db.execute("UPDATE active SET review=NULL WHERE project=? AND agent=?", (PROJECT, agent))
        if name in STOP_EVENTS and decision not in ("complete", "blocked"):
            return {"decision": "block", "reason": CONTINUE_REASON}
        return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "review", "hook"))
    args = parser.parse_args()
    try:
        if args.command == "start":
            agent = agent_id()
            set_review(agent)
            result = {"active": True, "codex_identity_available": bool(agent)}
        elif args.command == "review":
            agent = agent_id()
            result = review(payload())
            set_review(agent, result["decision"])
        else:
            result = handle_hook(payload())
    except (ValueError, OSError, sqlite3.Error) as error:
        if args.command == "hook":
            print(json.dumps({"systemMessage": f"Persevere could not check the stop review: {error}"}))
            return
        if args.command == "review":
            # A failed review cannot leave an earlier approval available to the hook.
            try:
                set_review(agent_id())
            except (OSError, sqlite3.Error):
                pass
        parser.exit(2, f"Persevere: {error}\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
