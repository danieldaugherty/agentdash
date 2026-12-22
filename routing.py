"""Store and resolve per-project subagent settings."""

from functools import lru_cache
import json
from pathlib import Path
from shutil import which
import subprocess

REASONING = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")
LEGACY_FIELDS = {
    "title": "The objective title contains",
    "objective": "The objective ID is",
    "note": "The objective note contains",
    "priority": "The numeric priority is at most",
    "agent": "The planned subagent name is",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS project_routing (
    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    policy TEXT NOT NULL
)
"""


def model_options(catalog):
    models = catalog.get("models") if isinstance(catalog, dict) else None
    if not isinstance(models, list):
        return []
    options = {}
    for entry in models:
        if not isinstance(entry, dict) or entry.get("visibility", "list") != "list":
            continue
        slug = entry.get("slug")
        if not isinstance(slug, str) or not 0 < len(slug) <= 120 or any(ord(char) < 32 for char in slug):
            continue
        label = entry.get("display_name")
        levels = entry.get("supported_reasoning_levels")
        reasoning = None
        if isinstance(levels, list):
            reasoning = list(dict.fromkeys(
                level["effort"] for level in levels
                if isinstance(level, dict) and level.get("effort") in REASONING
            ))
        options.setdefault(slug, {
            "id": slug, "name": label if isinstance(label, str) and label else slug,
            "reasoning": reasoning,
        })
    return list(options.values())


@lru_cache(maxsize=4)
def cached_models(path, _modified, _size):
    return parse_models(path.read_bytes())


@lru_cache(maxsize=2)
def bundled_models(executable, _modified):
    try:
        output = subprocess.run(
            [executable, "debug", "models", "--bundled"], check=True, capture_output=True, timeout=3,
        )
        return parse_models(output.stdout)
    except (OSError, subprocess.SubprocessError):
        return []


def codex_models(codex_home):
    path = codex_home / "models_cache.json"
    try:
        stat = path.stat()
        models = cached_models(path, stat.st_mtime_ns, stat.st_size)
        if models:
            return models
    except OSError:
        pass
    executable = which("codex")
    if executable:
        try:
            return bundled_models(executable, Path(executable).stat().st_mtime_ns)
        except OSError:
            pass
    return []


def parse_models(source):
    try:
        return model_options(json.loads(source))
    except ValueError:
        return []


def supported_effort(models, model, effort):
    levels = next((entry["reasoning"] for entry in models if entry["id"] == model), None)
    return not effort or levels is None or effort in levels


def verify_effort(settings, models, fallback_model=""):
    model = settings["model"] or fallback_model
    if not supported_effort(models, model, settings["reasoning"]):
        raise ValueError(f"Choose a supported reasoning level for {model}.")


def condition_text(rule):
    if "condition" in rule:
        return rule["condition"]
    clauses = []
    for item in rule.get("conditions", []):
        label = LEGACY_FIELDS[item["field"]]
        value = item["value"] if item["field"] == "priority" else f'“{item["value"]}” (case-insensitive)'
        clauses.append(f"{label} {value}")
    if len(clauses) <= 1:
        return "".join(clauses)
    return "All of the following apply.\n" + "\n".join(f"- {clause}" for clause in clauses)


def read_policy(db, project):
    row = db.execute("SELECT revision, policy FROM project_routing WHERE project_id=?", (project,)).fetchone()
    empty = {"model": "", "reasoning": ""}
    policy = {"revision": 0, "default": empty, "rules": []}
    if row:
        stored = json.loads(row["policy"])
        policy.update(default=stored["default"], rules=stored["rules"], revision=row["revision"])
        for rule in policy["rules"]:
            rule["condition"] = condition_text(rule)
            rule.pop("conditions", None)
        for settings in (policy["default"], *policy["rules"]):
            if settings["reasoning"] not in ("", *REASONING):
                settings["reasoning"] = ""
    return policy


def configuration(value):
    if not isinstance(value, dict):
        raise ValueError("Provide model and reasoning settings.")
    model, reasoning = value.get("model"), value.get("reasoning")
    if not isinstance(model, str) or len(model) > 120 or any(ord(char) < 32 for char in model):
        raise ValueError("Use a model name of up to 120 characters.")
    if not isinstance(reasoning, str) or reasoning not in ("", *REASONING):
        raise ValueError("Select a reasoning level.")
    return {"model": model.strip(), "reasoning": reasoning}


def clean_rules(rules, models, default_model):
    if not isinstance(rules, list) or len(rules) > 20:
        raise ValueError("Use up to 20 conditional rules.")
    result = []
    for index, rule in enumerate(rules, 1):
        try:
            settings = configuration(rule)
            verify_effort(settings, models, default_model)
            if not any(settings.values()):
                raise ValueError("Choose a model or reasoning level.")
            text = rule.get("condition")
            if not isinstance(text, str) or not text.strip() or len(text) > 2000 or "\x00" in text:
                raise ValueError("Enter a condition of up to 2,000 characters.")
            result.append({**settings, "condition": text.strip()})
        except ValueError as error:
            raise ValueError(f"Rule {index}. {error}") from error
    return result


def save_policy(db, project, body, models=()):
    original = read_policy(db, project)
    revision = body.get("revision")
    if type(revision) is not int or revision != original["revision"]:
        raise ValueError("These settings changed in another window. Reload saved settings and try again.")
    defaults = configuration(body.get("default"))
    verify_effort(defaults, models)
    policy = {"default": defaults, "rules": clean_rules(body.get("rules"), models, defaults["model"])}
    revision += 1
    db.execute("""
        INSERT INTO project_routing (project_id, revision, policy) VALUES (?, ?, ?)
        ON CONFLICT(project_id) DO UPDATE SET revision=excluded.revision, policy=excluded.policy
    """, (project, revision, json.dumps(policy)))
    return {"revision": revision, **policy}


def resolve_policy(policy, objective, rule_number=0, models=()):
    settings = policy["default"].copy()
    if not 0 <= rule_number <= len(policy["rules"]):
        raise ValueError("Choose an existing rule number, or use 0 for the defaults.")
    if rule_number:
        rule = policy["rules"][rule_number - 1]
        settings["model"] = rule["model"] or settings["model"]
        settings["reasoning"] = rule["reasoning"] or settings["reasoning"]
    model = objective["model"] or settings["model"] or None
    assigned = objective["reasoning"] if "reasoning" in objective.keys() else None
    effort = next(
        (value for value in (assigned, settings["reasoning"], policy["default"]["reasoning"])
         if value and supported_effort(models, model, value)),
        None,
    )
    return {
        "model": model,
        "reasoning": effort,
        "matched_rule": rule_number or None,
        "objective_model_override": bool(objective["model"]),
    }
