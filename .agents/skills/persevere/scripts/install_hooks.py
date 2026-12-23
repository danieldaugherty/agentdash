"""Register AgentDash and Persevere hooks in a user's Codex hooks.json."""

import json
import os
from pathlib import Path
import shlex
import sys
import tempfile

from review import RESET_EVENTS, STOP_EVENTS


def read_existing(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def install_hooks(path, review_script, pause_script):
    path = path.expanduser().resolve()
    original = read_existing(path)
    config = json.loads(original) if original is not None else {}
    if not isinstance(config, dict) or not isinstance(config.setdefault("hooks", {}), dict):
        raise ValueError("Expected a JSON object with a hooks object.")

    review = shlex.join(["python3", "-B", str(review_script), "hook"])
    pause = shlex.join(["python3", "-B", str(pause_script)])
    commands = [(event, review) for event in (*RESET_EVENTS, *STOP_EVENTS)]
    commands.extend((event, pause) for event in ("PostToolUse", *STOP_EVENTS))
    added = False
    for event, command in commands:
        handler = {"type": "command", "command": command, "timeout": 3}
        groups = config["hooks"].setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"Expected a list of hook groups for {event}.")
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                raise ValueError(f"Invalid hook group for {event}.")
        if {"hooks": [handler]} not in groups:
            groups.append({"hooks": [handler]})
            added = True

    if not added:
        print(f"AgentDash and Persevere hooks already registered in {path}")
        return

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        pending = Path(file.name)
        try:
            json.dump(config, file, indent=2, ensure_ascii=False)
            file.write("\n")
            file.close()
            if read_existing(path) != original:
                raise ValueError("The hook configuration changed while installing. Run the installer again.")
            os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)
    print(f"Registered AgentDash and Persevere hooks in {path}. Review them with /hooks in Codex.")


if __name__ == "__main__":
    try:
        install_hooks(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
    except (OSError, ValueError) as error:
        sys.exit(f"Could not register AgentDash and Persevere hooks in {sys.argv[1]}: {error}")
