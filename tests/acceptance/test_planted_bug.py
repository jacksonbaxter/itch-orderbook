#!/usr/bin/env python3
"""Acceptance: test_books_agree.py can fail. It must catch one deleted line of the fast book.

Usage: test_planted_bug.py <itch_oracle built on the broken book> <messages per seed>

CMakeLists.txt here deletes the line from a copy of include/itch/book.hpp and builds the
program on that copy. Every design shares the line, so test_books_agree.py must exit 1 and
report every design diverging on every seed.
"""

import subprocess
import sys
from pathlib import Path

from test_books_agree import DESIGNS, SEEDS


def main():
    test = Path(__file__).with_name("test_books_agree.py")
    run = subprocess.run([sys.executable, "-B", str(test), *sys.argv[1:]],
                         capture_output=True, text=True, check=False)
    lines = run.stdout.splitlines()
    missed = [f"seed {seed}, {' '.join(design)}" for seed in SEEDS for design in DESIGNS
              if not any(line.startswith(f"FAIL seed {seed}, {' '.join(design)}: ")
                         and following.startswith("DIVERGENCE")
                         for line, following in zip(lines, lines[1:]))]
    if run.returncode == 1 and not missed:
        print(f"caught in all {len(SEEDS) * len(DESIGNS)} runs, the first by {lines[1]}")
        return 0
    print(f"FAIL: test_books_agree.py exited {run.returncode} on the broken book and missed the "
          f"bug in {missed}.\nIf it missed every one, book.hpp may no longer hold the line that "
          "CMakeLists.txt here deletes.", run.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
