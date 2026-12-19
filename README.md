# FlakeHunter

![License](https://img.shields.io/badge/license-MIT-green) ![Python](https://img.shields.io/badge/python-3.8%2B-blue) ![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-lightgrey)

> Runs a test command many times and tells you whether it is flaky.

FlakeHunter runs any test command N times, one after another or in parallel. It records pass or fail and the duration of each run, then gives a flakiness score and a verdict: stable, flaky or always failing. When runs fail in different ways, it shows the first difference between two failures.

## Overview

A test that fails once in twenty runs is hard to catch by hand. Put `flakehunter -n 20 --` in front of the command. You get the pass rate, the run times and the failure output in one report.

## Features

- Runs any command N times (`-n`), optionally several at once (`-j`)
- Records exit code, duration and output for every run
- Kills a run that takes too long (`--timeout`) and counts it as failed
- Runs each command in its own process group, so a timeout or Ctrl-C also stops the processes your test started (POSIX; on Windows only the command itself is stopped)
- Keeps the first and last 128 KB of a failed run's output, so a noisy test cannot fill memory
- Gives each run its own output, even with `-j`, and closes stdin so a test cannot wait for input
- Flakiness score from 0 (all runs agree) to 1 (50/50 split)
- Verdict: `stable`, `flaky` or `always failing`
- Shows the first difference between two failures, ignoring numbers, addresses and ids that change every run
- Exit code 0 for stable, 1 for flaky, 3 for always failing, so you can use it in scripts
- `--json` report
- Includes `examples/flaky_demo.py`, a test script that fails at random
- Python standard library only

## Usage

```bash
python3 flakehunter.py -n 20 -- pytest tests/test_x.py::test_y
python3 flakehunter.py -n 50 -j 8 -- npm test -- checkout.spec.ts
python3 flakehunter.py -n 20 --timeout 30 --cwd ~/code/app -- ./run-test.sh
python3 flakehunter.py -n 20 --json -- pytest tests/test_x.py > report.json
```

Try the demo script (it fails about 30% of the time):

```bash
python3 flakehunter.py -n 20 -j 4 -- python3 examples/flaky_demo.py
```

Example output:

```
command: python3 examples/flaky_demo.py
runs:    .FF...F...F.....

passed 12 / 16 (75%), failed 4
duration per run: min 0.07s, mean 0.11s, max 0.16s
flakiness score: 0.50 (0 = all runs agree, 1 = 50/50 split)
verdict: FLAKY
failed runs: 2, 3, 7, 11

First differing failure output (run 2 vs run 3):
  --- run 2 (first failure)
  +++ run 3
  @@ -1,2 +1,2 @@
   running test_checkout_total ...
  -AssertionError: expected total 42.00 but cart was still loading after 833 ms
  +TimeoutError: payment widget did not appear within 455 ms
```

Exit codes: `0` stable, `1` flaky, `3` always failing, `2` for a bad option or a `--cwd` that is not a folder, `126` if the command is not executable, `127` if it is not found, `130` after Ctrl-C or SIGTERM (all runs are stopped). Check the version with `python3 flakehunter.py --version`.

The score is `1 - |passed - failed| / runs`. Parallel runs share the machine and any files your test touches, so keep `-j` at 1 for tests that are not isolated.

Run the tests:

```bash
python3 -m unittest discover -s tests
```

## Requirements

- Python 3.8 or newer

## Tech Stack

- Python 3 (standard library only)
- `unittest` for tests

## License

MIT © 2026 Sudarshan Kishor Chaudhari (SudarshanTechLabs) — see [LICENSE](LICENSE).

---

## About

I'm Sudarshan Kishor Chaudhari, a Senior Quality Engineer, Test Automation specialist, and AI systems builder based in Bangkok, Thailand.

I have 13+ years of experience in software quality engineering, working across SaaS, fintech, gaming, web, mobile, cloud, and digital signage platforms. My background combines hands-on test automation with QA leadership, test strategy, CI/CD, release quality, production investigation, and cross-platform validation.

Alongside my professional QA career, I run [SudarshanTechLabs](https://sudarshantechlabs.com/), my independent engineering and product lab where I design, build, test, and ship software across Android, web, AI, cybersecurity, developer tooling, and cross-platform applications.

### What I work on

- ⚙️ **Quality Engineering & Test Automation** — Playwright, Selenium, Cypress, Appium, API testing, automation frameworks, end-to-end testing, CI/CD, release gates, GitHub Actions, risk-based testing, and production validation
- 🤖 **AI Systems & Automation** — AI agents, multi-agent orchestration, MCP servers, AI-assisted QA, prompt tooling, developer workflows, automation systems, and Claude Code plugins
- 📱 **Mobile & Cross-Platform Applications** — Android applications built with Kotlin and Jetpack Compose, Google Play releases, automated build and publishing pipelines, and cross-platform development spanning iOS, web, Windows, and macOS
- 🌐 **Web Applications & Platforms** — Full-stack applications using Next.js, TypeScript, Firebase, Cloudflare, REST APIs, and modern web infrastructure
- 🛠️ **Developer Tooling & CLI Engineering** — Rust, Python, TypeScript, CLI utilities, multi-repository tooling, build automation, release tooling, and engineering productivity systems
- 🛡️ **Cybersecurity & Observability** — Threat detection, log analysis, security auditing, vulnerability assessment, monitoring, and security-focused developer tools
- 📺 **Digital Signage & Device Platforms** — Content validation, playback testing, device compatibility, production investigation, monitoring, and QA across diverse hardware and operating-system environments

My work sits at the intersection of quality engineering, automation, AI, and software development. I approach products with a QA mindset from the beginning: understanding failure modes, designing for testability, automating repetitive work, and building release confidence into the engineering process.

Through SudarshanTechLabs, I also build products and tools from idea to production, covering architecture, development, testing, CI/CD, release automation, monitoring, and ongoing maintenance.

🌐 [sudarshantechlabs.com](https://sudarshantechlabs.com/) · 💼 [LinkedIn](https://linkedin.com/in/sudarshan-chaudhari) · 🐙 [GitHub](https://github.com/SUDARSHANCHAUDHARI) · ✉️ [sunny.sudarshan@gmail.com](mailto:sunny.sudarshan@gmail.com)
