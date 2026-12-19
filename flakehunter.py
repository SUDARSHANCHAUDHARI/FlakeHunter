#!/usr/bin/env python3
"""FlakeHunter: run a test command N times and tell you if it is flaky.

Standard library only.
"""

import argparse
import difflib
import json
import re
import unicodedata
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

EXIT_STABLE = 0
EXIT_FLAKY = 1
EXIT_ALWAYS_FAILING = 3
TAIL_LINES = 25
DIFF_LINES = 40


def run_once(index, cmd, cwd=None, timeout=None):
    """Run the command once and return a result dict."""
    start = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout,
        )
        code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        code = None
        parts = [exc.stdout or "", exc.stderr or ""]
        output = "".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else x for x in parts)
        output += "\n[flakehunter] timed out after %ss" % timeout
    except OSError as exc:
        code, output = None, "[flakehunter] could not start command: %s" % exc
    return {
        "run": index,
        "passed": code == 0,
        "exit_code": code,
        "timed_out": timed_out,
        "duration": round(time.monotonic() - start, 4),
        "output": output,
    }


def run_all(cmd, runs, jobs=1, cwd=None, timeout=None):
    if jobs <= 1:
        return [run_once(i, cmd, cwd, timeout) for i in range(1, runs + 1)]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(run_once, i, cmd, cwd, timeout) for i in range(1, runs + 1)]
        return [f.result() for f in futures]


def _escape_char(ch):
    o = ord(ch)
    if o < 0x100:
        return "\\x%02x" % o
    return "\\u%04x" % o if o < 0x10000 else "\\U%08x" % o


def clean(value, keep=""):
    """Escape control, bidi, zero-width and line-separator characters.

    Untrusted text must not be able to rewrite the terminal or hide content.
    Characters listed in `keep` are left alone.
    """
    out = []
    for ch in str(value):
        o = ord(ch)
        bad = o < 0x20 or 0x7F <= o <= 0x9F or o in (0x2028, 0x2029) or unicodedata.category(ch) == "Cf"
        out.append(_escape_char(ch) if bad and ch not in keep else ch)
    return "".join(out)


def normalize(output):
    """Strip volatile bits (numbers, addresses, ids) so equal failures compare equal."""
    text = re.sub(r"0x[0-9a-fA-F]+", "0xADDR", output)
    text = re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", "UUID", text)
    text = re.sub(r"\d+(?:\.\d+)?", "N", text)
    return "\n".join(line.rstrip() for line in text.splitlines())


def verdict_for(passes, fails):
    if fails == 0:
        return "stable"
    if passes == 0:
        return "always failing"
    return "flaky"


def flakiness_score(passes, fails):
    """0.0 when every run agrees, 1.0 when runs split 50/50."""
    total = passes + fails
    if total == 0:
        return 0.0
    return round(1 - abs(passes - fails) / total, 3)


def _stats(values):
    if not values:
        return None
    return {"min": round(min(values), 4), "mean": round(sum(values) / len(values), 4), "max": round(max(values), 4)}


def first_difference(results):
    """Compare the first failure with the first failure whose normalized output differs."""
    failures = [r for r in results if not r["passed"]]
    if not failures:
        return None
    first = failures[0]
    base = normalize(first["output"])
    for other in failures[1:]:
        if normalize(other["output"]) != base:
            diff = list(difflib.unified_diff(
                first["output"].splitlines(), other["output"].splitlines(),
                fromfile="run %d (first failure)" % first["run"], tofile="run %d" % other["run"],
                lineterm="", n=2,
            ))
            return {"kind": "differs", "first_run": first["run"], "other_run": other["run"], "diff": diff[:DIFF_LINES]}
    tail = first["output"].splitlines()[-TAIL_LINES:]
    return {"kind": "identical", "first_run": first["run"], "count": len(failures), "tail": tail}


def build_report(cmd, results):
    passes = sum(1 for r in results if r["passed"])
    fails = len(results) - passes
    report = {
        "command": cmd,
        "runs": len(results),
        "passed": passes,
        "failed": fails,
        "pass_rate": round(passes / len(results), 3) if results else 0.0,
        "flakiness_score": flakiness_score(passes, fails),
        "verdict": verdict_for(passes, fails),
        "duration": _stats([r["duration"] for r in results]),
        "failed_runs": [r["run"] for r in results if not r["passed"]],
        "failure_detail": first_difference(results),
        "results": [{k: v for k, v in r.items() if k != "output"} for r in results],
    }
    return report


def render_text(report):
    safe = lambda v: clean(v, keep="\t")
    lines = []
    lines.append("command: " + safe(" ".join(report["command"])))
    marks = "".join("." if r["passed"] else "F" for r in report["results"])
    lines.append("runs:    %s" % marks)
    lines.append("")
    lines.append("passed %d / %d (%.0f%%), failed %d" % (
        report["passed"], report["runs"], report["pass_rate"] * 100, report["failed"]))
    d = report["duration"]
    if d:
        lines.append("duration per run: min %.2fs, mean %.2fs, max %.2fs" % (d["min"], d["mean"], d["max"]))
    lines.append("flakiness score: %.2f (0 = all runs agree, 1 = 50/50 split)" % report["flakiness_score"])
    lines.append("verdict: %s" % report["verdict"].upper())
    if report["failed_runs"]:
        lines.append("failed runs: %s" % ", ".join(str(n) for n in report["failed_runs"]))
    detail = report["failure_detail"]
    if detail:
        lines.append("")
        if detail["kind"] == "differs":
            lines.append("First differing failure output (run %d vs run %d):" % (detail["first_run"], detail["other_run"]))
            lines.extend("  " + safe(l) for l in detail["diff"])
        else:
            lines.append("All %d failures printed the same output (last lines of run %d):" % (detail["count"], detail["first_run"]))
            lines.extend("  " + safe(l) for l in detail["tail"])
    return "\n".join(lines) + "\n"


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="flakehunter",
        description="Run a test command N times and report how flaky it is.",
        epilog="Example: flakehunter -n 20 -- pytest tests/test_x.py::test_y\n"
        "Exit code: 0 stable, 1 flaky, 3 always failing.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("-n", "--runs", type=int, default=10, help="how many times to run (default 10)")
    p.add_argument("-j", "--jobs", type=int, default=1, help="run this many at once (default 1)")
    p.add_argument("--timeout", type=float, help="seconds before one run is killed and counted as failed")
    p.add_argument("--cwd", help="working directory for the command")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.add_argument("cmd", nargs=argparse.REMAINDER, help="-- then the test command")
    args = p.parse_args(argv)
    if args.cmd and args.cmd[0] == "--":
        args.cmd = args.cmd[1:]
    if not args.cmd:
        p.error("give the test command after --, for example: flakehunter -n 20 -- pytest tests/test_x.py")
    if args.runs < 1:
        p.error("--runs must be at least 1")
    if args.jobs < 1:
        p.error("--jobs must be at least 1")
    return args


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    results = run_all(args.cmd, args.runs, jobs=args.jobs, cwd=args.cwd, timeout=args.timeout)
    report = build_report(args.cmd, results)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render_text(report), end="")
    return {"stable": EXIT_STABLE, "flaky": EXIT_FLAKY}.get(report["verdict"], EXIT_ALWAYS_FAILING)


if __name__ == "__main__":
    sys.exit(main())
