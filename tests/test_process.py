"""Process handling: timeouts, Ctrl-C, orphans, big output, bad commands."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import flakehunter  # noqa: E402

PY = sys.executable
SCRIPT = os.path.join(os.path.dirname(__file__), "..", "flakehunter.py")


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_dead(pids, seconds=5.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not any(alive(p) for p in pids):
            return True
        time.sleep(0.05)
    return False


def read_pids(folder):
    pids = []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name)) as fh:
            text = fh.read().strip()
        if text:
            pids.append(int(text))
    return pids


# A command that starts a long-running grandchild, records its pid, then waits itself.
SPAWNER = (
    "import os, subprocess, sys, time\n"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "open(os.path.join(sys.argv[1], 'g%d' % os.getpid()), 'w').write(str(child.pid))\n"
    "{tail}"
)


@unittest.skipUnless(os.name == "posix", "process groups are POSIX only")
class OrphanTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def test_timeout_kills_grandchildren(self):
        cmd = [PY, "-c", SPAWNER.format(tail="time.sleep(60)\n"), self.dir]
        started = time.time()
        rs = flakehunter.run_all(cmd, 1, timeout=1)
        self.assertLess(time.time() - started, 10)
        self.assertTrue(rs[0]["timed_out"])
        pids = read_pids(self.dir)
        self.assertEqual(len(pids), 1)
        self.assertTrue(wait_dead(pids), "grandchild survived the timeout")

    def test_normal_exit_cleans_up_background_children(self):
        cmd = [PY, "-c", SPAWNER.format(tail=""), self.dir]
        rs = flakehunter.run_all(cmd, 2)
        self.assertTrue(all(r["passed"] for r in rs))
        pids = read_pids(self.dir)
        self.assertEqual(len(pids), 2)
        self.assertTrue(wait_dead(pids), "background child survived the run")

    def test_ctrl_c_stops_every_child(self):
        cmd = [PY, SCRIPT, "-n", "6", "-j", "3", "--", PY, "-c", SPAWNER.format(tail="time.sleep(60)\n"), self.dir]
        child = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 15
        while len(os.listdir(self.dir)) < 3 and time.time() < deadline:
            time.sleep(0.05)
        self.assertGreaterEqual(len(os.listdir(self.dir)), 3, "runs never started")
        time.sleep(0.3)  # let the pids be written
        pids = read_pids(self.dir)
        child.send_signal(signal.SIGINT)
        _, err = child.communicate(timeout=15)
        self.assertEqual(child.returncode, 130)
        self.assertNotIn("Traceback", err)
        self.assertIn("interrupted", err)
        self.assertTrue(wait_dead(pids), "grandchildren survived Ctrl-C")
        # queued runs must not have started after the interrupt
        time.sleep(0.5)
        self.assertEqual(len(os.listdir(self.dir)), len(pids))

    def test_sigterm_behaves_like_ctrl_c(self):
        cmd = [PY, SCRIPT, "-n", "3", "--", PY, "-c", SPAWNER.format(tail="time.sleep(60)\n"), self.dir]
        child = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 15
        while not os.listdir(self.dir) and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.3)
        pids = read_pids(self.dir)
        child.send_signal(signal.SIGTERM)
        _, err = child.communicate(timeout=15)
        self.assertEqual(child.returncode, 130)
        self.assertTrue(wait_dead(pids))


class OutputTests(unittest.TestCase):
    def test_parallel_outputs_do_not_interleave(self):
        code = (
            "import os, sys\n"
            "tag = str(os.getpid())\n"
            "for i in range(300):\n"
            "    sys.stdout.write('out ' + tag + '\\n'); sys.stdout.flush()\n"
            "    sys.stderr.write('err ' + tag + '\\n'); sys.stderr.flush()\n"
            "sys.exit(1)\n"
        )
        rs = flakehunter.run_all([PY, "-c", code], 12, jobs=6)
        self.assertEqual(len(rs), 12)
        for r in rs:
            tags = {line.split()[1] for line in r["output"].splitlines() if line.strip()}
            self.assertEqual(len(tags), 1, "run %d mixed output from several runs" % r["run"])
            self.assertEqual(len(r["output"].splitlines()), 600)

    def test_huge_output_is_bounded_and_keeps_the_tail(self):
        code = (
            "import sys\n"
            "line = 'x' * 99 + '\\n'\n"
            "for _ in range(200000):\n"
            "    sys.stdout.write(line)\n"
            "sys.stdout.write('FINAL LINE\\n')\n"
            "sys.exit(1)\n"
        )
        rs = flakehunter.run_all([PY, "-c", code], 1)
        out = rs[0]["output"]
        self.assertLess(len(out), flakehunter.HEAD_BYTES + flakehunter.TAIL_BYTES + 200)
        self.assertIn("bytes of output omitted", out)
        self.assertTrue(out.rstrip().endswith("FINAL LINE"))

    def test_passing_runs_keep_no_output(self):
        rs = flakehunter.run_all([PY, "-c", "print('hello')"], 2)
        self.assertTrue(all(r["passed"] and r["output"] == "" for r in rs))

    def test_stdin_is_closed(self):
        rs = flakehunter.run_all([PY, "-c", "import sys; sys.exit(0 if sys.stdin.read() == '' else 1)"], 1, timeout=10)
        self.assertTrue(rs[0]["passed"])


class UsageTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([PY, SCRIPT] + list(args), capture_output=True, text=True, timeout=30)

    def test_missing_command_is_a_clear_error(self):
        proc = self.run_cli("-n", "3", "--", "definitely-not-a-real-command-xyz")
        self.assertEqual(proc.returncode, 127)
        self.assertIn("command not found", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_missing_relative_script(self):
        proc = self.run_cli("--", "./nope.sh")
        self.assertEqual(proc.returncode, 127)

    def test_not_executable(self):
        with tempfile.NamedTemporaryFile("w", suffix=".sh") as fh:
            fh.write("echo hi\n")
            fh.flush()
            os.chmod(fh.name, 0o644)
            proc = self.run_cli("--", fh.name)
        self.assertEqual(proc.returncode, 126)
        self.assertIn("cannot execute", proc.stderr)

    def test_bad_cwd(self):
        proc = self.run_cli("--cwd", "/definitely/not/here", "--", PY, "-c", "pass")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not a directory", proc.stderr)

    def test_relative_command_is_resolved_against_cwd(self):
        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, "ok.sh")
            with open(script, "w") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(script, 0o755)
            proc = self.run_cli("-n", "2", "--cwd", d, "--", "./ok.sh")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("verdict: STABLE", proc.stdout)

    def test_timeout_must_be_positive(self):
        for value in ("0", "-1"):
            proc = self.run_cli("--timeout", value, "--", PY, "-c", "pass")
            self.assertEqual(proc.returncode, 2)

    def test_version(self):
        proc = self.run_cli("--version")
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(proc.stdout.startswith("flakehunter "))

    def test_timeout_end_to_end_json(self):
        proc = self.run_cli("-n", "2", "--timeout", "0.5", "--json", "--", PY, "-c", "import time; time.sleep(30)")
        self.assertEqual(proc.returncode, 3)
        import json

        data = json.loads(proc.stdout)
        self.assertEqual(data["verdict"], "always failing")
        self.assertTrue(all(r["timed_out"] for r in data["results"]))


if __name__ == "__main__":
    unittest.main()
