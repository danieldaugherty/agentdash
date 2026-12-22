---
name: persevere
description: Stay on an agent task until its requested outcome is verified or a concrete blocker requires outside intervention. Use when asked to persevere or work in persistent mode, and review each proposed stop while active.
---

# Persevere

At activation, run `python3 <skill-dir>/scripts/review.py start` once for the current task. Resolve `<skill-dir>` to the directory containing this file. The review remains required on follow-ups to this task.

Before every proposed final answer or pause, compare the requested deliverables and verification criteria with actual results. Run the review helper with a JSON object on standard input:

```sh
python3 <skill-dir>/scripts/review.py review <<'JSON'
{
  "justification": "Both requested changes are implemented. The focused integration test and the existing suite passed.",
  "outstanding": []
}
JSON
```

Include each unfinished requirement in `outstanding`. Use `work` and `next_step` for work you can still advance. For a genuinely blocked item, use `work` and a `blocker` object with `reason` (what specifically prevents progress) and `requires` (the input, access, permission, or external action needed). State what you tried in the justification.

- **continue** means take the next authorized step, including independent work while a blocker is pending. Run the review again before stopping. Time spent, a failed first attempt, or a suggested next step you can perform yourself are reasons to keep working.
- **complete** requires an empty outstanding list and concrete completion evidence in the justification. Report the result and any relevant verification.
- **blocked** requires a concrete blocker for every outstanding requirement. Report what is finished, what remains and exactly what would let you resume.

Use your judgment to verify the report against the actual task. The helper checks the submitted structure. Respect a user's direction to pause or stop, and preserve permission and safety limits.

The project ships optional Codex hooks that require a fresh review for activated tasks. The user can review and trust them with `/hooks` in a trusted project. The review helper also works when hooks are unavailable.
