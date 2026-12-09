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
- field: the one field line of each results file (results/*.md) and Markdown fixture
  (tests/fixtures/), `- commit:` or `- Commit:`, and in the summed results/oracle_sessions.md
  `- Commits:`. A file NO_FIELD lists holds none; every other holds exactly one.
- json: each "commit" member of docs/numbers.json and of the JSON fixtures under tests/fixtures/.
- column: each cell of a table column headed Commit, Commits or Commits read, in RESULTS.md and
  results/*.md: the generated pages and results/run_log.md. results/predictions.md has no such
  column or field, and is held by rows only.
- literal: each of LITERALS, the strings scripts, tests and fault files use as ids: the six
  rewording commits test_check_predictions.py resolves (Rewordings.STEPS), and the RESULTS.md
  rows and results-file fields copied into test_results_table.py, faults/readme.json and
  test_demo.py. Each must still be found, or its entry is stale.
- file name: a path of the tree with such a word in it (none today).

The field is a position by file, not by the look of a line: a results file or Markdown fixture
that NO_FIELD does not list and that holds no field line, or two or more, fails (field), and so
does a NO_FIELD entry that holds one or is no file. So a field lost, or renamed into prose such
as `- commit_id:` or `1. commit:`, cannot take its id out of the count in silence. Any other
line is prose, held by rows only.

In each position the whole value must be an id, in the form that kind of position uses in the
tree, no wider, and anything else fails, naming the value (malformed): a record field holds
exactly one id of 7 to 40 lowercase hex digits; a `- commit:` or `- Commit:` field one id, then
nothing or a parenthesis of the tree's closed set, (clean), (exported by debian_sync.sh) or
(with uncommitted changes) (commit_ids.FIELD_VALUE), or, in a file PROSE lists, one id then ", "
and prose (PROSE_VALUE); the summed file's `- Commits:` ids separated by ", ", or none
(SUMMED_VALUE); a "commit" member one id, then nothing or such a parenthesis (MEMBER_VALUE); a
cell of results/*.md one id in backticks, or ids separated by ", " then nothing or such a
parenthesis (CELL_VALUE), and a cell of RESULTS.md ids each in backticks (PAGE_CELL_VALUE); a
literal one id, or ids each in quotes inside parentheses and commas. So an id with a digit too
many, a letter or _ after it, capitals, and in a field a second id, backticks, another
parenthesis or prose outside PROSE, fails where it stands. `- Commits:` outside the summed file,
and `- commit:` in it, fail.

Who orders a field's id: check_predictions.py reads the field of the results files its
RESULT_PATTERNS name, takes one id alone there and orders it, and orders each id of the summed
file's `- Commits:`. The fields of the other results files and of the fixtures are held here to
their form and must resolve, and nothing orders them, since no prediction governs those files; nor
is a further id in the prose of a PROSE file ordered, though it must resolve. A file or record
without the member or column has no position there. In a Commit column of results/*.md, an empty
cell (a totals row) and unknown (a run that never recorded its commit) are the values that are not
ids, and `unknown` and `none` in RESULTS.md, the latter as results_table.py writes a summed none.
Every JSON file of these positions is read through commit_ids.json_document: the record,
docs/numbers.json and the JSON fixtures for their values, and each JSON file of LITERALS
(faults/readme.json), whose literal is found in its text, to be parsed only. Such a file that does
not parse, that holds a key twice in one object, at any depth, which a JSON reader would read as
the last value alone, or that nests arrays and objects more than commit_ids.JSON_DEPTH deep, or
deeper than the JSON reader can read, fails (json), named; and a file of positions that holds a
NUL byte or is not UTF-8 fails (unreadable), never dropped unseen.

EXCEPTIONS lists the stand-ins that fixtures write where a record has its commit, which no
history holds; each holds only in its own folder, and each must still be used.

Not held: the tree's pins (.github/workflows/ci.yml's actions, cmake/ItchDependencies.cmake's
dependencies, scripts/data_manifest.json's and BENCHMARKS.md's sources) name commits of other
repositories; and in prose, a word cannot be told from an old id that has no row, from a commit
never on the published line (three are cited; docs/NOTES.md, "Commit ids of the earlier
history"), from a hash or from a
number, by a clone of this history alone. There the check holds the rows instead:

- each row's cited id stands as a whole word in a file of the tree other than the map, so that
  the list cannot grow by itself (row-uncited); where the tree has a .git, only the files git
  tracks count (`git ls-files`, read as the work tree holds them), so an untracked file cites
  nothing; without one, every file of the walk counts;
- no row's cited id is the start of another's, so that no row's own form matches two rows
  (two-rows); a shorter word that is the start of two rows' cited ids fails where an id stands
  (unresolved), with the whole history or without it;
- no row's cited id is the start of a commit of the history, which would resolve both ways
  (row-in-history);
- each row's commit is in the history of HEAD (row-commit) and has the row's tree (row-tree);
- the map is in its form: its header, three fields of hex a line, sorted, LF (map).

What it cannot see: a wrong id in prose, or in a pin; an id that is wrong but names another commit
of the history or matches another row; an id written in capitals in prose; in a file outside the
positions, that the file is not UTF-8, which it reads with its bad bytes replaced, and an id split
by a bad byte, or any id where the file holds a NUL byte, which it does not read: either, like an id
written in capitals in prose, counts as no citation of a row, and fails (row-uncited) only where
that file was the row's only citer. And from a clone of this history alone, that the old id had that
tree: that was shown once, from the earlier objects (docs/NOTES.md).

Without the whole history, in a tree with no .git (a copy, as on the Linux host) or a shallow clone
(as actions/checkout makes by default), it holds what needs none: the map's form, rows cited, rows
that overlap, a word matching two rows, the files' field lines, the forms of the values, the JSON
files that must parse, the files of positions that must be readable, stale literals and exceptions;
then its last line says the history was not checked, and why, rather than a bare ok. With
--whole-history, which CI's step passes on a clone with the whole history, such a tree fails instead
(history-not-whole), after the same checks; check.sh's gates stage does not pass it.

Each violation prints as `check_commit_ids: FAIL <code> <where>: <detail>`.

Exit codes: 0 passed, 1 a violation, 2 bad usage.
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_predictions  # noqa: E402
import commit_ids  # noqa: E402
import gates  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
WORD = re.compile(r"(?<![0-9A-Za-z_])[0-9a-f]{7,40}(?![0-9A-Za-z_])")
# The field: a line that begins with exactly one of these. Any other line is prose.
FIELD = re.compile(r"^- (commit|Commit|Commits):(.*)$")
# The summed results files, whose one field is `- Commits:`, listing the commits of the files they
# sum, each of which check_predictions.py reads and orders.
SUMMED = tuple(f"results/{name}" for name in check_predictions.SUMMED)
# The files of the field that hold no field, each by name; each must still be a file without one.
# Every other results/*.md and tests/fixtures/**/*.md holds exactly one field line.
NO_FIELD = (
    "results/predictions.md",
    "results/run_log.md",
    "tests/fixtures/gate_numbers/README.md",
    "tests/fixtures/gate_numbers/RESULTS.md",
    "tests/fixtures/gate_numbers/results/bench_one.md",
    "tests/fixtures/gate_numbers/results/bench_two.md",
    "tests/fixtures/gate_numbers/results/modes.md",
    "tests/fixtures/gate_numbers/results/predictions.md",
    "tests/fixtures/predictions/results/bench_fixture.md",
    "tests/fixtures/predictions/results/predictions.md",
    "tests/fixtures/predictions/results/run_log.md",
)
# The files whose field is one id, then ", " and prose (commit_ids.PROSE_VALUE), each by name;
# none may be a file check_predictions.py reads, and each must still be a file. Their field must
# have that form, so an entry whose field has lost its prose fails as malformed.
PROSE = ("results/final_review.md", "results/fuzz_30min_mac.md")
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
# A literal's whole value: one id, or ids each in quotes, within parentheses and commas.
LITERAL_VALUE = re.compile(r'(?:[0-9a-f]{7,40}|[(), ]*(?:"[0-9a-f]{7,40}"[(), ]*)+)\Z')
# Stand-ins a fixture writes where a record has its commit, by the folder each may stand in.
EXCEPTIONS = {
    "abcdef012345": ("tests/fixtures/", "a bench fixture's stand-in commit, which no history holds"),
    "0123456789ab": ("tests/fixtures/", "a chase fixture's stand-in commit, which no history holds"),
}


def position_file(relative):
    """Whether a file of this path holds positions: a results file, a fixture, docs/numbers.json,
    RESULTS.md, the record or a file of LITERALS."""
    return ((relative.startswith("results/") and relative.endswith(".md"))
            or (relative.startswith("tests/fixtures/") and relative.endswith((".md", ".json")))
            or relative in ("docs/numbers.json", "RESULTS.md", "scripts/final_review.json")
            or relative in {entry[0] for entry in LITERALS})


def text_files(root, unreadable):
    """(relative path, text) of each text file of the tree, as gates.py walks it, the map left out.
    A file of positions that holds a NUL byte or is not UTF-8 goes to unreadable, and is never
    dropped unseen."""
    for path in gates.walk(root):
        relative = path.relative_to(root).as_posix()
        if relative == commit_ids.MAP.as_posix():
            continue
        if position_file(relative):
            data = path.read_bytes()
            try:
                text = None if b"\0" in data else data.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            if text is None:
                unreadable.append(("unreadable", relative, "holds a NUL byte or is not UTF-8, so "
                                   "its ids cannot be read"))
        else:
            text = gates.read_text(path)
        if text is not None:
            yield relative, text


def words(text):
    return WORD.findall(text)


ABSENT = object()


def json_read(relative, text, malformed):
    """The value of a JSON file of positions, read through commit_ids.json_document, or ABSENT:
    a text that holds a key twice in one object, nests too deep or does not parse goes to
    malformed (json), named by its file."""
    try:
        return commit_ids.json_document(text)
    except (commit_ids.DuplicateKey, commit_ids.TooDeep) as error:
        malformed.append(("json", relative, str(error)))
    except ValueError as error:
        malformed.append(("json", relative, f"does not parse: {error}"))
    return ABSENT


def record_positions(root, malformed):
    """(where, word) of the id fields of scripts/final_review.json; each field present whose
    value is not one id goes to malformed as (where, value). A field the record does not have
    is no position."""
    path = root / "scripts" / "final_review.json"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except ValueError as error:
        malformed.append(("json", "scripts/final_review.json", f"does not parse: {error}"))
        return
    data = json_read("scripts/final_review.json", text, malformed)
    if data is ABSENT:
        return
    values = [("checked_at", data.get("checked_at", ABSENT))]
    values += [("rechecked[].at", item.get("at", ABSENT)) for item in data.get("rechecked", [])]
    values += [("reviewers[].commits", value) for item in data.get("reviewers", [])
               for value in item.get("commits", [])]
    values += [("findings[].commits", value) for item in data.get("findings", [])
               for value in item.get("commits", [])]
    for gate in data.get("gates", []):
        values.append(("gates[].at", gate.get("at", ABSENT)))
        values += [("gates[].findings[].commits", value) for item in gate.get("findings", [])
                   for value in item.get("commits", [])]
    for field, value in values:
        where = f"scripts/final_review.json {field}"
        if value is ABSENT:
            continue
        if not (isinstance(value, str) and commit_ids.CITED.match(value)):
            malformed.append(("malformed", where, f"{value!r} is not one id of 7 to 40 lowercase "
                              "hex digits"))
        for word in words(str(value)):
            yield where, word


def json_commits(value):
    """Every "commit" member's value, whatever it holds."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if key == "commit":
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
        if re.match(r"^\|(?:\s*:?-+:?\s*\|)+\s*$", line):
            continue
        for index in columns:
            if index < len(cells):
                yield number, cells[index]


def not_an_id(where, value, form):
    return ("malformed", where, f"{value!r} is not {form}")


# What each kind of position holds, as not_an_id names it.
FIELD_FORM = ("one id of 7 to 40 lowercase hex digits, with nothing after it but one of the "
              "parentheses (clean), (exported by debian_sync.sh) and (with uncommitted changes)")
PROSE_FORM = "one id of 7 to 40 lowercase hex digits, then \", \" and prose"
SUMMED_FORM = "ids of 7 to 40 lowercase hex digits separated by \", \", or none"
MEMBER_FORM = ("one id of 7 to 40 lowercase hex digits, with nothing after it but one of the "
               "parentheses of a field")
CELL_FORM = ("one id of 7 to 40 lowercase hex digits in backticks, or ids separated by \", \" "
             "with nothing after them but one of the parentheses of a field, or unknown")
PAGE_CELL_FORM = "ids of 7 to 40 lowercase hex digits each in backticks, `unknown` or `none`"


def field_file(relative):
    """Whether a file of this path holds the field: a results file or a Markdown fixture."""
    return ((relative.startswith("results/") and relative.count("/") == 1
             and relative.endswith(".md"))
            or (relative.startswith("tests/fixtures/") and relative.endswith(".md")))


def predictions_read(relative):
    """Whether check_predictions.py reads this file, and orders the commit of its field."""
    name = relative[len("results/"):]
    return (relative.startswith("results/") and "/" not in name
            and (any(fnmatch.fnmatchcase(name, pattern)
                     for pattern in check_predictions.RESULT_PATTERNS)
                 or name in check_predictions.SUMMED))


def field_positions(relative, text, malformed):
    """(where, word) of the field of a results file or fixture. Its field lines go to malformed
    when there are none, or two or more, unless NO_FIELD lists it, and when a value is not its
    kind's form."""
    lines = [(number, match) for number, match in
             ((number, FIELD.match(line)) for number, line in enumerate(text.split("\n"), 1))
             if match]
    if relative in NO_FIELD:
        if lines:
            malformed.append(("field", relative, f"NO_FIELD lists it, and line {lines[0][0]} is "
                              "a field: remove it from NO_FIELD"))
    else:
        if not lines:
            malformed.append(("field", relative, "holds no `- commit:` line, and NO_FIELD does "
                              "not list it"))
        if len(lines) > 1:
            malformed.append(("field", relative, f"holds {len(lines)} field lines, at lines "
                              + ", ".join(str(number) for number, _ in lines) + "; it holds one"))
    summed = relative in SUMMED
    for number, match in lines:
        where = f"{relative}:{number}"
        if (match[1] == "Commits") != summed:
            malformed.append(("malformed", where, f"`- {match[1]}:` is not its field: "
                              + ", ".join(SUMMED) + " holds `- Commits:`, and every other file "
                              "`- commit:` or `- Commit:`"))
            continue
        if summed:
            form, name = commit_ids.SUMMED_VALUE, SUMMED_FORM
        elif relative in PROSE:
            form, name = commit_ids.PROSE_VALUE, PROSE_FORM
        else:
            form, name = commit_ids.FIELD_VALUE, FIELD_FORM
        if not (match[2].startswith(" ") and commit_ids.id_value(match[2][1:], form)):
            # As written, a carriage return of a CRLF line shown as \r, never stripped away; a value
            # with no space after the colon is named so.
            malformed.append(not_an_id(where, match[2][1:], name) if match[2].startswith(" ")
                             else ("malformed", where, f"`- {match[1]}:` has no space after its "
                                   f"colon: {match[2]!r}"))
    return [(f"{relative}:{number}", word) for number, match in lines for word in words(match[2])]


def listed_files(files):
    """A problem for each entry of NO_FIELD or PROSE that is no longer true of the tree."""
    problems = [("field", relative, "NO_FIELD lists it, and it is no file of the tree")
                for relative in NO_FIELD if relative not in files]
    for relative in PROSE:
        if relative not in files:
            problems.append(("field", relative, "PROSE lists it, and it is no file of the tree"))
        elif predictions_read(relative):
            problems.append(("field", relative, "PROSE lists it, and check_predictions.py reads "
                             "it, which takes one id alone"))
    return problems


def positions(root, files, malformed):
    """(where, word, strict place) of every word the check holds strictly. A strict place is one
    a resolver reads too, where no exception may stand. A value of a position that is not an id
    in its kind's form, and a JSON file of positions that does not parse, holds a key twice in
    one object or nests too deep (json_read), go to malformed. Every JSON file of positions is
    read through json_read: the record, docs/numbers.json and the JSON fixtures for their values,
    and each JSON file of LITERALS, whose literal is found in its text, to be parsed only."""
    found = [(where, word, True) for where, word in record_positions(root, malformed)]
    literal_json = {entry[0] for entry in LITERALS if entry[0].endswith(".json")}
    for relative, text in files.items():
        results = relative.startswith("results/") and relative.endswith(".md")
        fixture = relative.startswith("tests/fixtures/")
        if field_file(relative):
            found += [(where, word, results)
                      for where, word in field_positions(relative, text, malformed)]
        if relative in literal_json:
            json_read(relative, text, malformed)
        if relative == "docs/numbers.json" or (fixture and relative.endswith(".json")):
            document = json_read(relative, text, malformed)
            for value in json_commits(document):
                if not commit_ids.id_value(value, commit_ids.MEMBER_VALUE):
                    malformed.append(not_an_id(f"{relative} \"commit\"", value, MEMBER_FORM))
                found += [(f"{relative} \"commit\"", word, False) for word in words(str(value))]
        if relative == "RESULTS.md" or results:
            page = relative == "RESULTS.md"
            form, name, others = ((commit_ids.PAGE_CELL_VALUE, PAGE_CELL_FORM,
                                   ("`unknown`", "`none`"))
                                  if page else (commit_ids.CELL_VALUE, CELL_FORM, ("", "unknown")))
            for number, cell in column_cells(text):
                if cell not in others and not commit_ids.id_value(cell, form):
                    malformed.append(not_an_id(f"{relative}:{number}", cell, name))
                found += [(f"{relative}:{number}", word, False) for word in words(cell)]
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
        problems += [("malformed", f"{relative}:{number}", f"{value!r} is not one id, or ids each "
                      "in quotes within parentheses and commas")
                     for number, value in matches if not LITERAL_VALUE.match(value)]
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
    unreadable = []
    files = dict(text_files(root, unreadable))
    problems += unreadable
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
    try:
        listed = commit_ids.tracked(root)
    except commit_ids.Unresolved as error:
        return [("history", str(root), str(error))], "", None
    cited = set()
    for relative, text in files.items():
        if listed is None or relative in listed:
            cited.update(words(text))
    for row in rows:
        where = f"{commit_ids.MAP}:{row.line}"
        if row.cited_id not in cited:
            problems.append(("row-uncited", where, f"{row.cited_id} stands in no "
                             f"{'file' if listed is None else 'tracked file'} of the tree"))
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
    # A listed file that cannot be read is a file of the tree, which unreadable already names.
    malformed = listed_files({**files, **{where: "" for _, where, _ in unreadable}})
    every = positions(root, files, malformed) + [(where, word, True) for where, word in held]
    problems += malformed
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
