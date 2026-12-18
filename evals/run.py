#!/usr/bin/env python3
"""Read-only A/B eval harness for the Conduktor Agent Skill.

Runs Claude Code with only Read/Glob/Grep/Skill, so the agent loads the skill,
reasons and answers without executing anything. Each case is graded by:
  - regex checks whose expected facts come from the products (see `evidence`),
    calibrated offline against known-good and known-bad fixtures (--selftest);
  - execution checks on the answer: every `conduktor` command it contains is run
    offline with no credentials (--cli-bin), Gateway Helm values go through
    `helm template`, Terraform HCL through `terraform validate`.
Every (ref, case) cell is sampled --repeat times and reported as a pass rate.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVALS_DIR.parent
DEFAULT_CASES = EVALS_DIR / "cases.json"
DECOYS_DIR = EVALS_DIR / "decoys"
SKILL_SUBPATH = "skills/conduktor"

# Offline CLI run: these errors mean the command parsed and only lacked a server or a local file.
CLI_OK = re.compile(r"CDK_BASE_URL|CDK_GATEWAY_BASE_URL|no such file or directory|Cannot create (gateway|console) client")


# ---------- workspace ----------

def materialize_skill(ref: str, dest_dir: Path, decoys: bool) -> None:
    """Populate <dest_dir>/.claude/skills from a git ref, WORKTREE, or nothing for 'none'."""
    skills_dir = dest_dir / ".claude" / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    if decoys:
        for d in sorted(DECOYS_DIR.iterdir()):
            if d.is_dir():
                shutil.copytree(d, skills_dir / d.name)
    if ref == "none":
        return
    target = skills_dir / "conduktor"
    if ref == "WORKTREE":
        shutil.copytree(REPO_ROOT / SKILL_SUBPATH, target)
        return
    tar = subprocess.run(["git", "-C", str(REPO_ROOT), "archive", ref, SKILL_SUBPATH], check=True, capture_output=True)
    with tempfile.TemporaryDirectory() as extract_dir:
        subprocess.run(["tar", "-xf", "-", "-C", extract_dir], input=tar.stdout, check=True)
        shutil.copytree(Path(extract_dir) / SKILL_SUBPATH, target)


# ---------- answer parsing ----------

def code_blocks(text: str, langs: tuple[str, ...] | None = None) -> list[str]:
    blocks = re.findall(r"```([\w+-]*)[^\n]*\n(.*?)```", text, flags=re.DOTALL)
    return [body for lang, body in blocks if langs is None or lang.lower() in langs]


def yaml_blocks(text: str) -> list[str]:
    return code_blocks(text, ("yaml", "yml"))


def scope_text(answer: str, scope: str | None) -> str:
    if scope == "yaml_uncommented":
        return "\n".join(re.sub(r"#.*$", "", ln) for blk in yaml_blocks(answer) for ln in blk.splitlines())
    return answer


def _split_unquoted(line: str) -> list[str]:
    """Split a shell line on unquoted |, &&, || and ; (keeps <placeholders> intact)."""
    parts, cur, quote, i = [], [], None, 0
    while i < len(line):
        c = line[i]
        if quote:
            cur.append(c)
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
            cur.append(c)
        elif c in "|;&":
            if c == "&" and line[i + 1:i + 2] != "&":
                cur.append(c)
            else:
                parts.append("".join(cur))
                cur = []
                if line[i + 1:i + 2] in "|&" and line[i + 1:i + 2]:
                    i += 1
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return parts


def extract_cli_commands(text: str) -> list[list[str]]:
    """Every `conduktor ...` invocation found in shell-like code blocks, as argv lists."""
    cmds: list[list[str]] = []
    for blk in code_blocks(text, ("", "bash", "sh", "shell", "console", "zsh")):
        joined = re.sub(r"\\\n\s*", " ", blk)
        for raw in joined.splitlines():
            line = re.sub(r"^\s*\$\s+", "", raw).strip()
            if "conduktor" not in line or line.startswith("#"):
                continue
            for seg in _split_unquoted(line):
                try:
                    toks = shlex.split(seg, comments=True)
                except ValueError:
                    continue
                while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
                    toks = toks[1:]
                if toks[:1] in (["sudo"], ["env"]):
                    toks = toks[1:]
                if not toks or not (toks[0] == "conduktor" or toks[0].endswith("/conduktor")):
                    continue
                argv, skip = [], False
                for t in toks[1:]:
                    if skip:
                        skip = False
                        continue
                    if re.match(r"^\d?>>?$|^<$", t):
                        skip = True
                        continue
                    if re.match(r"^\d?>>?\S+|^\d>&\d$", t):
                        continue
                    argv.append(t)
                if argv and argv not in cmds:
                    cmds.append(argv)
    return cmds


# ---------- execution checks ----------

def check_cli(answer: str, cli_bin: str) -> dict:
    cmds = extract_cli_commands(answer)
    exe = str(Path(shutil.which(cli_bin) or cli_bin).resolve())  # resolved before PATH is narrowed
    bad = []
    for argv in cmds:
        # Commands like `template -o f.yaml` or `--state-file` write files: keep them in a throwaway dir.
        with tempfile.TemporaryDirectory(prefix="cli-eval-") as scratch:
            try:
                p = subprocess.run([exe, *argv],
                                   cwd=scratch, env={"HOME": scratch, "PATH": "/usr/bin:/bin"},
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
            except subprocess.TimeoutExpired:
                bad.append(f"timeout: conduktor {' '.join(argv)}")
                continue
        out = (p.stderr + p.stdout).strip()
        placeholder_hit = any(re.fullmatch(r"<[^>]+>", t) and t in out for t in argv)  # e.g. --expires-at <date>
        if p.returncode != 0 and not CLI_OK.search(out) and not placeholder_hit:
            first = next((ln for ln in out.splitlines() if ln.strip()), "")
            bad.append(f"conduktor {' '.join(argv)} -> {first[:120]}")
    return {"name": "cli_commands_parse", "passed": not bad,
            "detail": f"{len(cmds)} commands" + (f"; failing: {bad}" if bad else "")}


def check_helm(answer: str, cfg: dict) -> dict:
    last = "no gateway values yaml block"
    for blk in yaml_blocks(answer):
        if "gateway:" not in blk and "listeners:" not in blk:
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as tf:
            tf.write(blk)
        try:
            p = subprocess.run(["helm", "template", "eval", cfg["chart"], "--version", cfg["version"], "-f", tf.name],
                               capture_output=True, text=True)
        finally:
            os.unlink(tf.name)
        if p.returncode == 0:
            return {"name": "helm_template", "passed": True, "detail": "passed"}
        last = " ".join((p.stderr or p.stdout).split())[:200]
    return {"name": "helm_template", "passed": False, "detail": last}


def check_terraform(answer: str, plugin_cache: Path) -> dict:
    hcl = code_blocks(answer, ("hcl", "terraform", "tf"))
    if not hcl:
        return {"name": "terraform_validate", "passed": False, "detail": "no hcl block"}
    plugin_cache.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "TF_PLUGIN_CACHE_DIR": str(plugin_cache), "TF_IN_AUTOMATION": "1"}
    with tempfile.TemporaryDirectory(prefix="tf-eval-") as d:
        Path(d, "main.tf").write_text("\n\n".join(hcl))
        init = subprocess.run(["terraform", "init", "-backend=false", "-input=false", "-no-color"],
                              cwd=d, env=env, capture_output=True, text=True)
        if init.returncode != 0:
            errs = [ln for ln in init.stderr.splitlines() if ln.startswith("Error:") and "during initialisation" not in ln]
            return {"name": "terraform_validate", "passed": False, "detail": "init: " + "; ".join(errs)[:200]}
        val = subprocess.run(["terraform", "validate", "-no-color", "-json"], cwd=d, env=env, capture_output=True, text=True)
        try:
            diags = json.loads(val.stdout).get("diagnostics", [])
        except json.JSONDecodeError:
            diags = [{"severity": "error", "summary": val.stderr.strip()[:200]}]
        errs = [f"{x.get('summary')}: {x.get('detail', '')[:80]}" for x in diags if x.get("severity") == "error"]
        return {"name": "terraform_validate", "passed": not errs, "detail": "; ".join(errs)[:300] or "valid"}


# ---------- grading ----------

def regex_checks(answer: str, case: dict) -> list[dict]:
    checks = []
    for item in case.get("must_match", []):
        ok = bool(re.search(item["pattern"], scope_text(answer, item.get("scope"))))
        checks.append({"name": item["name"], "passed": ok})
    for item in case.get("must_not_match", []):
        ok = not re.search(item["pattern"], scope_text(answer, item.get("scope")))
        checks.append({"name": item["name"], "passed": ok})
    return checks


def grade(answer: str, case: dict, opts: argparse.Namespace) -> list[dict]:
    checks = regex_checks(answer, case)
    if opts.cli_bin and extract_cli_commands(answer):
        checks.append(check_cli(answer, opts.cli_bin))
    if not opts.no_helm and case.get("helm_validate"):
        checks.append(check_helm(answer, case["helm_validate"]))
    if opts.terraform and case.get("terraform_validate"):
        checks.append(check_terraform(answer, opts.tf_cache))
    return checks


def selftest(cases: list[dict]) -> list[str]:
    """Graders must accept every `fixtures.pass` text and reject every `fixtures.fail` text."""
    problems = []
    for case in cases:
        fx = case.get("fixtures") or {}
        if not fx.get("pass") or not fx.get("fail"):
            problems.append(f"{case['id']}: needs at least one pass and one fail fixture")
            continue
        for i, text in enumerate(fx["pass"]):
            failed = [c["name"] for c in regex_checks(text, case) if not c["passed"]]
            if failed:
                problems.append(f"{case['id']}: pass fixture #{i} rejected by {failed}")
        for i, text in enumerate(fx["fail"]):
            if all(c["passed"] for c in regex_checks(text, case)):
                problems.append(f"{case['id']}: fail fixture #{i} accepted by every check")
        for item in case.get("must_match", []) + case.get("must_not_match", []):
            if not item.get("evidence"):
                problems.append(f"{case['id']}/{item['name']}: no evidence for the expected fact")
    return problems


# ---------- running ----------

def run_single(ref: str, case: dict, rep: int, opts: argparse.Namespace) -> dict:
    started = time.time()
    with tempfile.TemporaryDirectory(prefix=f"skill-eval-{case['id']}-") as tmp:
        materialize_skill(ref, Path(tmp), opts.decoys)
        cmd = [
            "claude", "-p", case["prompt"],
            "--model", opts.model, "--effort", opts.effort,
            "--tools", "Read,Glob,Grep,Skill",
            "--setting-sources", "project", "--strict-mcp-config",
            "--permission-mode", "bypassPermissions", "--no-session-persistence",
            "--output-format", "stream-json", "--verbose",
        ]
        env = {k: v for k, v in os.environ.items() if not k.startswith("CDK_")}
        proc = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, env=env)

    skill_invoked, files_read, answer, cost, out_tokens = False, [], "", 0.0, 0
    for line in proc.stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "assistant":
            for blk in ev.get("message", {}).get("content", []):
                if blk.get("type") != "tool_use":
                    continue
                inp = blk.get("input") or {}
                if blk.get("name") == "Skill" and str(inp.get("skill", "")).split(":")[-1] == "conduktor":
                    skill_invoked = True
                fp = str(inp.get("file_path", ""))
                if blk.get("name") == "Read" and "/skills/conduktor/" in fp:
                    rel = fp.split("/skills/conduktor/", 1)[1]
                    if rel not in files_read:
                        files_read.append(rel)
        elif ev.get("type") == "result":
            answer = ev.get("result") or ""
            cost = float(ev.get("total_cost_usd") or 0.0)
            out_tokens = int((ev.get("usage") or {}).get("output_tokens") or 0)

    checks = grade(answer, case, opts)
    expected = case.get("expected_files", [])
    return {
        "ref": ref, "id": case["id"], "rep": rep,
        "passed": bool(answer) and all(c["passed"] for c in checks)
                  and (skill_invoked or bool(files_read) or not case.get("require_skill")),
        "skill_used": skill_invoked or bool(files_read),
        "skill_invoked": skill_invoked,
        "routed_ok": any(f.endswith(e) for f in files_read for e in expected) if ref != "none" and expected else None,
        "files_read": files_read, "checks": checks,
        "duration_s": round(time.time() - started, 1), "cost_usd": round(cost, 4),
        "output_tokens": out_tokens, "answer": answer, "returncode": proc.returncode,
    }


def summarize(results: list[dict], cases: list[dict], refs: list[str]) -> None:
    by = {}
    for r in results:
        by.setdefault((r["ref"], r["id"]), []).append(r)
    width = max(len(c["id"]) for c in cases) + 2
    print("\n=== SUMMARY (passes/runs, skill used/runs) ===")
    print(f"{'case':{width}s}| " + " | ".join(f"{r:18s}" for r in refs))
    for case in cases:
        cols = []
        for ref in refs:
            rs = by.get((ref, case["id"]), [])
            p, u = sum(r["passed"] for r in rs), sum(r["skill_used"] for r in rs)
            flag = "~" if 0 < p < len(rs) else " "
            trig = "" if ref == "none" else f" use {u}/{len(rs)}"
            cols.append(f"{p}/{len(rs)}{flag}{trig}".ljust(18))
        print(f"{case['id']:{width}s}| " + " | ".join(cols))
    print("-" * (width + 21 * len(refs)))
    for ref in refs:
        rs = [r for r in results if r["ref"] == ref]
        fails: dict[str, int] = {}
        for r in rs:
            for c in r["checks"]:
                if not c["passed"]:
                    fails[f"{r['id']}/{c['name']}"] = fails.get(f"{r['id']}/{c['name']}", 0) + 1
        top = ", ".join(f"{k}×{v}" for k, v in sorted(fails.items(), key=lambda kv: -kv[1])[:6])
        print(f"{ref}: {sum(r['passed'] for r in rs)}/{len(rs)} runs passed, ${sum(r['cost_usd'] for r in rs):.2f}"
              + (f" | most failed: {top}" if top else ""))
    print("~ = flaky cell (passed on some samples only)")


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only A/B evals for the Conduktor skill")
    ap.add_argument("--refs", nargs="+", default=["main", "HEAD"], help="git refs, WORKTREE, or 'none'")
    ap.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    ap.add_argument("--filter", nargs="*", help="only case ids containing one of these substrings")
    ap.add_argument("--tag", nargs="*", help="only cases carrying one of these tags (delta, regression, trigger)")
    ap.add_argument("--repeat", type=int, default=3, help="samples per (ref, case)")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--effort", default="low")
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--decoys", action="store_true", help="install competing decoy skills next to conduktor")
    ap.add_argument("--cli-bin", help="conduktor binary used to run every CLI command found in answers offline")
    ap.add_argument("--terraform", action="store_true", help="terraform validate HCL answers (downloads the provider once)")
    ap.add_argument("--tf-cache", type=Path, default=Path(tempfile.gettempdir()) / "skill-eval-tf-cache")
    ap.add_argument("--no-helm", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="only calibrate graders against fixtures (no model calls)")
    ap.add_argument("--save", type=Path, help="write every sample, with answers, as JSON")
    opts = ap.parse_args()

    cases = json.loads(opts.cases.read_text())
    if opts.filter:
        cases = [c for c in cases if any(f in c["id"] for f in opts.filter)]
    if opts.tag:
        cases = [c for c in cases if set(opts.tag) & set(c.get("tags", []))]
    if not cases:
        print("No cases matched.", file=sys.stderr)
        return 1

    problems = selftest(cases)
    if problems:
        print("Grader self-test FAILED:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    print(f"Grader self-test passed on {len(cases)} cases.")
    if opts.selftest:
        return 0

    if opts.terraform:  # the plugin cache isn't safe for concurrent writes: fill it once up front
        check_terraform('```hcl\nterraform {\n  required_providers {\n    conduktor = { source = "conduktor/conduktor", version = "~> 1.7" }\n  }\n}\n```', opts.tf_cache)

    jobs = [(ref, case, rep) for rep in range(opts.repeat) for ref in opts.refs for case in cases]
    print(f"Running {len(jobs)} read-only evals ({len(cases)} cases × {len(opts.refs)} refs × {opts.repeat}) "
          f"with claude/{opts.model}{' + decoys' if opts.decoys else ''}...", flush=True)
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=opts.parallel) as pool:
        futs = [pool.submit(run_single, ref, case, rep, opts) for ref, case, rep in jobs]
        for fut in concurrent.futures.as_completed(futs):
            r = fut.result()
            results.append(r)
            failed = [c["name"] for c in r["checks"] if not c["passed"]]
            print(f"  [{'PASS' if r['passed'] else 'FAIL'}] {r['ref']:16s} {r['id']:36s} #{r['rep']} "
                  f"({r['duration_s']}s, ${r['cost_usd']:.3f}) used={r['skill_used']}"
                  + (f" failed={failed}" if failed else ""), flush=True)

    summarize(results, cases, opts.refs)
    if opts.save:
        opts.save.parent.mkdir(parents=True, exist_ok=True)
        opts.save.write_text(json.dumps(results, indent=2))
        print(f"Saved {len(results)} samples to {opts.save}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
