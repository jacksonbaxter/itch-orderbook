#!/usr/bin/env python3
"""Acceptance: every design of the fast book agrees with the reference book on every message.

Usage: test_books_agree.py <itch_oracle> <scratch dir> <messages per seed>

Each seed makes a session of random, valid order flow. itch_oracle replays it through one
design of the fast book and through the reference book, a slow and simple one that shares no
code with it, and compares the two after every message. This test holds what the program
prints to its own count of the messages sent and the orders left live.
"""

import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO_ROOT / "scripts"), str(REPO_ROOT / "tests")]

from gen_oracle_fixtures import Stream, session_close, session_open  # noqa: E402
from test_oracle_cli import ARMS as DESIGNS  # noqa: E402

SEEDS = (1, 2, 3, 4, 5)
SYMBOLS = [(locate, f"S{locate}") for locate in (1, 2, 3, 500, 65535)]
OPEN_AND_CLOSE = 2 * len(SYMBOLS) + 6  # The messages session_open and session_close send.
# Room for every order, but not for every page of the paged index, so its fallback runs too.
ROOM = ("--max-orders", "65536", "--max-levels", "65536", "--max-slots", "262144",
        "--max-pages", "512", "--index-bits", "24")


def make_session(seed, messages):
    """The bytes of one session, and how many orders are live at its end."""
    rng = random.Random(seed)
    stream = Stream()
    live = []  # Each order: (locate, reference, side, shares, price).
    reference = 0

    def new_order(locate, side, price=None):
        nonlocal reference
        reference += rng.randint(1, 50)
        far = 1 << 50 if rng.random() < 0.1 else 0  # Past what the paged index reaches.
        if price is None:  # Bids stay under $100 and asks over it, so no book ever crosses.
            away = 100 * rng.randint(1, 20 if rng.random() < 0.9 else 5000)
            price = 1_000_000 - away if side == "B" else 1_000_000 + away
        return locate, reference | far, side, rng.randint(1, 500), price

    session_open(stream, SYMBOLS)
    filling = True
    for _ in range(messages):
        # The books fill to 10,000 orders and empty again, over and over.
        if not live or len(live) == 10_000:
            filling = not live
        if not live or rng.random() < (0.6 if filling else 0.1):
            live.append(new_order(rng.choice(SYMBOLS)[0], rng.choice("BS")))
            rng.choice((stream.add, stream.add_mpid))(*live[-1])
            continue

        at = rng.randrange(len(live))
        live[at], live[-1] = live[-1], live[at]
        locate, old, side, shares, price = live.pop()
        action = rng.choice("ECXDU")
        if action == "U":  # Half keep their price, and must still go to the back of the queue.
            live.append(new_order(locate, side, rng.choice((price, None))))
            _, new, _, new_shares, new_price = live[-1]
            stream.replace(locate, old, new, new_shares, new_price)
            continue
        taken = rng.choice((shares, rng.randint(1, shares)))
        if action == "D":
            taken = shares
            stream.delete(locate, old)
        elif action == "E":
            stream.execute(locate, old, taken)
        elif action == "C":
            stream.execute_price(locate, old, taken, price)
        else:
            stream.cancel(locate, old, taken)
        if taken < shares:
            live.append((locate, old, side, shares - taken, price))
    session_close(stream)
    return bytes(stream.data), len(live)


def replay(program, path, design):
    index, levels = design
    return subprocess.run([program, str(path), "--index", index, "--levels", levels, *ROOM],
                          capture_output=True, text=True, check=False)


def main():
    program, scratch, messages = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3])
    scratch.mkdir(parents=True, exist_ok=True)
    path = scratch / "session.itch"
    failures = 0
    for seed in SEEDS:
        session, live = make_session(seed, messages)
        path.write_bytes(session)
        with ThreadPoolExecutor(4) as pool:
            runs = list(pool.map(lambda design: replay(program, path, design), DESIGNS))
        for (index, levels), run in zip(DESIGNS, runs):
            wanted = [f"oracle_index {index}", f"oracle_levels {levels}",
                      f"messages_diffed {messages + OPEN_AND_CLOSE}", "divergences 0",
                      f"live_orders_end {live}"]
            lines = run.stdout.splitlines()
            missing = [line for line in wanted if line not in lines]
            if run.returncode != 0 or missing:
                failures += 1
                print(f"books agree: FAIL seed {seed}, {index} {levels}: exit {run.returncode}, "
                      f"without {missing}")
                print(*(line for line in lines if line.startswith("DIVERGENCE")), run.stderr)
        print(f"seed {seed}: {messages + OPEN_AND_CLOSE} messages through {len(DESIGNS)} "
              f"designs, {live} orders live at the end")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
