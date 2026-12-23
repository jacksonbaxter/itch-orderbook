#!/usr/bin/env python3
"""Acceptance: test_books_agree.py can fail. It must catch one deleted line of the fast book.

Usage: test_planted_bug.py <itch_oracle built on the broken book> <scratch dir> <messages>

CMakeLists.txt here deletes the line from a copy of include/itch/book.hpp and builds the
program on that copy. Every design shares the line, so every design must diverge.
"""

import sys
from pathlib import Path

from test_books_agree import DESIGNS, SEEDS, make_session, replay


def main():
    program, scratch, messages = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3])
    scratch.mkdir(parents=True, exist_ok=True)
    path = scratch / "session.itch"
    path.write_bytes(make_session(SEEDS[0], messages)[0])
    missed = 0
    for index, levels in DESIGNS:
        run = replay(program, path, (index, levels))
        caught = [line for line in run.stdout.splitlines() if line.startswith("DIVERGENCE")]
        if run.returncode != 1 or not caught:
            missed += 1
            print(f"planted bug: FAIL {index} {levels}: not caught, exit {run.returncode}")
        else:
            print(f"seed {SEEDS[0]}, {index} {levels}: caught, {caught[0]}")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
