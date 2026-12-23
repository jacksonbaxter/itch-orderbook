#!/usr/bin/env python3
"""Acceptance: every design of the fast book agrees with the reference book on every message.

Usage: test_books_agree.py <itch_oracle> <messages per seed>

Each seed makes a session of random order flow, some of it invalid. itch_oracle replays it
through one design of the fast book and through the reference book, a slow and simple one that
shares no code with it, and compares the two after every message. This test holds what the
program prints to its own count of the messages, the invalid ones and the orders left live.
"""

import random
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO_ROOT / "scripts"), str(REPO_ROOT / "tests")]

from gen_oracle_fixtures import (MINUTE_NS, OPEN_NS, Stream, session_close,  # noqa: E402
                                 session_open)
from test_oracle_cli import ARMS as DESIGNS  # noqa: E402

SEEDS = (1, 2, 3, 4, 5)
# Some locates differ only in their high bits, and so would be one if cut short.
SYMBOLS = [(locate, f"S{locate}") for locate in (1, 2, 257, 32769, 65535)]
OPEN_AND_CLOSE = 2 * len(SYMBOLS) + 6  # The messages session_open and session_close send.
# Room for every order, but not for every page of the paged index, so its fallback runs too.
ROOM = ("--max-orders", "65536", "--max-levels", "65536", "--max-slots", "262144",
        "--max-pages", "512", "--index-bits", "24")
# Two references this far apart share their low 32 bits and their place in the hash tables, so
# only comparing them whole tells the orders apart.
TWIN = pow(0x7F4A7C15, -1, 1 << 32) << 32


def make_session(seed, messages):
    """The bytes of one session, how many messages are invalid, and how many orders end live."""
    rng = random.Random(seed)
    stream = Stream()
    live = []  # Each order: (locate, reference, side, shares, price).
    used = set()  # Every reference sent so far. A new order never takes one again.
    count = invalid = 0

    def new_reference():
        """The next in a rising count, or a live order's with only its high bits changed."""
        nonlocal count
        count += rng.randint(1, 50)
        reference = count
        if live and rng.random() < 0.2:
            other = rng.choice(live)[1]
            reference = rng.choice(((other + TWIN) % (1 << 64),
                                    other ^ (1 << rng.randrange(32, 64))))
        if reference in used:
            return new_reference()
        used.add(reference)
        return reference

    def new_order(locate, side, price=None):
        # Half the prices crowd round $100 and half are anywhere in the field, on both sides, so
        # levels hold many orders and books are deep and crossed. Half the shares are any too.
        if price is None:
            price = rng.choice((1_000_000 + rng.randint(-20, 20), rng.randrange(1 << 32)))
        shares = rng.randint(1, rng.choice((500, (1 << 32) - 2)))
        return locate, new_reference(), side, shares, price

    def change(action, locate, reference, shares, price, new=0):
        if action == "D":
            stream.delete(locate, reference)
        elif action == "U":
            stream.replace(locate, reference, new, shares, price)
        elif action == "C":
            stream.execute_price(locate, reference, shares, price)
        else:
            (stream.execute if action == "E" else stream.cancel)(locate, reference, shares)

    def send_invalid():
        """One message with one thing wrong, which both books must refuse."""
        locate, reference, side, shares, price = rng.choice(live)
        action = rng.choice("ECXDU")
        wrong = rng.choice(("locate", "reference", "shares", "side", "add twice", "replace"))
        if wrong == "locate":
            other = rng.choice([other for other, _ in SYMBOLS if other != locate])
            change(action, other, reference, 1, price, new_reference())
        elif wrong == "reference":
            change(action, locate, new_reference(), 1, price, new_reference())
        elif wrong == "shares":
            change(rng.choice("ECX"), locate, reference, shares + 1, price)
        elif wrong == "side":
            stream.add(locate, new_reference(), "Z", shares, price)
        elif wrong == "add twice":
            stream.add(locate, reference, side, shares, price)
        else:
            stream.replace(locate, reference, rng.choice(live)[1], shares, price)

    session_open(stream, SYMBOLS)
    filling = True
    for sent in range(messages):
        stream.at(OPEN_NS + 390 * MINUTE_NS * sent // messages)
        # The books fill to 10,000 orders and empty again, over and over.
        if not live or len(live) == 10_000:
            filling = not live
        if live and rng.random() < 0.05:
            send_invalid()
            invalid += 1
            continue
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
            change("U", locate, old, new_shares, new_price, new)
            continue
        taken = shares if action == "D" else rng.choice((shares, rng.randint(1, shares)))
        change(action, locate, old, taken, price)
        if taken < shares:
            live.append((locate, old, side, shares - taken, price))
    session_close(stream)
    return bytes(stream.data), invalid, len(live)


def failure(program, path, design, wanted):
    """Why one replay did not end as it should, or nothing."""
    index, levels = design
    run = subprocess.run([program, str(path), "--index", index, "--levels", levels, *ROOM],
                         capture_output=True, text=True, check=False)
    lines = run.stdout.splitlines()
    wanted = [f"oracle_index {index}", f"oracle_levels {levels}", *wanted]
    missing = [line for line in wanted if line not in lines]
    # The program exits 1 for a session with invalid messages, even when the books agree.
    if run.returncode == 1 and not missing:
        return ""
    found = [line for line in lines if line.startswith("DIVERGENCE")]
    return "\n".join([f"exit {run.returncode}, without {missing}", *found, run.stderr])


def main():
    program, messages = sys.argv[1], int(sys.argv[2])
    failures = 0
    with tempfile.TemporaryDirectory(prefix="books-agree-") as scratch:
        path = Path(scratch) / "session.itch"
        for seed in SEEDS:
            session, invalid, live = make_session(seed, messages)
            path.write_bytes(session)
            total = messages + OPEN_AND_CLOSE
            wanted = ("verdict T-ORACLE-1 PASS", "divergences 0", f"messages_diffed {total}",
                      f"t_inv1_violations {invalid}", f"live_orders_end {live}")
            for design in DESIGNS:
                why = failure(program, path, design, wanted)
                if why:
                    failures += 1
                    print(f"FAIL seed {seed}, {' '.join(design)}: {why}")
            print(f"seed {seed}: {total} messages, {invalid} of them invalid, through "
                  f"{len(DESIGNS)} designs, {live} orders live at the end")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
