"""Reads scripts/commit_ids.csv and resolves a commit id: the one module that does.

The owner rewrote this repository's history twice (docs/NOTES.md, "Commit ids of the earlier
history"): every commit got a new id, and the trees stayed. Ids written before then are kept as
written; scripts/commit_ids.csv gives, for each one the tree cites, the commit of this history
with the same tree:

    cited_id,commit,tree

cited_id is the id as the files carry it, in its longest cited form; commit is the full id of
the commit of this history with the same tree; tree is that tree. Rows are sorted by cited_id in
plain byte order, with LF line ends and nothing else in the file.

A word of 7 to 40 lowercase hex digits resolves (Resolver.resolve) to the one commit of the
history of HEAD that it is the start of, or else, through the map, to the commit of the one row
whose cited id it is the start of, when that commit is in the history of HEAD and has the row's
tree. A row carries the longest form in which any file cites its id, and a word resolves through
it only as that form or a start of it, so that nothing resolves through the map in a form longer
than any file cites: a wrong id that merely begins with a row's cited id resolves nowhere.
"The history" is the list of commits HEAD reaches (`git log HEAD`), and never an object that
merely lies in the object store: a commit left over from before the rewrite, or from a branch
since deleted, does not count. A word that resolves both ways, or names two commits, or matches
two rows, does not resolve, so that the two can never disagree in silence.

read_map() gives the rows, and () where the file is absent, as in a scratch repository of a
test: an old id then resolves nowhere. A malformed map raises MapError, so that no resolver
reads part of it. tracked() gives the paths git tracks, None without .git. history() gives
where the tree stands (NO_GIT, SHALLOW or FULL) and the commits of HEAD's history with their
trees. Each git is started through scripts/git_env.py.
scripts/check_commit_ids.py holds the map to the tree; scripts/review_report.py,
scripts/check_predictions.py and scripts/test_check_predictions.py resolve through Resolver.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import git_env  # noqa: E402

MAP = Path("scripts") / "commit_ids.csv"
HEADER = "cited_id,commit,tree"
CITED = re.compile(r"[0-9a-f]{7,40}\Z")
FULL = re.compile(r"[0-9a-f]{40}\Z")
# The whole value of each kind of place where an id stands, in the forms the tree uses, no wider.
# An id with a digit too many, a letter after it or capitals is none. A parenthesis after an id
# is one of the closed set the tree writes, which holds no further id.
NOTE = r"(?: \((?:clean|exported by debian_sync\.sh|with uncommitted changes)\))?"
# A `- commit:` or `- Commit:` line of a results file or a fixture: one id, then nothing or a
# parenthesis of NOTE. Of these files, check_predictions.py reads and orders the measured commit
# of those its RESULT_PATTERNS name; for the rest the id is held to resolve, and nothing orders it.
FIELD_VALUE = re.compile(r"[0-9a-f]{7,40}" + NOTE + r"\Z")
# The same line in a file check_commit_ids.PROSE names, which check_predictions.py does not read:
# one id, then ", " and prose whose first word is no id. An id in the prose is held to resolve,
# and nothing orders it.
PROSE_VALUE = re.compile(r"[0-9a-f]{7,40}, [a-z]*[g-z][^\n]*\Z")
# A summed results file's `- Commits:` line (check_predictions.SUMMED), as
# scripts/oracle_sessions.py writes it: ids separated by ", ", or none; check_predictions.py
# reads and orders each, and scripts/results_table.py copies them into RESULTS.md.
SUMMED_VALUE = re.compile(r"(?:[0-9a-f]{7,40}(?:, [0-9a-f]{7,40})*|none)\Z")
# A "commit" member of docs/numbers.json or a JSON fixture: one id, then nothing or a parenthesis
# of NOTE.
MEMBER_VALUE = re.compile(r"[0-9a-f]{7,40}" + NOTE + r"\Z")
# A Commit column's cell in results/*.md: one id in backticks, or ids separated by ", ", then
# nothing or a parenthesis of NOTE.
CELL_VALUE = re.compile(r"(?:`[0-9a-f]{7,40}`|[0-9a-f]{7,40}(?:, [0-9a-f]{7,40})*" + NOTE + r")\Z")
# A Commit column's cell in RESULTS.md, as scripts/results_table.py writes it: ids in backticks.
PAGE_CELL_VALUE = re.compile(r"`[0-9a-f]{7,40}`(?:, `[0-9a-f]{7,40}`)*\Z")


def id_value(value, form=FIELD_VALUE):
    """Whether value is the whole value of a place where an id stands, in that kind's form."""
    return isinstance(value, str) and form.match(value) is not None


class DuplicateKey(ValueError):
    """A JSON object that holds a key twice; the message names the key."""


# The deepest nesting of arrays and objects a JSON text of the id positions may have, far past
# what any of them holds: the checks that walk a document recurse once a level, and Python stops
# a recursion at 1,000 frames by default.
JSON_DEPTH = 100


class TooDeep(ValueError):
    """A JSON text that nests arrays and objects more than JSON_DEPTH deep, or deeper than the
    JSON reader can read; the message says which."""


def json_document(text):
    """The value of a JSON text of the id positions, as json.loads reads it, except that an
    object holding a key twice, at any depth, raises DuplicateKey: json.loads keeps the last
    value alone, so the key written twice would pass, and a check that reads the file's values,
    as of the record, docs/numbers.json and the JSON fixtures, would never see the first; in the
    literals' file, whose literal is found in its text, both values stand. A text that nests
    arrays and objects more than JSON_DEPTH deep, found by nested(), which does not recurse, or
    so deep that the reader itself gives up (it raises RecursionError), raises TooDeep, before
    any check walks the value by recursion."""
    def pairs(items):
        seen = set()
        for key, _ in items:
            if key in seen:
                raise DuplicateKey(f"holds the key {key!r} twice in one object, and a JSON reader "
                                   "keeps the last value alone")
            seen.add(key)
        return dict(items)
    try:
        return nested(json.loads(text, object_pairs_hook=pairs))
    except RecursionError as error:
        raise TooDeep(f"nests arrays and objects deeper than the JSON reader can read: {error}") \
            from None


def nested(value):
    """value, once it is found to nest arrays and objects JSON_DEPTH deep at most, the outermost
    counting 1; TooDeep otherwise. It walks with a list of its own, not by recursion."""
    stack = [(value, 1)]
    while stack:
        inner, depth = stack.pop()
        if isinstance(inner, (dict, list)):
            if depth > JSON_DEPTH:
                raise TooDeep(f"nests arrays and objects more than {JSON_DEPTH} deep, past the "
                              "depth the checks read")
            stack.extend((item, depth + 1)
                         for item in (inner.values() if isinstance(inner, dict) else inner))
    return value


# Where the tree stands: not a git work tree (a copy without .git), a shallow clone, or a clone
# that holds the whole history of HEAD.
NO_GIT, SHALLOW, FULL_HISTORY = "no .git", "shallow", "full"


class MapError(Exception):
    """scripts/commit_ids.csv is not in its form; nothing of it is used."""


class Unresolved(Exception):
    """A word that resolves to no one commit of the history; the message says why."""


@dataclass(frozen=True)
class Row:
    cited_id: str
    commit: str
    tree: str
    line: int


def parse_map(text):
    """The rows of the map's text, held to its form; MapError on the first fault."""
    if "\r" in text:
        raise MapError(f"{MAP}: a carriage return: line ends are LF only")
    if not text.endswith("\n"):
        raise MapError(f"{MAP}: the last line has no line end")
    lines = text[:-1].split("\n")
    if lines[0] != HEADER:
        raise MapError(f"{MAP}:1: the header is {lines[0]!r}, not {HEADER!r}")
    rows = []
    for number, line in enumerate(lines[1:], 2):
        fields = line.split(",")
        if len(fields) != 3 or not CITED.match(fields[0]) or not FULL.match(fields[1]) or \
                not FULL.match(fields[2]):
            raise MapError(f"{MAP}:{number}: {line!r} is not a cited id of 7 to 40 lowercase hex "
                           "digits, a full commit id and a full tree id, comma-separated")
        if rows and fields[0] <= rows[-1].cited_id:
            raise MapError(f"{MAP}:{number}: {fields[0]} is not after {rows[-1].cited_id}: the "
                           "rows are sorted by cited_id in byte order, each given once")
        rows.append(Row(fields[0], fields[1], fields[2], number))
    return tuple(rows)


def read_map(root):
    """The map's rows at root, () where it has no map file."""
    path = Path(root) / MAP
    if not path.is_file():
        return ()
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise MapError(f"{MAP}: not UTF-8") from None
    return parse_map(text)


def history(root):
    """(state, commits): NO_GIT where root has no .git, else SHALLOW or FULL_HISTORY by git's
    own answer, and the commits HEAD reaches, as {commit: tree}. In a shallow clone those are the
    commits it holds. A git that fails raises Unresolved: no answer is taken for an empty
    history."""
    root = Path(root)
    if not (root / ".git").exists():
        return NO_GIT, {}
    done = git_env.run(["git", "-C", str(root), "rev-parse", "--is-shallow-repository"],
                       capture_output=True, text=True, check=False)
    if done.returncode != 0 or done.stdout.strip() not in ("true", "false"):
        raise Unresolved(f"git could not say whether {root} is a shallow clone: "
                         f"{done.stderr.strip() or done.stdout.strip()}")
    state = SHALLOW if done.stdout.strip() == "true" else FULL_HISTORY
    listed = git_env.run(["git", "-C", str(root), "log", "--format=%H %T", "HEAD"],
                         capture_output=True, text=True, check=False)
    if listed.returncode != 0:
        raise Unresolved(f"git could not list the history of HEAD in {root}: "
                         f"{listed.stderr.strip()}")
    commits = dict(line.split(" ") for line in listed.stdout.splitlines())
    return state, commits


def tracked(root):
    """The paths git tracks at root (`git ls-files`), relative and with /, or None where root has
    no .git. A git that fails raises Unresolved."""
    root = Path(root)
    if not (root / ".git").exists():
        return None
    listed = git_env.run(["git", "-C", str(root), "ls-files", "-z"],
                         capture_output=True, text=True, check=False)
    if listed.returncode != 0:
        raise Unresolved(f"git could not list the tracked files of {root}: "
                         f"{listed.stderr.strip()}")
    return {name for name in listed.stdout.split("\0") if name}


def matching_rows(rows, word):
    """The rows a word matches: those whose cited id it is the start of. A word that only begins
    with a row's cited id matches no row, since no file cites that row's commit in that form."""
    return [row for row in rows if row.cited_id.startswith(word)]


class Resolver:
    """The map and the history of HEAD at root, read once; resolve() for each word."""

    def __init__(self, root):
        self.root = Path(root)
        self.state, self.commits = history(self.root)
        self.rows = read_map(self.root)

    def in_history(self, word):
        return [commit for commit in self.commits if commit.startswith(word)]

    def resolve(self, word):
        """The full id of the commit of HEAD's history that word names, in the history or
        through the map; Unresolved, saying why, otherwise."""
        if not CITED.match(word):
            raise Unresolved("is not 7 to 40 lowercase hex digits")
        found = self.in_history(word)
        rows = matching_rows(self.rows, word)
        if len(found) > 1:
            raise Unresolved(f"is the start of {len(found)} commits of the history")
        if len(rows) > 1:
            raise Unresolved(f"matches {len(rows)} rows of {MAP}: "
                             + ", ".join(row.cited_id for row in rows))
        if found and rows:
            raise Unresolved(f"names {found[0][:12]} of the history and matches {MAP}'s row "
                             f"{rows[0].cited_id} as well")
        if found:
            return found[0]
        if not rows:
            raise Unresolved(f"is not in the history and matches no row of {MAP}")
        row = rows[0]
        if row.commit not in self.commits:
            raise Unresolved(f"is not in the history, and {MAP}:{row.line} maps it to "
                             f"{row.commit[:12]}, which is not in the history either")
        if self.commits[row.commit] != row.tree:
            raise Unresolved(f"is not in the history, and {MAP}:{row.line} maps it to "
                             f"{row.commit[:12]}, whose tree is not the row's {row.tree[:12]}")
        return row.commit
