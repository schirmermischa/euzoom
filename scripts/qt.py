#!/usr/bin/env python3
"""Quick tests: run only the tests that the changed files can affect.

  python scripts/qt.py                  files changed according to git (working tree + staged + untracked)
  python scripts/qt.py FILE [FILE ...]  treat these files as changed (relative to the repository root)
  python scripts/qt.py --full           the whole suite (do this before a release, now and then)
  python scripts/qt.py --list           show what would run, run nothing
  python scripts/qt.py -k EXPR          pass -k EXPR to pytest (e.g. -k lasso); more pytest options after --

Failed tests of the last run go first (--ff), and the run stops at the first failure (-x).
"""
import fnmatch
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAST = ["tests/test_cli_proxy.py", "tests/test_clusters.py", "tests/test_dso.py", "tests/test_site.py", "tests/test_tapguard.py",
        "tests/test_tiler.py", "tests/test_wcs.py", "tests/test_wordpress.py"]                       # everything except the browser tests
RULES = [                                                    # pattern (first match of each changed file adds its tests)
    ("src/euzoom/static/*.js",        ["tests/test_e2e.py", "tests/test_e2e_touch.py"]),
    ("wordpress/euzoom/assets/*",     ["tests/test_e2e.py", "tests/test_wordpress.py"]),
    ("src/euzoom/static/*.json",      ["tests/test_e2e.py", "tests/test_dso.py"]),
    ("src/euzoom/static/*",           ["tests/test_e2e.py", "tests/test_site.py"]),
    ("src/euzoom/site.py",            ["tests/test_site.py"]),
    ("src/euzoom/cli.py",             ["tests/test_cli_proxy.py", "tests/test_site.py"]),
    ("src/euzoom/tapguard.py",        ["tests/test_tapguard.py", "tests/test_cli_proxy.py", "tests/test_site.py"]),
    ("src/euzoom/tiler.py",           ["tests/test_tiler.py", "tests/test_wcs.py", "tests/test_site.py", "tests/test_e2e.py"]),
    ("src/euzoom/__init__.py",        ["tests/test_wcs.py", "tests/test_tiler.py"]),
    ("scripts/fetch_clusters.py",     ["tests/test_clusters.py"]),
    ("scripts/make_tiling.py",        ["tests/test_clusters.py", "tests/test_dso.py"]),
    ("scripts/fetch_dso.py",          ["tests/test_dso.py", "tests/test_clusters.py"]),
    ("scripts/euzoom_site.py",        ["tests/test_site.py"]),
    ("wordpress/euzoom/*.php",        ["tests/test_wordpress.py", "tests/test_tapguard.py"]),
    ("tests/test_*.py",               None),                  # a changed test file runs itself
    ("tests/conftest.py",             ["*"]), ("tests/helpers.py", ["*"]),
]
IGNORE = ["*.md", "*.txt", "*.yml", "*.yaml", "*.toml", "LICENSE*", "examples/*", "scripts/build_wp.sh", "euzoom-wp.zip", "*.png", "*.jpg"]


def changed():
    out = set()
    for cmd in (["git", "diff", "--name-only", "HEAD"], ["git", "ls-files", "--others", "--exclude-standard"]):
        try:
            out |= set(subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout.split())
        except (OSError, subprocess.CalledProcessError):
            pass
    return sorted(out)


def pick(files):
    tests, unknown = [], []
    for f in files:
        if any(fnmatch.fnmatch(f, p) for p in IGNORE):
            continue
        for pat, ts in RULES:
            if fnmatch.fnmatch(f, pat):
                for t in (ts if ts is not None else [f]):
                    if t == "*":
                        tests += FAST + ["tests/test_e2e.py", "tests/test_e2e_touch.py"]
                    elif t not in tests:
                        tests.append(t)
                break
        else:
            unknown.append(f)
    if unknown:
        print("no rule for: " + ", ".join(unknown) + "  -> running the non-browser tests", file=sys.stderr)
        tests += FAST
    seen = []
    for t in tests:
        if t not in seen and os.path.exists(os.path.join(ROOT, t)):
            seen.append(t)
    return seen


def main(argv):
    full, lst, k, files, extra = False, False, None, [], []
    it = iter(argv)
    for a in it:
        if a == "--full":
            full = True
        elif a == "--list":
            lst = True
        elif a == "-k":
            k = next(it, None)
        elif a == "--":
            extra = list(it)
        else:
            files.append(a)
    if full:
        tests = ["tests"]
    else:
        files = files or changed()
        if not files:
            print("nothing changed (git reports no changes); use --full, or name files")
            return 0
        tests = pick(files)
        if not tests:
            print("changed files affect no tests: " + ", ".join(files))
            return 0
    cmd = [sys.executable, "-m", "pytest", "-q", "--ff", "-x"] + (["-k", k] if k else []) + extra + tests
    print(("full suite" if full else "changed: " + " ".join(files)) + "\n$ " + " ".join(cmd[2:]))
    if lst:
        return 0
    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src") + os.pathsep + os.environ.get("PYTHONPATH", ""))
    return subprocess.call(cmd, cwd=ROOT, env=env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
