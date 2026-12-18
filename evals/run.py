#!/usr/bin/env python3
"""Read-only A/B eval harness for Conduktor Agent Skills.

Runs Claude Code in strict read-only mode (no Bash/Edit/Write/Web/MCP) so the
agent only loads skills, reasons, and outputs its answer. Compares any git refs
(plus optional 'none' baseline without skills) on trigger routing, regex
assertions, and optional offline artifact validation (e.g. `helm template`).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CASES = Path(__file__).resolve().parent / "cases.json"
SKILL_SUBPATH = "skills/conduktor"


def materialize_skill(ref: str, dest_dir: Path) -> None:
    """Populate <dest_dir>/.claude/skills/conduktor from a git ref, WORKTREE, or skip for 'none'."""
    if ref == "none":
        return
    target = dest_dir / ".claude" / "skills" / "conduktor"
    target.parent.mkdir(parents=True, exist_ok=True)
    if ref == "WORKTREE":
        shutil.copytree(REPO_ROOT / SKILL_SUBPATH, target)
        return
    tar_proc = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "archive", ref, SKILL_SUBPATH],
        check=True,
        capture_output=True,
    )
    with tempfile.TemporaryDirectory() as extract_dir:
        subprocess.run(
            ["tar", "-xf", "-", "-C", extract_dir],
            input=tar_proc.stdout,
            check=True,
        )
        shutil.copytree(Path(extract_dir) / SKILL_SUBPATH, target)


def extract_yaml_blocks(text: str) -> list[str]:
    return re.findall(r"```(?:ya?ml)\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)


def scope_text(answer: str, scope: str | None) -> str:
    if scope == "yaml_uncommented":
        lines = []
        for blk in extract_yaml_blocks(answer):
            for ln in blk.splitlines():
                lines.append(re.sub(r"#.*$", "", ln))
        return "\n".join(lines)
    return answer


def validate_helm_from_response(text: str, cfg: dict) -> tuple[bool, str]:
    blocks = extract_yaml_blocks(text)
    if not blocks:
        return False, "no yaml block found"
    last_err = ""
    for blk in blocks:
        if "gateway:" not in blk and "listeners:" not in blk:
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as tf:
            tf.write(blk)
            tf_path = tf.name
        try:
            proc = subprocess.run(
                [
                    "helm", "template", "eval-release", cfg["chart"],
                    "--version", cfg["version"], "-f", tf_path,
                ],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                return True, "helm template passed"
            last_err = (proc.stderr or proc.stdout).strip().splitlines()[0][:140]
        finally:
            os.unlink(tf_path)
    return False, last_err or "no matching gateway values yaml block"


def run_single(ref: str, case: dict, model: str, effort: str, run_helm: bool) -> dict:
    started = time.time()
    with tempfile.TemporaryDirectory(prefix=f"skill-eval-{case['id']}-") as tmp:
        tmp_path = Path(tmp)
        materialize_skill(ref, tmp_path)

        cmd = [
            "claude", "-p", case["prompt"],
            "--model", model,
            "--effort", effort,
            "--tools", "Read,Glob,Grep,Skill",
            "--setting-sources", "project",
            "--strict-mcp-config",
            "--permission-mode", "bypassPermissions",
            "--no-session-persistence",
            "--output-format", "stream-json",
            "--verbose",
        ]
        proc = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True)

    duration = round(time.time() - started, 1)
    skill_triggered = False
    files_read: list[str] = []
    answer = ""
    cost_usd = 0.0
    out_tokens = 0

    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "assistant":
            for blk in ev.get("message", {}).get("content", []):
                if blk.get("type") != "tool_use":
                    continue
                name = blk.get("name")
                inp = blk.get("input") or {}
                if name == "Skill" and "conduktor" in str(inp.get("skill", "")):
                    skill_triggered = True
                if name == "Read":
                    fp = str(inp.get("file_path", ""))
                    if "conduktor" in fp:
                        skill_triggered = True
                        rel = fp.split("conduktor/", 1)[-1]
                        if rel not in files_read:
                            files_read.append(rel)
        elif ev.get("type") == "result":
            answer = ev.get("result") or ""
            cost_usd = float(ev.get("total_cost_usd") or 0.0)
            out_tokens = int((ev.get("usage") or {}).get("output_tokens") or 0)

    checks: list[dict] = []
    for item in case.get("must_match", []):
        haystack = scope_text(answer, item.get("scope"))
        ok = bool(re.search(item["pattern"], haystack))
        checks.append({"name": item["name"], "passed": ok})
    for item in case.get("must_not_match", []):
        haystack = scope_text(answer, item.get("scope"))
        ok = not bool(re.search(item["pattern"], haystack))
        checks.append({"name": item["name"], "passed": ok})
    if run_helm and case.get("helm_validate"):
        ok, detail = validate_helm_from_response(answer, case["helm_validate"])
        checks.append({"name": "helm_template", "passed": ok, "detail": detail})

    expected = case.get("expected_files", [])
    routed_ok = (
        any(any(f.endswith(exp) for exp in expected) for f in files_read)
        if (ref != "none" and expected)
        else None
    )

    passed = all(c["passed"] for c in checks) and bool(answer)
    return {
        "ref": ref,
        "id": case["id"],
        "passed": passed,
        "skill_triggered": skill_triggered,
        "routed_ok": routed_ok,
        "files_read": files_read,
        "checks": checks,
        "duration_s": duration,
        "cost_usd": round(cost_usd, 4),
        "output_tokens": out_tokens,
        "answer": answer,
        "returncode": proc.returncode,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only A/B evals for Conduktor skills")
    parser.add_argument("--refs", nargs="+", default=["main", "HEAD"], help="Git refs, WORKTREE, or 'none'")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--filter", nargs="*", help="Only run case IDs matching these substrings")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--effort", default="low")
    parser.add_argument("--parallel", type=int, default=4)
    parser.add_argument("--no-helm", action="store_true", help="Skip offline helm template artifact checks")
    parser.add_argument("--save", type=Path, help="Save full JSON report (including answers)")
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text())
    if args.filter:
        cases = [c for c in cases if any(f in c["id"] for f in args.filter)]
    if not cases:
        print("No cases matched.", file=sys.stderr)
        return 1

    jobs = [(ref, case) for ref in args.refs for case in cases]
    results: dict[tuple[str, str], dict] = {}
    print(f"Running {len(jobs)} read-only evals ({len(cases)} cases x {len(args.refs)} refs: {', '.join(args.refs)}) with claude/{args.model}...", flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.parallel) as pool:
        futs = {
            pool.submit(run_single, ref, case, args.model, args.effort, not args.no_helm): (ref, case["id"])
            for ref, case in jobs
        }
        for fut in concurrent.futures.as_completed(futs):
            ref, cid = futs[fut]
            res = fut.result()
            results[(ref, cid)] = res
            status = "PASS" if res["passed"] else "FAIL"
            failed = [c["name"] for c in res["checks"] if not c["passed"]]
            route = f"files={res['files_read']}" if ref != "none" else "no-skill"
            extra = f" failed={failed}" if failed else ""
            print(f"  [{status}] {ref:22s} {cid:30s} ({res['duration_s']}s, ${res['cost_usd']:.3f}) {route}{extra}", flush=True)

    # Summary matrix
    print("\n=== SUMMARY ===")
    header = f"{'Case':32s} | " + " | ".join(f"{r:22s}" for r in args.refs)
    print(header)
    print("-" * len(header))
    for case in cases:
        cols = []
        for ref in args.refs:
            r = results[(ref, case["id"])]
            ok_cnt = sum(1 for c in r["checks"] if c["passed"])
            tot = len(r["checks"])
            trig = "" if ref == "none" else (" T" if r["skill_triggered"] else " !")
            cols.append(f"{'PASS' if r['passed'] else 'FAIL'} {ok_cnt}/{tot}{trig:2s} ({r['duration_s']}s)".ljust(22))
        print(f"{case['id']:32s} | " + " | ".join(cols))

    print("-" * len(header))
    totals = []
    total_cost = 0.0
    for ref in args.refs:
        ref_res = [results[(ref, c["id"])] for c in cases]
        p = sum(1 for r in ref_res if r["passed"])
        t = sum(1 for r in ref_res if r["skill_triggered"])
        c = sum(r["cost_usd"] for r in ref_res)
        total_cost += c
        trig_s = f" trig={t}/{len(cases)}" if ref != "none" else ""
        totals.append(f"{p}/{len(cases)}{trig_s} ${c:.2f}".ljust(22))
    print(f"{'TOTAL':32s} | " + " | ".join(totals))
    print(f"Total eval cost: ${total_cost:.3f}")

    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(json.dumps(list(results.values()), indent=2))
        print(f"Saved full report to {args.save}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
