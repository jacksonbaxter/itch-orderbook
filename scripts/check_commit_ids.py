#!/usr/bin/env python3
"""Every commit id the tree holds where an id is known to stand resolves, and scripts/commit_ids.csv
holds no row the tree does not need.

    check_commit_ids.py [--root DIR] [--whole-history]

The history was rewritten twice (docs/NOTES.md, "Commit ids of the earlier history"), and ids
written before then are kept as written: scripts/commit_ids.csv maps each to the commit of this
history with the same tree, and scripts/commit_ids.py resolves a word through it. A word here is
a run of 7 to 40 lowercase hex digits with no letter, digit or _ on either side.

Held strictly, each word of these positions resolves (commit_ids.Resolver: it is the start of
one commit of the history of HEAD, or the start of the cited id of one row whose commit is in
that history and has the row's tree, and not both):

- record: the id fields of scripts/final_review.json: checked_at, rechecked[].at,
  reviewers[].commits, findings[].commits, gates[].at and gates[].findings[].commits. The first,
  the second and the two lists of findings' commits are what review_report.py check resolves;
  reviewers[].commits and gates[].at are held here alone.
- field: each `- Commit:`, `- commit:` or `- Commits:` line of a results file (results/*.md,
  which check_predictions.py resolves for its files) and of a test fixture (tests/fixtures/).
- json: each "commit" member of docs/numbers.json and of the JSON fixtures under tests/fixtures/.
- column: each cell of a table column headed Commit, Commits or Commits read, in RESULTS.md and
  results/*.md: the generated pages and results/run_log.md. results/predictions.md has no such
  column or field, and is held by rows only.
- literal: each of LITERALS, the strings scripts, tests and fault files use as ids: the six
  rewording commits test_check_predictions.py resolves (Rewordings.STEPS), and the RESULTS.md
  rows and results-file fields copied into test_results_table.py, faults/readme.json and
  test_demo.py. Each must still be found, or its entry is stale.
- file name: a path of the tree with such a word in it (none today).

EXCEPTIONS lists the stand-ins that fixtures write where a record has its commit, which no
history holds; each holds only in its own folder, and each must still be used.

Not held: the tree's pins (.github/workflows/ci.yml's actions, cmake/ItchDependencies.cmake's
dependencies, scripts/data_manifest.json's and BENCHMARKS.md's sources) name commits of other
repositories; and in prose, a word cannot be told from an old id that has no row, from a commit
never on the published line (three are cited; docs/NOTES.md, "Commit ids of the earlier
history"), from a hash or from a
number, by a clone of this history alone. There the check holds the rows instead:

- each row's cited id stands as a whole word in a file of the tree other than the map, so that
  the list cannot grow by itself (row-uncited);
- no row's cited id is the start of another's, so that no row's own form matches two rows
  (two-rows); a shorter word that is the start of two rows' cited ids fails where an id stands
  (unresolved), with the whole history or without it;
- no row's cited id is the start of a commit of the history, which would resolve both ways
  (row-in-history);
- each row's commit is in the history of HEAD (row-commit) and has the row's tree (row-tree);
- the map is in its form: its header, three fields of hex a line, sorted, LF (map).

What it cannot see: a wrong id in prose, or in a pin; an id that is wrong but names another
commit of the history or matches another row; an old id written in capitals; a file that is not
UTF-8 text. And from a clone of this history alone, that the old id had that tree: that was shown
once, from the earlier objects (docs/NOTES.md).

Without the whole history, in a tree with no .git (a copy, as on the Linux host) or a shallow
clone (as actions/checkout makes by default), it holds what needs none: the map's form, rows
cited, rows that overlap, a word matching two rows, stale literals and exceptions; then its last
line says the history was not checked, and why, rather than a bare ok. With --whole-history, which
CI's step passes on a clone with the whole history, such a tree fails instead (history-not-whole),
after the same checks; check.sh's gates stage does not pass it.

Each violation prints as `check_commit_ids: FAIL <code> <where>: <detail>`.

Exit codes: 0 passed, 1 a violation, 2 bad usage.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import commit_ids  # noqa: E402
import gates  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
WORD = re.compile(r"(?<![0-9A-Za-z_])[0-9a-f]{7,40}(?![0-9A-Za-z_])")
FIELD = re.compile(r"^- [Cc]ommits?: (.*)$")
COLUMN_HEADS = ("Commit", "Commits", "Commits read")
# (file, pattern, what it is): each match's first group holds ids a script, test or fault uses.
LITERALS = (
    ("scripts/test_check_predictions.py", r"^    STEPS = \((.*)\)$",
     "the rewording commits Rewordings reads the run log at"),
    ("scripts/test_results_table.py", r"the bar \| `([0-9a-f]{7,40})` \|",
     "the commit cell of T-PARSE-1's row of RESULTS.md, as the test expects it"),
    ("scripts/faults/readme.json", r"\| `([0-9a-f]{7,40})` \| \[results/",
     "the commit cell of the RESULTS.md row a fault deletes"),
    ("scripts/test_demo.py", r"^    - commit: ([0-9a-f]{7,40}) ",
     "the commit field of the results file the test writes"),
    ("scripts/test_demo.py", r"\[\"commit\"\], \"([0-9a-f]{7,40}) ",
     "the commit the test expects docs/numbers.json to carry"),
)
# Stand-ins a fixture writes where a record has its commit, by the folder each may stand in.
EXCEPTIONS = {
    "abcdef012345": ("tests/fixtures/", "a bench fixture's stand-in commit, which no history holds"),
    "0123456789ab": ("tests/fixtures/", "a chase fixture's stand-in commit, which no history holds"),
}


def text_files(root):
    """(relative path, text) of each text file of the tree, as gates.py walks it, the map left out."""
    for path in gates.walk(root):
        relative = path.relative_to(root).as_posix()
        if relative == commit_ids.MAP.as_posix():
            continue
        text = gates.read_text(path)
        if text is not None:
            yield relative, text


def words(text):
    return WORD.findall(text)


def record_positions(root):
    """(where, word) of the id fields of scripts/final_review.json."""
    path = root / "scripts" / "final_review.json"
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    values = [("checked_at", data.get("checked_at", ""))]
    values += [("rechecked[].at", item.get("at", "")) for item in data.get("rechecked", [])]
    values += [("reviewers[].commits", value) for item in data.get("reviewers", [])
               for value in item.get("commits", [])]
    values += [("findings[].commits", value) for item in data.get("findings", [])
               for value in item.get("commits", [])]
    for gate in data.get("gates", []):
        values.append(("gates[].at", gate.get("at", "")))
        values += [("gates[].findings[].commits", value) for item in gate.get("findings", [])
                   for value in item.get("commits", [])]
    for field, value in values:
        for word in words(str(value)):
            yield f"scripts/final_review.json {field}", word


def json_commits(value):
    if isinstance(value, dict):
        for key, inner in value.items():
            if key == "commit" and isinstance(inner, str):
                yield inner
            else:
                yield from json_commits(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from json_commits(inner)


def column_cells(text):
    """(line number, cell) of each cell under a COLUMN_HEADS heading of a Markdown table."""
    lines = text.split("\n")
    columns = []
    for number, line in enumerate(lines, 1):
        if not line.startswith("|"):
            columns = []
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        following = lines[number] if number < len(lines) else ""
        if not columns and re.match(r"^\|(?:\s*:?-+:?\s*\|)+\s*$", following):
            columns = [index for index, cell in enumerate(cells) if cell in COLUMN_HEADS]
            continue
        for index in columns:
            if index < len(cells):
                yield number, cells[index]


def positions(root, files):
    """(where, word, strict place) of every word the check holds strictly. A strict place is one
    a resolver reads too, where no exception may stand."""
    found = [(where, word, True) for where, word in record_positions(root)]
    for relative, text in files.items():
        results = relative.startswith("results/") and relative.endswith(".md")
        fixture = relative.startswith("tests/fixtures/")
        if results or (fixture and relative.endswith(".md")):
            for number, line in enumerate(text.split("\n"), 1):
                match = FIELD.match(line)
                if match:
                    found += [(f"{relative}:{number}", word, results) for word in words(match[1])]
        if relative == "docs/numbers.json" or (fixture and relative.endswith(".json")):
            try:
                document = json.loads(text)
            except ValueError:
                document = None
            for value in json_commits(document):
                found += [(f"{relative} \"commit\"", word, False) for word in words(value)]
        if relative == "RESULTS.md" or results:
            found += [(f"{relative}:{number}", word, False)
                      for number, cell in column_cells(text) for word in words(cell)]
        found += [(f"file name {relative}", word, False) for word in words(relative)]
    return found


def literal_positions(files):
    """(where, word) of each literal, and a problem for each entry found nowhere."""
    found, problems = [], []
    for relative, pattern, what in LITERALS:
        text = files.get(relative, "")
        matches = [(text.count("\n", 0, m.start()) + 1, m[1])
                   for m in re.finditer(pattern, text, re.MULTILINE)]
        ids = [(f"{relative}:{number}", word) for number, value in matches for word in words(value)]
        if not ids:
            problems.append(("literal", relative, f"{what} ({pattern}) is no longer found: change "
                             "LITERALS with it"))
        found += ids
    return found, problems


def check(root):
    """(problems, summary, state): each problem (code, where, detail); state as
    commit_ids.history() gives it."""
    problems = []
    try:
        if not (root / commit_ids.MAP).is_file():
            raise commit_ids.MapError(f"{commit_ids.MAP}: there is no map")
        rows = commit_ids.read_map(root)
    except commit_ids.MapError as error:
        return [("map", commit_ids.MAP.as_posix(), str(error))], "", None
    files = dict(text_files(root))
    try:
        resolver = commit_ids.Resolver(root)
    except commit_ids.Unresolved as error:
        return [("history", str(root), str(error))], "", None
    whole = resolver.state == commit_ids.FULL_HISTORY

    for row in rows:
        for other in rows:
            if other is not row and other.cited_id.startswith(row.cited_id):
                problems.append(("two-rows", f"{commit_ids.MAP}:{row.line}",
                                 f"{row.cited_id} is the start of {other.cited_id} too, so the word "
                                 f"{row.cited_id} matches two rows"))
    cited = set()
    for text in files.values():
        cited.update(words(text))
    for row in rows:
        where = f"{commit_ids.MAP}:{row.line}"
        if row.cited_id not in cited:
            problems.append(("row-uncited", where, f"{row.cited_id} stands in no file of the tree"))
        if not whole:
            continue
        if resolver.in_history(row.cited_id):
            problems.append(("row-in-history", where, f"{row.cited_id} is the start of a commit of "
                             "the history as well"))
        if row.commit not in resolver.commits:
            problems.append(("row-commit", where, f"{row.commit} is not in the history of HEAD"))
        elif resolver.commits[row.commit] != row.tree:
            problems.append(("row-tree", where, f"{row.commit}'s tree is "
                             f"{resolver.commits[row.commit]}, not {row.tree}"))

    held, stale = literal_positions(files)
    problems += stale
    every = positions(root, files) + [(where, word, True) for where, word in held]
    used, in_history, through = set(), 0, 0
    for where, word, strict in every:
        excepted = EXCEPTIONS.get(word)
        if excepted and not strict and where.startswith(excepted[0]):
            used.add(word)
            continue
        if not whole:
            many = commit_ids.matching_rows(rows, word)
            if len(many) > 1:
                problems.append(("unresolved", where, f"{word} matches {len(many)} rows of "
                                 f"{commit_ids.MAP}"))
            continue
        try:
            resolver.resolve(word)
        except commit_ids.Unresolved as error:
            problems.append(("unresolved", where, f"{word} {error}"))
            continue
        if resolver.in_history(word):
            in_history += 1
        else:
            through += 1
    for word, (folder, _) in EXCEPTIONS.items():
        if word not in used:
            problems.append(("exception", word, f"EXCEPTIONS lists it for {folder}, and no "
                             "position there holds it: take it out"))
    summary = (f"{len(rows)} rows; {len(every)} ids held where an id stands, "
               + (f"{in_history} in the history, {through} through the map and "
                  f"{len(every) - in_history - through} stand-ins of EXCEPTIONS"
                  if whole else "each matched against the rows only"))
    return problems, summary, resolver.state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--whole-history", action="store_true",
                        help="fail where the tree is a shallow clone or has no .git")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    problems, summary, state = check(root)
    why = f"{root} has no .git" if state == commit_ids.NO_GIT else f"{root} is a shallow clone"
    if args.whole_history and state in (commit_ids.NO_GIT, commit_ids.SHALLOW):
        problems.append(("history-not-whole", str(root), f"{why}, and --whole-history asks for "
                         "the whole history of HEAD: no row's commit or tree, and no id, was "
                         "looked for in it"))
    for code, where, detail in problems:
        print(f"check_commit_ids: FAIL {code} {where}: {detail}")
    if problems:
        return 1
    if state == commit_ids.FULL_HISTORY:
        print(f"check_commit_ids: ok, {summary}")
    else:
        print(f"check_commit_ids: ok, {summary}; history not checked: {why}, so no row's commit or "
              "tree, and no id, was looked for in it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
