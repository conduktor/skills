# Skill Evals

Read-only A/B evaluation harness for `skills/conduktor`.

It runs Claude Code in **strict read-only mode** (`--tools Read,Glob,Grep,Skill`, `--setting-sources project`, `--strict-mcp-config`) in an isolated temp workspace populated from any git ref (or `none` for a no-skill baseline). The agent never executes commands or modifies files — it only discovers/reads the skill, reasons, and outputs its answer.

## What it measures

1. **Trigger & routing:** whether the agent invokes `conduktor` and reads the right reference / use-case file from `SKILL.md`.
2. **Reasoning & guidance accuracy:** deterministic `must_match` / `must_not_match` checks on the agent's answer.
3. **Offline artifact checks (optional):** validates extracted YAML blocks locally (e.g. `helm template`) without the agent running anything.

## Usage

```bash
# Compare main vs a PR branch
python3 evals/run.py --refs main chore/refresh-2026-12

# Include a no-skill baseline and save full answers
python3 evals/run.py --refs none main WORKTREE --save /tmp/eval-report.json

# Run a subset of cases
python3 evals/run.py --refs main WORKTREE --filter helm-gateway cli-state
```

Requires `claude` (Claude Code CLI) and Python 3.10+. Pass `--no-helm` if `helm` isn't installed.
