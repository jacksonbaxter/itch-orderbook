#!/usr/bin/env python3
"""scripts/commit_ids.py and scripts/check_commit_ids.py on scratch repositories of their own.

Every scratch repository is made here, by Scratch, in a folder of the system temp folder that
lies in no git work tree (the test refuses to start otherwise), with its own HOME, its own
temporary folder and an empty git config, set in os.environ for the test's run so that every
git the test or the code under test starts reads nothing of this machine's. Each git is started
through scripts/git_env.py. No id of either history is written here: every id a test cites is
made by its own repository, or made up from one.

    python3 -B scripts/test_commit_ids.py
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_commit_ids  # noqa: E402
import commit_ids  # noqa: E402
import git_env  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent


def enclosing_work_tree(path):
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            return folder
    return None


class Scratch:
    """A scratch folder for one test, outside every work tree, removed after it; HOME, TMPDIR and
    git's global config are its own while the test runs."""

    def __init__(self, test):
        temp = Path(tempfile.gettempdir()).resolve()
        if enclosing_work_tree(temp) is not None:
            raise AssertionError(f"refusing to start: the temp folder {temp} lies in the git work "
                                 f"tree {enclosing_work_tree(temp)}; set TMPDIR elsewhere")
        self.root = Path(tempfile.mkdtemp(prefix="test_commit_ids_")).resolve()
        test.addCleanup(shutil.rmtree, self.root, True)
        for name in ("home", "tmp", "no-hooks"):
            (self.root / name).mkdir()
        (self.root / "gitconfig").write_text("", encoding="utf-8")
        own = {"HOME": str(self.root / "home"), "TMPDIR": str(self.root / "tmp"),
               "GIT_CONFIG_GLOBAL": str(self.root / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
        patcher = mock.patch.dict(os.environ, own)
        patcher.start()
        test.addCleanup(patcher.stop)
        tempdir = mock.patch.object(tempfile, "tempdir", str(self.root / "tmp"))
        tempdir.start()
        test.addCleanup(tempdir.stop)
        self.clock = 1793433600

    def git(self, *args, cwd=None):
        """The scratch repositories' git, in the scratch folder only; its output."""
        for arg in args:
            if str(arg).startswith("/") and not Path(arg).resolve().is_relative_to(self.root):
                raise AssertionError(f"refusing to point the scratch git at {arg}")
        self.clock += 60
        when = f"@{self.clock} +0000"
        done = git_env.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.org",
                            "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main",
                            "-c", f"core.hooksPath={self.root / 'no-hooks'}", *map(str, args)],
                           cwd=cwd or self.root, capture_output=True, text=True, check=False,
                           env={**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})
        if done.returncode != 0:
            raise AssertionError(f"the scratch repository's {args[:3]} failed: {done.stderr}")
        return done.stdout

    def repo(self, name="repo"):
        root = self.root / name
        self.git("init", "-q", root)
        return root

    def commit(self, root, files=None, message="a scratch commit"):
        """Writes the files ({path: text}), commits everything, and gives the commit's full id."""
        for path, text in (files or {}).items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        self.git("-C", root, "add", "-A")
        self.git("-C", root, "commit", "-q", "--allow-empty", "-m", message)
        return self.git("-C", root, "rev-parse", "HEAD").strip()

    def tree(self, root, commit):
        return self.git("-C", root, "rev-parse", f"{commit}^{{tree}}").strip()

    def stray(self, root):
        """A commit object that lies in the store and that HEAD does not reach: made on a branch
        since deleted, with its reflog kept."""
        self.git("-C", root, "checkout", "-q", "-b", "stray")
        commit = self.commit(root, {"stray.txt": "a stray change\n"}, "on a branch since deleted")
        self.git("-C", root, "checkout", "-q", "main")
        self.git("-C", root, "branch", "-q", "-D", "stray")
        return commit

    def shallow_clone(self, source, name="shallow"):
        target = self.root / name
        self.git("clone", "-q", "--depth", "1", f"file://{source}", target)
        return target


def earlier(commit, taken=()):
    """An id of no history, made from a commit's: its digits in reverse, which the history
    holds the start of only by a chance of about one in 2**28 for each commit."""
    made = commit[::-1]
    assert made not in taken
    return made


def map_text(*rows):
    """The map's text for (cited id, commit, tree) rows, sorted."""
    return "".join(f"{line}\n" for line in [commit_ids.HEADER, *sorted(",".join(r) for r in rows)])


class Map(unittest.TestCase):
    """The map's form, read without git."""

    ROW = ("a" * 7, "b" * 40, "c" * 40)

    def test_a_map_in_its_form_is_read(self):
        rows = commit_ids.parse_map(map_text(self.ROW, ("d" * 12, "e" * 40, "f" * 40)))
        self.assertEqual([(r.cited_id, r.commit, r.tree, r.line) for r in rows],
                         [(*self.ROW, 2), ("d" * 12, "e" * 40, "f" * 40, 3)])

    def test_a_wrong_header_is_refused(self):
        with self.assertRaisesRegex(commit_ids.MapError, "the header is"):
            commit_ids.parse_map(map_text(self.ROW).replace("cited_id,commit", "old,new"))

    def test_a_malformed_line_is_refused(self):
        for line in ("a" * 6 + "," + "b" * 40 + "," + "c" * 40, "a" * 7 + "," + "b" * 39 + "," + "c" * 40,
                     "a" * 7 + "," + "b" * 40, "A" * 7 + "," + "b" * 40 + "," + "c" * 40,
                     "a" * 7 + "," + "b" * 40 + "," + "c" * 40 + ",2026-12-05", ""):
            with self.subTest(line=line):
                with self.assertRaisesRegex(commit_ids.MapError, "is not a cited id"):
                    commit_ids.parse_map(f"{commit_ids.HEADER}\n{line}\n")

    def test_an_unsorted_map_is_refused(self):
        text = f"{commit_ids.HEADER}\n{'d' * 7},{'b' * 40},{'c' * 40}\n{'a' * 7},{'b' * 40},{'c' * 40}\n"
        with self.assertRaisesRegex(commit_ids.MapError, "sorted by cited_id"):
            commit_ids.parse_map(text)
        with self.assertRaisesRegex(commit_ids.MapError, "sorted by cited_id"):
            commit_ids.parse_map(map_text(self.ROW) + ",".join(self.ROW) + "\n")

    def test_a_carriage_return_or_no_last_line_end_is_refused(self):
        with self.assertRaisesRegex(commit_ids.MapError, "LF only"):
            commit_ids.parse_map(map_text(self.ROW).replace("\n", "\r\n"))
        with self.assertRaisesRegex(commit_ids.MapError, "no line end"):
            commit_ids.parse_map(map_text(self.ROW)[:-1])

    def test_a_tree_with_no_map_has_no_rows(self):
        self.assertEqual(commit_ids.read_map(Scratch(self).root), ())


class Resolve(unittest.TestCase):
    """commit_ids.Resolver on a scratch history: by its start in the history of HEAD, or through
    one row whose commit HEAD reaches with the row's tree, and nothing else."""

    def setUp(self):
        self.scratch = Scratch(self)
        self.root = self.scratch.repo()
        self.first = self.scratch.commit(self.root, {"a.txt": "one\n"})
        self.head = self.scratch.commit(self.root, {"a.txt": "two\n"})

    def resolver(self, *rows):
        (self.root / commit_ids.MAP).parent.mkdir(exist_ok=True)
        (self.root / commit_ids.MAP).write_text(map_text(*rows), encoding="utf-8")
        return commit_ids.Resolver(self.root)

    def row(self, cited, commit):
        return (cited, commit, self.scratch.tree(self.root, commit))

    def refused(self, resolver, word, why):
        with self.assertRaisesRegex(commit_ids.Unresolved, why):
            resolver.resolve(word)

    def test_a_word_of_the_history_resolves_by_its_start(self):
        resolver = self.resolver()
        self.assertEqual(resolver.state, commit_ids.FULL_HISTORY)
        for word in (self.first[:7], self.first[:12], self.first):
            self.assertEqual(resolver.resolve(word), self.first)

    def test_an_earlier_id_resolves_through_its_row(self):
        old = earlier(self.first)
        resolver = self.resolver(self.row(old[:12], self.first))
        for word in (old[:7], old[:11], old[:12]):
            with self.subTest(word=word):
                self.assertEqual(resolver.resolve(word), self.first)

    def test_a_word_longer_than_its_rows_form_resolves_nowhere(self):
        # The row carries the longest form cited, so a longer word, a wrong id that merely begins
        # with the row's form among them, is cited nowhere in that form and names no commit.
        old = earlier(self.first)
        resolver = self.resolver(self.row(old[:12], self.first))
        for word in (old[:13], old):
            with self.subTest(word=word):
                self.refused(resolver, word, "is not in the history and matches no row")

    def test_without_its_row_an_earlier_id_resolves_nowhere(self):
        self.refused(self.resolver(), earlier(self.first)[:12], "matches no row")
        (self.root / commit_ids.MAP).unlink()
        self.refused(commit_ids.Resolver(self.root), earlier(self.first)[:12], "matches no row")

    def test_an_object_in_the_store_that_head_does_not_reach_is_refused(self):
        stray = self.scratch.stray(self.root)
        self.assertEqual(self.scratch.git("-C", self.root, "cat-file", "-t", stray).strip(), "commit")
        resolver = self.resolver()
        self.refused(resolver, stray[:12], "is not in the history and matches no row")
        old = earlier(stray)
        resolver = self.resolver(self.row(old[:12], stray))
        self.refused(resolver, old[:12], "which is not in the history either")

    def test_a_row_whose_commit_has_another_tree_is_refused(self):
        old = earlier(self.first)
        self.refused(self.resolver((old[:12], self.first, self.scratch.tree(self.root, self.head))),
                     old[:12], "whose tree is not the row's")

    def test_a_word_matching_two_rows_is_refused(self):
        old = earlier(self.first)
        resolver = self.resolver(self.row(old[:7], self.first), self.row(old[:12], self.head))
        self.refused(resolver, old[:7], "matches 2 rows")
        self.assertEqual(resolver.resolve(old[:12]), self.head)
        # Two rows that part only at their last digit: the word they start with matches both.
        sibling = old[:11] + ("0" if old[11] != "0" else "1")
        resolver = self.resolver(self.row(old[:12], self.first), self.row(sibling, self.head))
        self.refused(resolver, old[:11], "matches 2 rows")
        self.assertEqual(resolver.resolve(old[:12]), self.first)

    def test_a_word_that_starts_two_commits_of_the_history_is_refused(self):
        # Two commits whose ids share their first seven digits cannot be made at will, so the
        # history the resolver read is replaced by two such made-up commits.
        resolver = self.resolver()
        tree = resolver.commits[self.head]
        start = self.head[:7]
        resolver.commits = {start + "0" * 33: tree, start + "1" * 33: tree}
        self.refused(resolver, start, "is the start of 2 commits of the history")
        self.assertEqual(resolver.resolve(start + "1"), start + "1" * 33)

    def test_a_word_that_resolves_both_ways_is_refused(self):
        self.refused(self.resolver(self.row(self.first[:7], self.head)), self.first[:7],
                     "of the history and matches")

    def test_a_shallow_clone_and_a_copy_without_git_say_so(self):
        clone = self.scratch.shallow_clone(self.root)
        state, commits = commit_ids.history(clone)
        self.assertEqual((state, list(commits)), (commit_ids.SHALLOW, [self.head]))
        copy = self.scratch.root / "copy"
        shutil.copytree(self.root, copy, ignore=shutil.ignore_patterns(".git"))
        self.assertEqual(commit_ids.history(copy), (commit_ids.NO_GIT, {}))


def run_check(root, *options):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check_commit_ids.main(["--root", str(root), *options])
    return code, out.getvalue()


LITERAL = "scripts/test_literal.py"
# A JSON file of LITERALS, as scripts/faults/readme.json is: its literal is found in its text.
JSON_LITERAL = "scripts/faults/literal.json"


class Check(unittest.TestCase):
    """check_commit_ids.py on a scratch tree that holds an id in each kind of position, of the
    history and of the earlier history; its literal is a scratch file of its own, and it has no
    stand-in, so LITERALS and EXCEPTIONS are the scratch tree's, and so are NO_FIELD (its run log)
    and PROSE (none)."""

    def setUp(self):
        self.scratch = Scratch(self)
        self.root = self.scratch.repo()
        self.first = self.scratch.commit(self.root, {"src.txt": "one\n"})
        self.second = self.scratch.commit(self.root, {"src.txt": "two\n"})
        self.old = earlier(self.first)[:12]
        self.old2 = earlier(self.second)[:7]
        for patch in (mock.patch.object(check_commit_ids, "LITERALS", (
                (LITERAL, r'^STEPS = \((.*)\)$', "a scratch literal"),)),
                mock.patch.object(check_commit_ids, "EXCEPTIONS", {}),
                mock.patch.object(check_commit_ids, "NO_FIELD", ("results/run_log.md",)),
                mock.patch.object(check_commit_ids, "PROSE", ())):
            patch.start()
            self.addCleanup(patch.stop)
        self.files = {
            "scripts/final_review.json": json.dumps({
                "checked_at": self.second[:7], "rechecked": [{"what": "x", "at": self.old[:7]}],
                "reviewers": [{"commits": [self.old]}], "findings": [{"commits": [self.second[:7]]}],
                "gates": [{"at": self.old, "findings": [{"commits": [self.old2]}]}]}),
            "results/bench_x.md": f"# A result\n\n- commit: {self.old} (clean)\n",
            "results/run_log.md": ("| Run | Prediction | Commit | OS | Outcome |\n|---|---|---|---|---|\n"
                                   f"| P-1 | P-1 | {self.second[:12]} (clean) | Darwin | published |\n"),
            "RESULTS.md": f"| Check | Commit | File |\n|---|---|---|\n| T-1 | `{self.old2}` | f |\n",
            "tests/fixtures/x/good.md": f"- commit: {self.old} (clean)\n",
            "docs/numbers.json": json.dumps({"mac": {"commit": f"{self.old} (clean)"}}),
            LITERAL: f'STEPS = (("{self.old[:7]}", "{self.second[:7]}"),)\n',
            "docs/NOTES.md": f"Prose names {self.old} and {self.old2}, and a hash, 9e3779b97f4a7c15.\n",
        }
        self.rows = [(self.old, self.first, self.scratch.tree(self.root, self.first)),
                     (self.old2, self.second, self.scratch.tree(self.root, self.second))]

    def write(self, files=None, rows=None, commit=True):
        files = self.files if files is None else files
        for path, text in {**files, commit_ids.MAP.as_posix():
                           map_text(*(self.rows if rows is None else rows))}.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")
        if commit:
            self.scratch.commit(self.root)

    def fails(self, code_word, *, where=""):
        code, output = run_check(self.root)
        self.assertEqual(code, 1, output)
        self.assertRegex(output, rf"check_commit_ids: FAIL {code_word} {where}")
        return output

    def test_a_tree_whose_ids_resolve_passes(self):
        self.write()
        code, output = run_check(self.root)
        self.assertEqual(code, 0, output)
        self.assertIn("check_commit_ids: ok, 2 rows; 13 ids held where an id stands, 4 in the "
                      "history, 9 through the map", output)

    def test_an_id_held_where_an_id_stands_that_resolves_nowhere_fails(self):
        wrong = earlier(self.first)[12:24]
        for path, old, where in (
                ("scripts/final_review.json", self.second[:7], "scripts/final_review.json checked_at"),
                ("scripts/final_review.json", self.old2, r"scripts/final_review.json gates\[\]\.findings"),
                ("results/bench_x.md", self.old, "results/bench_x.md:3"),
                ("results/run_log.md", self.second[:12], "results/run_log.md:3"),
                ("RESULTS.md", self.old2, "RESULTS.md:3"),
                ("tests/fixtures/x/good.md", self.old, "tests/fixtures/x/good.md:1"),
                ("docs/numbers.json", self.old, 'docs/numbers.json "commit"'),
                (LITERAL, self.old[:7], f"{LITERAL}:1")):
            with self.subTest(path=path):
                self.write({**self.files, path: self.files[path].replace(old, wrong[:len(old)], 1)})
                self.fails("unresolved", where=where)
        self.write({**self.files, f"results/{wrong}.md": "a file named by an id\n"})
        self.fails("unresolved", where=f"file name results/{wrong}.md")

    def test_a_word_longer_than_its_rows_form_fails(self):
        longer = earlier(self.first)
        self.assertTrue(longer.startswith(self.old))
        files = {**self.files, "results/bench_x.md": f"# A result\n\n- commit: {longer} (clean)\n",
                 "scripts/final_review.json": self.files["scripts/final_review.json"].replace(
                     f'"at": "{self.old}"', f'"at": "{longer}"', 1)}
        self.write(files)
        output = self.fails("unresolved", where="results/bench_x.md:3")
        self.assertIn(f"FAIL unresolved scripts/final_review.json gates[].at: {longer} is not in the "
                      "history and matches no row", output)

    def test_a_value_that_is_not_an_id_fails_where_an_id_stands(self):
        # In each kind of position the whole value must be an id: a digit too many, a letter or _
        # after the id, or capitals fail there, named, and are never just left unheld.
        longer = self.old + earlier(self.second)[:29]
        cases = (
            ("scripts/final_review.json", f'"commits": ["{self.old}"]',
             '"commits": ["{v}"]', r"scripts/final_review.json reviewers\[\]\.commits"),
            ("scripts/final_review.json", f'"checked_at": "{self.second[:7]}"',
             '"checked_at": "{v}"', "scripts/final_review.json checked_at"),
            ("results/bench_x.md", f"- commit: {self.old} (clean)", "- commit: {v} (clean)",
             "results/bench_x.md:3"),
            ("tests/fixtures/x/good.md", f"- commit: {self.old} (clean)", "- commit: {v} (clean)",
             "tests/fixtures/x/good.md:1"),
            ("docs/numbers.json", f'"commit": "{self.old} (clean)"', '"commit": "{v} (clean)"',
             'docs/numbers.json "commit"'),
            ("RESULTS.md", f"`{self.old2}`", "`{v}`", "RESULTS.md:3"),
            ("results/run_log.md", f"{self.second[:12]} (clean)", "{v} (clean)",
             "results/run_log.md:3"),
            (LITERAL, f'"{self.old[:7]}"', '"{v}"', f"{LITERAL}:1"))
        for value in (longer, self.old + "_wrong", self.old.upper()):
            for path, old, form, where in cases:
                with self.subTest(path=path, value=value):
                    self.assertIn(old, self.files[path])
                    self.write({**self.files,
                                path: self.files[path].replace(old, form.format(v=value), 1)})
                    self.assertIn(value, self.fails("malformed", where=where))

    def test_a_form_wider_than_its_kind_reads_fails(self):
        # Each kind of position takes only the forms the tree uses: a field one id, a member one
        # id, a cell of RESULTS.md ids in backticks, and after an id no parenthesis but those of
        # the tree's closed set. A second id, backticks where none are written, prose or a
        # parenthesis with an id in it, and `- Commits:` outside the summed file fail.
        old, two = self.old, f"{self.old}, {self.old2}"
        field = f"- commit: {old} (clean)"
        cases = (
            ("results/bench_x.md", field, f"- commit: `{old}`", "results/bench_x.md:3"),
            ("results/bench_x.md", field, f"- commit: {two}", "results/bench_x.md:3"),
            ("results/bench_x.md", field, f"- Commits: {old}", "results/bench_x.md:3"),
            ("results/bench_x.md", field, f"- commit: {old}, then {self.old2}",
             "results/bench_x.md:3"),
            ("results/bench_x.md", field, f"- commit: {old} (then {self.old2})",
             "results/bench_x.md:3"),
            ("docs/numbers.json", f'"commit": "{old} (clean)"', f'"commit": "{old} (or {self.old2})"',
             'docs/numbers.json "commit"'),
            ("results/run_log.md", f"{self.second[:12]} (clean)",
             f"{self.second[:12]} (then {self.old2})", "results/run_log.md:3"),
            ("tests/fixtures/x/good.md", field, f"- commit: `{old}`",
             "tests/fixtures/x/good.md:1"),
            ("docs/numbers.json", f'"commit": "{old} (clean)"', f'"commit": "{two}"',
             'docs/numbers.json "commit"'),
            ("docs/numbers.json", f'"commit": "{old} (clean)"', f'"commit": "`{old}`"',
             'docs/numbers.json "commit"'),
            ("RESULTS.md", f"`{self.old2}`", self.old2, "RESULTS.md:3"),
            ("RESULTS.md", f"`{self.old2}`", f"`{self.old2}` (clean)", "RESULTS.md:3"),
            ("results/run_log.md", f"{self.second[:12]} (clean)",
             f"{self.second[:12]}, where it ran", "results/run_log.md:3"))
        for path, before, after, where in cases:
            with self.subTest(path=path, after=after):
                self.assertIn(before, self.files[path])
                self.write({**self.files, path: self.files[path].replace(before, after, 1)})
                self.fails("malformed", where=where)
        self.write({**self.files, "results/oracle_sessions.md": f"- Commits: {two}\n"})
        code, output = run_check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_file_of_the_field_holds_exactly_one_field_line(self):
        # Every results file and Markdown fixture holds one field line, or NO_FIELD lists it:
        # none (the field lost, or renamed into prose), or two, fail, named, so the count of ids
        # held cannot fall in silence; a NO_FIELD entry that gains a field or is no file fails.
        field = f"- commit: {self.old} (clean)"
        cases = (
            ("results/bench_x.md", f"- commit_id: {self.old}"),
            ("results/bench_x.md", f"- commitid: {self.old}"),
            ("results/bench_x.md", f"1. commit: {self.old}"),
            ("results/bench_x.md", f"\u2013 commit: {self.old}"),
            ("results/bench_x.md", f"- measured commit: {self.old}"),
            ("results/bench_x.md", f"- COMMIT: {self.old}"),
            ("results/bench_x.md", "# no field"),
            ("results/bench_x.md", f"{field}\n- commit: {self.old2}"),
            ("results/bench_x.md", f"{field}\n- Commit: {self.old}"),
            ("tests/fixtures/x/good.md", f"- commit_id: {self.old}"),
            ("tests/fixtures/x/good.md", f"{field}\n{field}"))
        for path, after in cases:
            with self.subTest(path=path, after=after):
                self.write({**self.files, path: self.files[path].replace(field, after, 1)})
                self.fails("field", where=path)
        log = self.files["results/run_log.md"]
        self.write({**self.files, "results/run_log.md": log + f"\n- commit: {self.old}\n"})
        self.fails("field", where="results/run_log.md: NO_FIELD lists it, and line")
        self.write({path: text for path, text in self.files.items()
                    if path != "results/run_log.md"})
        (self.root / "results/run_log.md").unlink()
        self.fails("field", where="results/run_log.md: NO_FIELD lists it, and it is no file")

    def test_the_summed_file_holds_one_commits_line(self):
        # results/oracle_sessions.md holds exactly one `- Commits:` and no singular line.
        summed = "results/oracle_sessions.md"
        for text, code_word in ((f"- Commits: {self.old}, {self.old2}\n", None),
                                ("- Commits: none\n", None),
                                ("# no field\n", "field"),
                                (f"- Commits: {self.old}\n- Commits: {self.old2}\n", "field"),
                                (f"- commit: {self.old}\n", "malformed")):
            with self.subTest(text=text):
                self.write({**self.files, summed: text})
                if code_word is None:
                    code, output = run_check(self.root)
                    self.assertEqual(code, 0, output)
                else:
                    self.fails(code_word, where=summed)

    def test_prose_after_the_id_stands_only_in_a_file_prose_lists(self):
        # ", " and prose after the id: only in a file PROSE names, which check_predictions.py
        # does not read; its further ids must resolve. A PROSE entry whose field has no prose,
        # or that check_predictions.py reads, fails.
        prose = f"- Commit: {self.old}, where it was checked again at {self.old2}\n"
        files = {**self.files, "results/review_x.md": prose}
        with mock.patch.object(check_commit_ids, "PROSE", ("results/review_x.md",)):
            self.write(files)
            code, output = run_check(self.root)
            self.assertEqual(code, 0, output)
            wrong = earlier(self.second)[12:24]
            self.write({**files, "results/review_x.md": prose.replace(self.old2, wrong)})
            self.fails("unresolved", where="results/review_x.md:1")
            self.write({**files, "results/review_x.md": f"- Commit: {self.old}\n"})
            self.fails("malformed", where="results/review_x.md:1")
        self.write(files)
        self.fails("malformed", where="results/review_x.md:1")
        (self.root / "results/review_x.md").unlink()
        with mock.patch.object(check_commit_ids, "PROSE", ("results/bench_x.md",)):
            self.write({**self.files, "results/bench_x.md": prose})
            self.fails("field", where="results/bench_x.md: PROSE lists it, and check_predictions")
        with mock.patch.object(check_commit_ids, "PROSE", ("results/gone_x.md",)):
            self.write()
            self.fails("field", where="results/gone_x.md: PROSE lists it, and it is no file")

    def test_a_listed_file_that_cannot_be_read_is_unreadable_and_never_no_file(self):
        # A file PROSE or NO_FIELD lists that holds a NUL byte is named unreadable, and the list's
        # entry is not called no file of the tree.
        prose = f"- Commit: {self.old}, where it was checked again at {self.old2}\n"
        self.write({**self.files, "results/review_x.md": prose})
        (self.root / "results/review_x.md").write_bytes(prose.encode() + b"\0")
        (self.root / "results/run_log.md").write_bytes(b"\0")
        with mock.patch.object(check_commit_ids, "PROSE", ("results/review_x.md",)):
            code, output = run_check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn("FAIL unreadable results/review_x.md", output)
        self.assertIn("FAIL unreadable results/run_log.md", output)
        self.assertNotIn("it is no file", output)

    def test_a_malformed_field_value_is_shown_as_it_stands(self):
        # The value is shown as written after the colon's space: a CRLF line's carriage return
        # visible; and a value with no space after the colon is named so, not shown as if well
        # formed.
        old = self.old
        self.write({**self.files, "results/bench_x.md": self.files["results/bench_x.md"]
                    .replace("\n", "\r\n")})
        self.assertIn(f"'{old} (clean)\\r'", self.fails("malformed", where="results/bench_x.md:3"))
        self.write({**self.files, "results/bench_x.md": self.files["results/bench_x.md"]
                    .replace(f"- commit: {old}", f"- commit:{old}")})
        self.assertIn(f"`- commit:` has no space after its colon: '{old} (clean)'",
                      self.fails("malformed", where="results/bench_x.md:3"))

    def test_a_file_of_positions_that_cannot_be_read_fails(self):
        # A NUL byte or bytes that are not UTF-8 in any file of positions: it fails, named, and
        # is never dropped unseen with its ids.
        paths = ("results/bench_x.md", "results/run_log.md", "tests/fixtures/x/good.md",
                 "tests/fixtures/x/numbers.json", "docs/numbers.json", "RESULTS.md",
                 "scripts/final_review.json", LITERAL)
        for path in paths:
            for bad in (b"\0", b"\xff"):
                with self.subTest(path=path, bad=bad):
                    # Each case starts from the scratch tree as setUp gives it.
                    (self.root / "tests/fixtures/x/numbers.json").unlink(missing_ok=True)
                    self.write()
                    text = self.files.get(path, json.dumps({"commit": self.old}))
                    (self.root / path).write_bytes(text.encode("utf-8") + bad)
                    self.fails("unreadable", where=path)
        (self.root / "tests/fixtures/x/numbers.json").unlink(missing_ok=True)

    def test_a_commit_member_that_is_not_a_string_fails(self):
        self.write({**self.files, "docs/numbers.json": json.dumps({"mac": {"commit": 7}})})
        self.fails("malformed", where='docs/numbers.json "commit"')

    def test_a_json_file_that_does_not_parse_fails(self):
        for path in ("docs/numbers.json", "tests/fixtures/x/numbers.json",
                     "scripts/final_review.json"):
            with self.subTest(path=path):
                text = self.files.get(path, json.dumps({"commit": self.old}))
                self.write({**self.files, path: text[:-1] + ",}"})
                self.fails("json", where=path)
                if path != "docs/numbers.json":
                    (self.root / path).unlink(missing_ok=path.startswith("tests"))
                    self.write()

    def test_a_key_twice_in_one_object_of_a_json_file_fails(self):
        # A JSON reader keeps the last of two keys, so a malformed first value would pass unseen:
        # the file fails, named, whatever the depth of the object and whatever the key.
        record = self.files["scripts/final_review.json"]
        member = json.dumps(f"{self.old} (clean)")
        for path, text, key in (
                ("scripts/final_review.json",
                 record.replace('{"checked_at": ', '{"checked_at": "not an id", "checked_at": ', 1),
                 "checked_at"),
                ("docs/numbers.json",
                 '{"mac": {"commit": "not an id", "commit": %s}}' % member, "commit"),
                ("tests/fixtures/x/numbers.json",
                 '{"runs": [{"commit": %s, "seconds": 1, "seconds": 2}]}' % member, "seconds")):
            with self.subTest(path=path):
                self.write({**self.files, path: text})
                output = self.fails("json", where=path)
                # Named as a key twice, not as a text that does not parse: the whole line.
                self.assertIn(f"check_commit_ids: FAIL json {path}: holds the key {key!r} twice in "
                              "one object, and a JSON reader keeps the last value alone",
                              output.splitlines())
                (self.root / "tests/fixtures/x/numbers.json").unlink(missing_ok=True)
                self.write()

    def literals(self):
        """LITERALS with a JSON file of its own beside the scratch literal."""
        return mock.patch.object(check_commit_ids, "LITERALS", (
            (LITERAL, r'^STEPS = \((.*)\)$', "a scratch literal"),
            (JSON_LITERAL, r'"old": "\| `([0-9a-f]{7,40})` \|', "a scratch literal in JSON")))

    def literal_json(self, extra=""):
        """That JSON file's text, whose literal is self.old; extra goes into the object that holds
        it."""
        return '{"faults": [{"id": "x", %s"old": "| `%s` | a row"}]}' % (extra, self.old)

    def refusal(self):
        """The check's output, which must be a failure: a traceback fails the test, as a check
        that ends in one has refused nothing by name."""
        try:
            code, output = run_check(self.root)
        except RecursionError as error:
            self.fail(f"the check ended in a traceback: RecursionError: {error}")
        self.assertEqual(code, 1, output)
        return output

    def test_a_key_twice_in_a_json_file_of_literals_fails(self):
        # A JSON file of LITERALS is parsed through the same function as the other JSON files of
        # positions, and its literal is still found in its text: a key written twice there, at any
        # depth, fails, named, as it does in the others.
        with self.literals():
            self.write({**self.files, JSON_LITERAL: self.literal_json()})
            code, output = run_check(self.root)
            self.assertEqual(code, 0, output)
            self.assertIn("ok, 2 rows; 14 ids held where an id stands", output)
            self.write({**self.files, JSON_LITERAL: self.literal_json(
                '"old": "| `%s` | the first row", ' % self.old2)})
            self.assertIn(f"check_commit_ids: FAIL json {JSON_LITERAL}: holds the key 'old' twice "
                          "in one object", self.refusal())

    def test_a_json_file_of_literals_that_does_not_parse_fails(self):
        with self.literals():
            self.write({**self.files, JSON_LITERAL: self.literal_json()[:-1]})
            self.assertIn(f"check_commit_ids: FAIL json {JSON_LITERAL}: does not parse: ",
                          self.refusal())

    def deep(self, path, depth):
        """The scratch file at path, or a JSON fixture of one member, with a first member that
        holds depth nested arrays."""
        text = self.files.get(path) or (self.literal_json() if path == JSON_LITERAL
                                        else json.dumps({"commit": self.old}))
        assert text.startswith("{")
        return '{"deep": ' + "[" * depth + "]" * depth + ", " + text[1:]

    def test_a_json_file_nested_too_deep_fails_by_name(self):
        # Every JSON file of positions nesting arrays and objects more than commit_ids.JSON_DEPTH
        # deep fails, named, before the check's own walk of its values, which recurses, and at
        # 1,000 would recurse past Python's limit. At JSON_DEPTH + 1 the bound's own message is
        # asserted. At 1,000 either refusal by name is taken, the bound's or the JSON reader's
        # own (deeper than it can read): on a Python whose reader stops near 1,000 frames, as the
        # Mac's system Python 3.9 does, the reader gives up first, and the check still refuses
        # the file by name, with no traceback. One that nests JSON_DEPTH deep passes, and a "commit"
        # member at its deepest object is held: it counts, and an id there that resolves nowhere
        # fails.
        paths = ("docs/numbers.json", "tests/fixtures/x/numbers.json", "scripts/final_review.json",
                 JSON_LITERAL)
        with self.literals():
            for bound in (False, True):
                for path in paths:
                    with self.subTest(path=path, bound=bound):
                        # Each case starts from the scratch tree as setUp gives it.
                        (self.root / "tests/fixtures/x/numbers.json").unlink(missing_ok=True)
                        depth = commit_ids.JSON_DEPTH + 1 if bound else 1000
                        self.write({**self.files, JSON_LITERAL: self.literal_json(),
                                    path: self.deep(path, depth - 1)})
                        output = self.refusal()
                        hows = [f"more than {commit_ids.JSON_DEPTH} deep"]
                        if not bound:
                            hows.append("deeper than the JSON reader can read")
                        self.assertTrue(any(f"check_commit_ids: FAIL json {path}: nests arrays and "
                                            f"objects {how}" in output for how in hows), output)
            (self.root / "tests/fixtures/x/numbers.json").unlink(missing_ok=True)
            arrays = commit_ids.JSON_DEPTH - 2
            for word, held in ((self.old2, True), (earlier(self.second)[12:24], False)):
                with self.subTest(word=word):
                    numbers = ('{"deepest": ' + "[" * arrays + '{"commit": "%s (clean)"}' % word
                               + "]" * arrays + ", " + self.files["docs/numbers.json"][1:])
                    self.write({**self.files, JSON_LITERAL: self.literal_json(),
                                "docs/numbers.json": numbers})
                    if held:
                        code, output = run_check(self.root)
                        self.assertEqual(code, 0, output)
                        self.assertIn("ok, 2 rows; 15 ids held where an id stands", output)
                    else:
                        self.assertIn(f"check_commit_ids: FAIL unresolved docs/numbers.json "
                                      f"\"commit\": {word}", self.refusal())

    def test_a_json_file_nested_past_what_the_reader_reads_fails_by_name(self):
        # At 1,000,000 nested arrays the JSON reader itself gives up (RecursionError, on the
        # Python this was written on); every JSON file of positions then fails, named. Where a
        # reader reads that deep, the depth bound refuses it, named too.
        with self.literals():
            for path in ("docs/numbers.json", "tests/fixtures/x/numbers.json",
                         "scripts/final_review.json", JSON_LITERAL):
                with self.subTest(path=path):
                    (self.root / "tests/fixtures/x/numbers.json").unlink(missing_ok=True)
                    self.write({**self.files, JSON_LITERAL: self.literal_json(),
                                path: self.deep(path, 1000000)})
                    output = self.refusal()
                    self.assertTrue(any(f"check_commit_ids: FAIL json {path}: nests arrays and "
                                        f"objects {how}" in output for how in (
                                            "deeper than the JSON reader can read",
                                            f"more than {commit_ids.JSON_DEPTH} deep")), output)

    def test_a_record_without_a_field_holds_nothing_there_and_the_non_ids_pass(self):
        # A record without gates, a Commit cell that is empty (a totals row) or unknown (a run
        # that never recorded its commit), and `unknown` or `none` in RESULTS.md: no failure.
        record = json.loads(self.files["scripts/final_review.json"])
        del record["gates"]
        files = {**self.files, "scripts/final_review.json": json.dumps(record),
                 "results/run_log.md": self.files["results/run_log.md"]
                 + "| P-2 | P-2 | unknown | Linux | refused |\n| All | | | | |\n",
                 "RESULTS.md": self.files["RESULTS.md"] + "| T-2 | `unknown` | f |\n"
                 + "| T-3 | `none` | f |\n"}
        self.write(files)
        code, output = run_check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_row_cited_only_by_an_untracked_file_fails(self):
        third = earlier(self.second)[20:32]
        self.write(rows=self.rows + [(third, self.second, self.rows[1][2])])
        (self.root / "notes.txt").write_text(f"An untracked note names {third}.\n",
                                             encoding="utf-8")
        output = self.fails("row-uncited", where=f"{commit_ids.MAP}:")
        self.assertIn(f"{third} stands in no tracked file of the tree", output)
        copied = self.scratch.root / "copy"
        shutil.copytree(self.root, copied, ignore=shutil.ignore_patterns(".git"))
        code, output = run_check(copied)
        self.assertEqual(code, 0, output)

    def test_an_id_in_the_store_but_not_the_history_fails(self):
        stray = self.scratch.stray(self.root)
        self.write({**self.files, "results/bench_x.md": f"- commit: {stray[:12]} (clean)\n"})
        self.fails("unresolved", where="results/bench_x.md:1")

    def test_a_row_whose_commit_is_not_in_the_history_fails(self):
        stray = self.scratch.stray(self.root)
        self.write(rows=[self.rows[0], (self.old2, stray, self.scratch.tree(self.root, stray))])
        self.fails("row-commit", where=f"{commit_ids.MAP}:3")

    def test_a_row_whose_commit_has_another_tree_fails(self):
        self.write(rows=[self.rows[0], (self.old2, self.second, self.rows[0][2])])
        self.fails("row-tree", where=f"{commit_ids.MAP}:3")

    def test_a_row_no_file_cites_fails(self):
        third = earlier(self.second)[:12]
        self.write(rows=self.rows + [(third, self.second, self.rows[1][2])])
        self.fails("row-uncited", where=f"{commit_ids.MAP}:4")

    def test_a_cited_form_that_matches_two_rows_fails(self):
        # The shorter row's form stands only in prose, so the map alone shows it.
        longer = earlier(self.second)[:12]
        self.files["docs/NOTES.md"] += f"And {longer}.\n"
        self.write(rows=self.rows + [(longer, self.second, self.rows[1][2])])
        self.fails("two-rows", where=f"{commit_ids.MAP}:")

    def test_a_row_that_is_the_start_of_a_commit_of_the_history_fails(self):
        self.files["docs/NOTES.md"] += f"And {self.first[:9]}.\n"
        self.write(rows=self.rows + [(self.first[:9], self.second, self.rows[1][2])])
        self.fails("row-in-history")

    def test_the_map_out_of_its_form_fails(self):
        self.write()
        path = self.root / commit_ids.MAP
        good = path.read_text(encoding="utf-8")
        lines = good.split("\n")
        for name, text in (("header", good.replace("cited_id", "old_id", 1)),
                           ("unsorted", "\n".join([lines[0], lines[2], lines[1], ""])),
                           ("malformed", good + "not,a,row\n"), ("crlf", good.replace("\n", "\r\n"))):
            with self.subTest(name=name):
                path.write_text(text, encoding="utf-8")
                self.fails("map")
        path.unlink()
        self.fails("map", where=f"{commit_ids.MAP}: {commit_ids.MAP}: there is no map")

    def test_a_literal_no_longer_found_fails(self):
        self.write({**self.files, LITERAL: "STEPS = ()\nSTEPS_GONE = 1\n"})
        self.fails("literal", where=LITERAL)

    def test_a_stand_in_holds_only_in_its_folder_and_only_while_used(self):
        stand_in = earlier(self.first)[20:32]
        with mock.patch.object(check_commit_ids, "EXCEPTIONS",
                               {stand_in: ("tests/fixtures/", "a stand-in")}):
            self.write({**self.files, "tests/fixtures/x/stand_in.md": f"- commit: {stand_in}\n"})
            self.assertEqual(run_check(self.root)[0], 0)
            (self.root / "tests/fixtures/x/stand_in.md").unlink()
            self.write({**self.files, "results/bench_y.md": f"- commit: {stand_in}\n"})
            self.fails("unresolved", where="results/bench_y.md:1")
            self.fails("exception", where=stand_in)

    def test_without_the_whole_history_it_holds_what_needs_none(self):
        self.write()
        for name, root in (("shallow", self.scratch.shallow_clone(self.root)), ("copy", None)):
            with self.subTest(name=name):
                if root is None:
                    root = self.scratch.root / "copy"
                    shutil.copytree(self.root, root, ignore=shutil.ignore_patterns(".git"))
                code, output = run_check(root)
                self.assertEqual(code, 0, output)
                self.assertIn("each matched against the rows only; history not checked", output)
                (root / "docs" / "NOTES.md").write_text("", encoding="utf-8")
                (root / "results" / "bench_x.md").write_text("", encoding="utf-8")
                (root / "tests" / "fixtures" / "x" / "good.md").write_text("", encoding="utf-8")
                (root / "docs" / "numbers.json").write_text("{}", encoding="utf-8")
                (root / "scripts" / "final_review.json").write_text("{}", encoding="utf-8")
                code, output = run_check(root)
                self.assertEqual(code, 1, output)
                self.assertIn(f"FAIL row-uncited {commit_ids.MAP}:2", output)


    def test_without_the_whole_history_a_word_matching_two_rows_fails(self):
        # Two rows that part only at their last digit, both cited in prose, and a results field
        # that cites the start they share: it matches both rows, with or without the history.
        longer = earlier(self.second)[:12]
        sibling = longer[:11] + ("0" if longer[11] != "0" else "1")
        tree = self.rows[1][2]
        self.files["docs/NOTES.md"] += f"And {longer} and {sibling}.\n"
        self.files["results/bench_x.md"] += f"- commit: {longer[:11]} (clean)\n"
        self.write(rows=self.rows + [(longer, self.second, tree), (sibling, self.second, tree)])
        expected = f"FAIL unresolved results/bench_x.md:4: {longer[:11]} matches 2 rows"
        self.assertIn(expected, self.fails("unresolved"))
        copied = self.scratch.root / "copy"
        shutil.copytree(self.root, copied, ignore=shutil.ignore_patterns(".git"))
        for name, root in (("shallow", self.scratch.shallow_clone(self.root)), ("copy", copied)):
            with self.subTest(name=name):
                code, output = run_check(root)
                self.assertEqual(code, 1, output)
                self.assertIn(expected, output)

    def test_with_whole_history_asked_a_shallow_clone_or_a_copy_fails(self):
        """--whole-history, as CI's step passes it: a clone with the whole history passes and
        checks it; a shallow clone and a copy without .git fail, though they would pass
        without the option."""
        self.write()
        full = self.scratch.root / "full"
        self.scratch.git("clone", "-q", f"file://{self.root}", full)
        code, output = run_check(full, "--whole-history")
        self.assertEqual(code, 0, output)
        self.assertIn("check_commit_ids: ok, 2 rows; 13 ids held where an id stands, 4 in the "
                      "history, 9 through the map", output)
        copied = self.scratch.root / "copy"
        shutil.copytree(self.root, copied, ignore=shutil.ignore_patterns(".git"))
        for name, root, why in (("shallow", self.scratch.shallow_clone(self.root), "is a shallow clone"),
                                ("copy", copied, "has no .git")):
            with self.subTest(name=name):
                self.assertEqual(run_check(root)[0], 0)
                code, output = run_check(root, "--whole-history")
                self.assertEqual(code, 1, output)
                self.assertIn(f"check_commit_ids: FAIL history-not-whole {root.resolve()}: "
                              f"{root.resolve()} {why}, and --whole-history asks for the whole "
                              "history of HEAD", output)
                self.assertNotIn("check_commit_ids: ok", output)


class Committed(unittest.TestCase):
    def test_the_tree_passes(self):
        code, output = run_check(REPO_ROOT)
        self.assertEqual(code, 0, output)


if __name__ == "__main__":
    unittest.main()
