# Skill evals

A/B evals for `skills/conduktor`. Claude Code runs with only `Read,Glob,Grep,Skill`, `--setting-sources project` and `--strict-mcp-config`, in a temp workspace that holds the skill from a git ref (`WORKTREE` for uncommitted edits, `none` for no skill). `--decoys` adds competing Kafka, Helm and Terraform skills, so triggering is not free.

## Rules for cases

The oracle is the product, never the skill text. A case written from a diff only checks that the skill repeats the diff, and a wrong diff then scores as a win. That happened with `convert_json`: the first version of these evals scored "removed in 3.24" as PASS, but Gateway 3.24.0 still accepts it.

- Every `must_match` / `must_not_match` item carries `evidence`: the tag, file and line, or the command run, that makes the expected fact true.
- Every case has `fixtures.pass` and `fixtures.fail` answers. `--selftest` grades them offline before any model call, and the run aborts if a grader accepts a bad answer or rejects a good one.
- Keep the `regression` cases (the 2026-09 safety scenarios). A refresh that only adds `delta` cases can't see what it broke.
- Don't put the expected fact in the prompt. An answer that echoes the question then passes the check.

## What a run reports

- Per (ref, case): passes over `--repeat` samples (default 3), and how many runs used the skill. `~` marks a cell that passed on some samples only.
- Execution checks on the answer:
  - every `conduktor` command in a shell block runs offline with no credentials (`--cli-bin`) and must fail only on the missing base URL;
  - Gateway values go through `helm template`;
  - HCL goes through `terraform validate` (`--terraform`).

## Usage

```bash
python3 evals/run.py --selftest                                   # graders only, no model calls
python3 evals/run.py --refs main WORKTREE --decoys \
  --cli-bin "$(command -v conduktor)" --terraform --save /tmp/eval.json
python3 evals/run.py --refs none main --tag regression --repeat 5
```

Requires `claude`, Python 3.10+, `helm` with the `conduktor` repo added (or `--no-helm`), and `terraform` for `--terraform`. `--cli-bin` must point at the CLI version the skill claims, not whatever is on `PATH`. The script strips `CDK_*` variables before it calls `claude` or the CLI.
