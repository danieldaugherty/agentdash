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

## Keep a roadmap moving

When asked to work on the objective roadmap, work through the whole requested roadmap. Use `$agentdash` to identify the project and read its current queue when it tracks the roadmap. If the user sets a concurrency limit, keep up to that many objectives in flight. Otherwise aim for up to six independent objectives in flight when parallel delegation is authorized and available. Honor dependency order and lower runtime limits.

As each slot frees up, claim the highest-priority ready objective immediately. Keep the other slots running. If delegation is unavailable, work directly in priority order. Keep reading the current queue and refill slots until the requested roadmap is done or all remaining work is blocked.

When reviewing a stop for an entire AgentDash project roadmap, include `"roadmap_project": "<project-id>"` in the review JSON. Add the objective's `objective_id` to each outstanding item from the project. The helper checks the live project list and returns **continue** if any ready objective was omitted. For a narrower assignment, review the requested objectives only.

Record each tracked objective's blocker with AgentDash's `--state blocked --blocked-reason` before submitting the stop review, including for a single objective. For a full roadmap, the helper asks you to save any blocker reported against an objective that is still ready or working. It includes saved reasons in a blocked roadmap review. Continue with ready work and requeue an objective once its blocker clears.

An AgentDash objective or project pause is a user decision to hold that work. Finish the current safe step and record an AgentDash checkpoint for each affected objective you own before submitting a stop review. For a narrower assignment, report the pause as the blocker and the user resuming work as the required action. For a full roadmap, the helper checks the live pause and asks you to finish any outstanding checkpoints you own. Keep working on other ready objectives in the requested scope.

The AgentDash installer registers optional user-wide Codex hooks for activated tasks. Open a fresh Codex thread in any folder and use `/hooks` to review and trust the Persevere entries. The review helper also works when hooks are unavailable.
