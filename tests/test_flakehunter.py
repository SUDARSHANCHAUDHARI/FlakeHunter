import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))

import flakehunter  # noqa: E402

PY = sys.executable


def py(code):
    return [PY, "-c", code]


def result(run, passed, output=""):
    return {"run": run, "passed": passed, "exit_code": 0 if passed else 1, "timed_out": False, "duration": 0.1, "output": output}


class ScoreTests(unittest.TestCase):
    def test_verdicts(self):
        self.assertEqual(flakehunter.verdict_for(10, 0), "stable")
        self.assertEqual(flakehunter.verdict_for(0, 10), "always failing")
        self.assertEqual(flakehunter.verdict_for(9, 1), "flaky")

    def test_score(self):
        self.assertEqual(flakehunter.flakiness_score(10, 0), 0.0)
        self.assertEqual(flakehunter.flakiness_score(0, 10), 0.0)
        self.assertEqual(flakehunter.flakiness_score(5, 5), 1.0)
        self.assertEqual(flakehunter.flakiness_score(9, 1), 0.2)


class DiffTests(unittest.TestCase):
    def test_normalize_hides_numbers_and_addresses(self):
        a = flakehunter.normalize("took 123 ms at 0xdeadbeef")
        b = flakehunter.normalize("took 987 ms at 0x1234")
        self.assertEqual(a, b)

    def test_identical_failures(self):
        rs = [result(1, False, "boom 1\n"), result(2, True), result(3, False, "boom 22\n")]
        d = flakehunter.first_difference(rs)
        self.assertEqual(d["kind"], "identical")
        self.assertEqual(d["count"], 2)

    def test_differing_failures(self):
        rs = [result(1, False, "timeout waiting\n"), result(2, False, "assertion failed\n")]
        d = flakehunter.first_difference(rs)
        self.assertEqual(d["kind"], "differs")
        self.assertEqual((d["first_run"], d["other_run"]), (1, 2))
        self.assertTrue(any(l.startswith("-timeout") for l in d["diff"]))
        self.assertTrue(any(l.startswith("+assertion") for l in d["diff"]))

    def test_no_failures(self):
        self.assertIsNone(flakehunter.first_difference([result(1, True)]))


class RunTests(unittest.TestCase):
    def test_stable(self):
        rs = flakehunter.run_all(py("print('hi')"), 3)
        report = flakehunter.build_report(["x"], rs)
        self.assertEqual(report["verdict"], "stable")
        self.assertEqual(report["passed"], 3)

    def test_always_failing(self):
        rs = flakehunter.run_all(py("import sys; print('bad'); sys.exit(2)"), 3)
        report = flakehunter.build_report(["x"], rs)
        self.assertEqual(report["verdict"], "always failing")
        self.assertEqual(report["failure_detail"]["kind"], "identical")

    def test_flaky_with_state_file(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "n")
            code = (
                "import os,sys\n"
                "p=%r\n"
                "n=int(open(p).read()) if os.path.exists(p) else 0\n"
                "open(p,'w').write(str(n+1))\n"
                "print('attempt', n)\n"
                "sys.exit(1 if n%%2 else 0)\n" % state
            )
            rs = flakehunter.run_all(py(code), 6)
            report = flakehunter.build_report(["x"], rs)
            self.assertEqual(report["verdict"], "flaky")
            self.assertEqual((report["passed"], report["failed"]), (3, 3))
            self.assertEqual(report["flakiness_score"], 1.0)
            self.assertEqual(report["failed_runs"], [2, 4, 6])

    def test_parallel_runs_all_recorded(self):
        rs = flakehunter.run_all(py("print('ok')"), 8, jobs=4)
        self.assertEqual([r["run"] for r in rs], list(range(1, 9)))
        self.assertTrue(all(r["passed"] for r in rs))

    def test_timeout_counts_as_failure(self):
        rs = flakehunter.run_all(py("import time; time.sleep(5)"), 1, timeout=0.3)
        self.assertFalse(rs[0]["passed"])
        self.assertTrue(rs[0]["timed_out"])
        self.assertIn("timed out", rs[0]["output"])

    def test_missing_command_is_failure(self):
        rs = flakehunter.run_all(["definitely-not-a-real-command-xyz"], 1)
        self.assertFalse(rs[0]["passed"])
        self.assertIn("could not start", rs[0]["output"])


class SanitizeTests(unittest.TestCase):
    def test_failure_output_is_escaped(self):
        rs = flakehunter.run_all(py("import sys; print('x\\x1b[2Ky'); sys.exit(1)"), 2)
        text = flakehunter.render_text(flakehunter.build_report(["a\x1bb"], rs))
        self.assertNotIn("\x1b", text)
        self.assertIn("x\\x1b[2Ky", text)
        self.assertIn("a\\x1bb", text)

    def test_bidi_and_zero_width_escaped(self):
        out = flakehunter.clean("a\u202eb\u200bc", keep="\t")
        self.assertEqual(out, "a\\u202eb\\u200bc")

    def test_tab_is_kept(self):
        self.assertEqual(flakehunter.clean("a\tb", keep="\t"), "a\tb")


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = flakehunter.main(list(argv))
        return code, buf.getvalue()

    def test_text_report_and_exit_code(self):
        code, out = self.run_cli("-n", "2", "--", PY, "-c", "print(1)")
        self.assertEqual(code, 0)
        self.assertIn("verdict: STABLE", out)
        self.assertIn("runs:    ..", out)

    def test_json_report(self):
        code, out = self.run_cli("-n", "2", "--json", "--", PY, "-c", "import sys; sys.exit(1)")
        self.assertEqual(code, 3)
        data = json.loads(out)
        self.assertEqual(data["verdict"], "always failing")
        self.assertEqual(data["failed"], 2)
        self.assertNotIn("output", data["results"][0])

    def test_no_command_is_usage_error(self):
        with self.assertRaises(SystemExit) as cm:
            flakehunter.parse_args(["-n", "3"])
        self.assertEqual(cm.exception.code, 2)

    def test_demo_script_fails_at_full_rate(self):
        demo = os.path.join(HERE, "..", "examples", "flaky_demo.py")
        old = os.environ.get("FLAKY_RATE")
        os.environ["FLAKY_RATE"] = "1"
        try:
            rs = flakehunter.run_all([PY, demo], 2)
        finally:
            if old is None:
                del os.environ["FLAKY_RATE"]
            else:
                os.environ["FLAKY_RATE"] = old
        self.assertTrue(all(not r["passed"] for r in rs))
        self.assertRegex(rs[0]["output"], "AssertionError|TimeoutError")


if __name__ == "__main__":
    unittest.main()
