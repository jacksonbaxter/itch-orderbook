#!/usr/bin/env python3
"""check_predictions.py on a real, throwaway git history (criterion 31)."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_predictions  # noqa: E402
import commit_ids  # noqa: E402
import git_env  # noqa: E402
import test_commit_ids  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "predictions" / "results"
SCRATCH = REPO_ROOT / "build"
SCRATCH.mkdir(exist_ok=True)


def check(root, *extra):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = check_predictions.main(["--root", str(root), *extra])
    return code, output.getvalue()


class History(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.results = self.root / "results"
        self.results.mkdir()
        # Every commit is a minute after the last, from 08:00 on the fixture run's day, so
        # each comes before the fixture run, which began at 10:00:05.
        self.clock = 1793433600
        self.git("init", "-q")

    def git(self, *args, at=None):
        when = {} if at is None else {"GIT_AUTHOR_DATE": f"@{at} +0000",
                                       "GIT_COMMITTER_DATE": f"@{at} +0000"}
        return git_env.run(["git", "-C", str(self.root), "-c", "user.name=fixture",
                            "-c", "user.email=fixture@example.org", "-c",
                            "commit.gpgsign=false", *args], check=True, capture_output=True,
                           text=True, env={**os.environ, **when}).stdout

    def copy(self, *names):
        for name in names:
            shutil.copy(FIXTURE / name, self.results / name)

    def commit(self, *names, at=None):
        """Commits the files, at the next minute of the clock or at the time given, and
        returns the commit."""
        self.clock += 60
        self.git("add", *[f"results/{name}" for name in names])
        self.git("commit", "-q", "--allow-empty", "-m", "fixture",
                 at=self.clock if at is None else at)
        return self.git("rev-parse", "HEAD").strip()

    def result(self, *lines):
        (self.results / "bench_fixture.md").write_text(
            "# A fixture result\n\n" + "".join(f"{line}\n" for line in lines), encoding="utf-8")

    def in_order(self):
        self.copy("predictions.md")
        self.commit("predictions.md")
        self.copy("run_log.md", "bench_fixture.md")
        self.commit("run_log.md", "bench_fixture.md")

    def assert_fails(self, code_word):
        code, output = check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(f"FAIL {code_word}", output)

    def test_prediction_before_result_passes(self):
        self.in_order()
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_result_naming_no_prediction(self):
        self.in_order()
        (self.results / "bench_fixture.md").write_text("# nothing\n", encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_a_market_maker_result_naming_no_prediction(self):
        self.in_order()
        (self.results / "mm_fixture.md").write_text("# nothing\n", encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_a_book_variants_result_naming_no_prediction(self):
        self.in_order()
        for name in ("lookup_fixture.md", "prefetch_fixture.md", "dispatch_fixture.md"):
            with self.subTest(name=name):
                path = self.results / name
                path.write_text("# nothing\n", encoding="utf-8")
                self.assert_fails("prediction-missing")
                path.unlink()

    def test_an_spsc_result_naming_no_prediction(self):
        self.in_order()
        (self.results / "spsc_fixture.md").write_text("# nothing\n", encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_an_alloc_result_naming_no_prediction(self):
        self.in_order()
        (self.results / "alloc_fixture.md").write_text("# nothing\n", encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_a_wasm_result_naming_no_prediction(self):
        self.in_order()
        (self.results / "wasm_fixture.md").write_text("# nothing\n", encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_a_simd_result_naming_no_prediction(self):
        self.in_order()
        (self.results / "simd_fixture.md").write_text("# nothing\n", encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_a_layout_result_naming_no_prediction(self):
        self.in_order()
        for name in ("layout_fixture.md", "structure_fixture.md", "window_fixture.md",
                     "types_fixture.md"):
            with self.subTest(name=name):
                (self.results / name).write_text("# nothing\n", encoding="utf-8")
                self.assert_fails("prediction-missing")
                (self.results / name).unlink()

    def test_a_udp_result_naming_no_prediction(self):
        self.in_order()
        (self.results / "udp_bisect_debian_12302019.md").write_text("# nothing\n",
                                                                    encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_a_walks_ladder_naming_no_prediction(self):
        self.in_order()
        (self.results / "walks_ladder_debian_12302019.md").write_text("# nothing\n",
                                                                      encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_a_parse_rate_file_naming_no_prediction(self):
        self.in_order()
        (self.results / "parse_rate_debian_12302019.md").write_text("# nothing\n",
                                                                    encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_a_walks_counts_file_needs_no_prediction(self):
        # walk_report.py's counts are untimed, so they are no experiment.
        self.in_order()
        (self.results / "walks_counts_12302019.md").write_text("# nothing\n", encoding="utf-8")
        self.commit("walks_counts_12302019.md")
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_the_oracle_sessions_naming_no_prediction(self):
        self.in_order()
        (self.results / "oracle_sessions.md").write_text("- Commits: none\n",
                                                         encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_the_oracle_sessions_need_no_run_row(self):
        self.in_order()
        (self.results / "oracle_sessions.md").write_text("- Commits: none\n- prediction: P-0001\n",
                                                         encoding="utf-8")
        self.commit("oracle_sessions.md")
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_the_oracle_sessions_before_their_prediction(self):
        (self.results / "oracle_sessions.md").write_text("- Commits: none\n- prediction: P-0001\n",
                                                         encoding="utf-8")
        self.commit("oracle_sessions.md")
        self.in_order()
        self.assert_fails("prediction-after-result")

    def test_each_commit_the_oracle_sessions_list_must_hold_the_prediction(self):
        # The summed file's `- Commits:` is read and ordered: each id it lists must hold the
        # prediction, as a run's measured commit must.
        before = self.commit()
        self.in_order()
        after = self.git("rev-parse", "HEAD").strip()
        prediction = self.git("rev-parse", "HEAD~1").strip()
        for listed, code_word in ((after[:12], None), (f"{after[:12]}, {before[:12]}",
                                                       "prediction-after-run")):
            with self.subTest(listed=listed):
                (self.results / "oracle_sessions.md").write_text(
                    f"- Commits: {listed}\n- prediction: P-0001\n", encoding="utf-8")
                self.commit("oracle_sessions.md")
                if code_word is None:
                    code, output = check(self.root)
                    self.assertEqual(code, 0, output)
                else:
                    self.assert_fails(f"{code_word} results/oracle_sessions.md: "
                                      f"{prediction[:10]} is not in "
                                      f"the tree the run measured, {before[:12]}")

    def test_the_oracle_sessions_hold_one_commits_line(self):
        # The summed file's one field is `- Commits:`: none, a second, or a singular line in its
        # place is refused, so that no id stands there unread or unordered.
        self.in_order()
        after = self.git("rev-parse", "HEAD").strip()[:12]
        for text in ("- prediction: P-0001\n",
                     f"- Commits: {after}\n- Commits: {after}\n- prediction: P-0001\n",
                     f"- commit: {after}\n- prediction: P-0001\n"):
            with self.subTest(text=text):
                (self.results / "oracle_sessions.md").write_text(text, encoding="utf-8")
                self.commit("oracle_sessions.md")
                code, output = check(self.root)
                self.assertEqual(code, 1, output)
                self.assertRegex(output, r"FAIL measured-commit-(malformed|twice) "
                                 r"results/oracle_sessions\.md: ")

    def test_a_result_naming_an_unknown_prediction(self):
        self.in_order()
        (self.results / "predictions.md").write_text("## P-0002: other\n", encoding="utf-8")
        self.assert_fails("prediction-missing")

    def test_prediction_committed_with_the_result(self):
        self.copy("predictions.md", "run_log.md", "bench_fixture.md")
        self.commit("predictions.md", "run_log.md", "bench_fixture.md")
        self.assert_fails("prediction-after-result")

    def test_prediction_after_result(self):
        self.copy("run_log.md", "bench_fixture.md")
        self.commit("run_log.md", "bench_fixture.md")
        self.copy("predictions.md")
        self.commit("predictions.md")
        self.assert_fails("prediction-after-result")

    def run_again(self, prediction_first):
        """bench_fixture.md run again under P-0002, its prediction committed first or after."""
        self.in_order()
        predictions = self.results / "predictions.md"
        fixture = self.results / "bench_fixture.md"
        log = self.results / "run_log.md"

        def predict():
            predictions.write_text(predictions.read_text(encoding="utf-8") +
                                   "\n## P-0002: again\n\n- Prediction: it runs again.\n",
                                   encoding="utf-8")
            self.commit("predictions.md")
        if prediction_first:
            predict()
        fixture.write_text("# A fixture result\n\n- prediction: P-0002\n"
                           "- run_id: P-0002-20261101T100005Z\n", encoding="utf-8")
        log.write_text(log.read_text(encoding="utf-8") +
                       "| P-0002-20261101T100005Z | P-0002 | abc (clean) | Darwin | published |\n",
                       encoding="utf-8")
        self.commit("bench_fixture.md", "run_log.md")
        if not prediction_first:
            predict()

    def test_a_file_run_again_under_a_later_prediction(self):
        self.run_again(prediction_first=True)
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_file_run_again_before_its_prediction(self):
        self.run_again(prediction_first=False)
        self.assert_fails("prediction-after-result")

    def test_prediction_never_committed(self):
        self.copy("run_log.md", "bench_fixture.md")
        self.commit("run_log.md", "bench_fixture.md")
        self.copy("predictions.md")
        self.assert_fails("prediction-uncommitted")

    def test_prediction_edited_after_the_fact(self):
        self.in_order()
        path = self.results / "predictions.md"
        path.write_text(path.read_text(encoding="utf-8").replace("it runs", "it flew"),
                        encoding="utf-8")
        self.commit("predictions.md")
        self.assert_fails("prediction-edited")

    def test_a_new_prediction_edits_nothing(self):
        self.in_order()
        path = self.results / "predictions.md"
        path.write_text(path.read_text(encoding="utf-8") + "\n## P-0002: next\n\nLater.\n",
                        encoding="utf-8")
        self.commit("predictions.md")
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_run_missing_from_the_log(self):
        self.in_order()
        path = self.results / "run_log.md"
        path.write_text("# Run log\n", encoding="utf-8")
        self.assert_fails("run-missing-from-log")

    def test_a_failed_run_removed_from_the_log(self):
        self.in_order()
        path = self.results / "run_log.md"
        kept = [line for line in path.read_text(encoding="utf-8").splitlines(keepends=True)
                if "refused" not in line]
        path.write_text("".join(kept), encoding="utf-8")
        self.assert_fails("run-log-rewritten")
        self.commit("run_log.md")
        self.assert_fails("run-log-rewritten")

    def test_the_log_may_grow(self):
        self.in_order()
        with open(self.results / "run_log.md", "a", encoding="utf-8") as log:
            log.write("| P-0001-later | P-0001 | abc | Darwin | refused |\n")
        self.commit("run_log.md")
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def merge_two_branches(self, keep_side):
        """A row appended on a branch and another on the trunk, then the branch merged."""
        self.in_order()
        log = self.results / "run_log.md"
        base = log.read_text(encoding="utf-8")
        side = "| P-0001-side | P-0001 | abc | Darwin | published |\n"
        trunk = "| P-0001-trunk | P-0001 | abc | Linux | published |\n"
        self.git("checkout", "-q", "-b", "side")
        log.write_text(base + side, encoding="utf-8")
        self.commit("run_log.md")
        self.git("checkout", "-q", "-")
        log.write_text(base + trunk, encoding="utf-8")
        self.commit("run_log.md")
        self.git("merge", "-q", "--no-ff", "--no-commit", "-s", "ours", "side")
        log.write_text(base + trunk + (side if keep_side else ""), encoding="utf-8")
        self.commit("run_log.md")

    def test_a_merge_keeps_both_branches_rows(self):
        self.merge_two_branches(keep_side=True)
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_merge_that_drops_a_branch_row(self):
        self.merge_two_branches(keep_side=False)
        self.assert_fails("run-log-rewritten")

    # On 2026-11-13 each program a row named that is not this project's was given by its kind;
    # scripts/run_log_rewordings.json lists each line that changed, by digest, as it was and
    # as it became, and no other change to an earlier line is allowed.
    REFUSED = "| P-0001-20261031T090000Z | P-0001 | abc (clean) | Darwin | refused at machine_check |"
    NAMED = ("| P-0001-20261031T090000Z | P-0001 | abc (clean) | Darwin | withdrawn: the sampler "
             "saw frobd at 41.2% CPU |")
    KIND = ("| P-0001-20261031T090000Z | P-0001 | abc (clean) | Darwin | withdrawn: the sampler "
            "saw a macOS system daemon at 41.2% CPU |")

    def reword(self, old, new, listed):
        """The log committed with old, then with old become new, the change listed or not."""
        self.copy("predictions.md")
        self.commit("predictions.md")
        log = self.results / "run_log.md"
        self.copy("run_log.md", "bench_fixture.md")
        log.write_text(log.read_text(encoding="utf-8").replace(self.REFUSED, old),
                       encoding="utf-8")
        self.commit("run_log.md", "bench_fixture.md")
        (self.root / "scripts").mkdir(exist_ok=True)
        lines = {check_predictions.digest(old): check_predictions.digest(new)} if listed else {}
        (self.root / check_predictions.REWORDINGS).write_text(
            json.dumps({"lines": lines}), encoding="utf-8")
        log.write_text(log.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        self.commit("run_log.md")

    def test_a_listed_rewording_of_a_row(self):
        self.reword(self.NAMED, self.KIND, listed=True)
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_an_unlisted_rewording_of_a_row(self):
        self.reword(self.NAMED, self.KIND, listed=False)
        self.assert_fails("run-log-rewritten")

    def test_a_listed_rewording_changed_back(self):
        self.reword(self.NAMED, self.KIND, listed=True)
        log = self.results / "run_log.md"
        log.write_text(log.read_text(encoding="utf-8").replace(self.KIND, self.NAMED),
                       encoding="utf-8")
        self.assert_fails("run-log-rewritten")
        self.commit("run_log.md")
        self.assert_fails("run-log-rewritten")

    def test_a_listed_rewording_changes_only_its_own_line(self):
        self.reword(self.NAMED, self.KIND, listed=True)
        log = self.results / "run_log.md"
        log.write_text(log.read_text(encoding="utf-8").replace("| published |", "| refused |"),
                       encoding="utf-8")
        self.commit("run_log.md")
        self.assert_fails("run-log-rewritten")

    def test_a_merge_of_a_branch_from_before_a_rewording(self):
        """A branch made before the rewording appends a row; the trunk rewords; the merge
        keeps the reworded line and the branch's row."""
        self.copy("predictions.md")
        self.commit("predictions.md")
        log = self.results / "run_log.md"
        self.copy("run_log.md", "bench_fixture.md")
        base = log.read_text(encoding="utf-8").replace(self.REFUSED, self.NAMED)
        log.write_text(base, encoding="utf-8")
        self.commit("run_log.md", "bench_fixture.md")
        side = "| P-0001-side | P-0001 | abc | Darwin | published |\n"
        self.git("checkout", "-q", "-b", "side")
        log.write_text(base + side, encoding="utf-8")
        self.commit("run_log.md")
        self.git("checkout", "-q", "-")
        (self.root / "scripts").mkdir(exist_ok=True)
        (self.root / check_predictions.REWORDINGS).write_text(json.dumps({"lines": {
            check_predictions.digest(self.NAMED): check_predictions.digest(self.KIND)}}),
            encoding="utf-8")
        reworded = base.replace(self.NAMED, self.KIND)
        log.write_text(reworded, encoding="utf-8")
        self.commit("run_log.md")
        self.git("merge", "-q", "--no-ff", "--no-commit", "-s", "ours", "side")
        log.write_text(reworded + side, encoding="utf-8")
        self.commit("run_log.md")
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_merge_that_undoes_a_rewording(self):
        """r14-1: the branch from before the rewording merges the reworded trunk and keeps its
        own log, the line as it was: the rewording is undone, and that is refused, whichever
        parent is first."""
        self.copy("predictions.md")
        self.commit("predictions.md")
        log = self.results / "run_log.md"
        self.copy("run_log.md", "bench_fixture.md")
        base = log.read_text(encoding="utf-8").replace(self.REFUSED, self.NAMED)
        log.write_text(base, encoding="utf-8")
        self.commit("run_log.md", "bench_fixture.md")
        side = "| P-0001-side | P-0001 | abc | Darwin | published |\n"
        old = self.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        self.git("checkout", "-q", "-b", "trunk")
        log.write_text(base.replace(self.NAMED, self.KIND), encoding="utf-8")
        self.commit("run_log.md")
        self.git("checkout", "-q", old)
        log.write_text(base + side, encoding="utf-8")
        self.commit("run_log.md")
        (self.root / "scripts").mkdir(exist_ok=True)
        (self.root / check_predictions.REWORDINGS).write_text(json.dumps({"lines": {
            check_predictions.digest(self.NAMED): check_predictions.digest(self.KIND)}}),
            encoding="utf-8")
        for first, second in ((old, "trunk"), ("trunk", old)):
            with self.subTest(first=first):
                self.git("checkout", "-q", "--detach", first)
                self.git("merge", "-q", "--no-ff", "--no-commit", "-s", "ours", second)
                log.write_text(base + side, encoding="utf-8")
                self.commit("run_log.md")
                code, output = check(self.root)
                self.assertEqual(code, 1, output)
                self.assertIn("is back as it was", output)
                self.git("checkout", "-q", old)

    def test_a_line_reworded_twice(self):
        """r14-2: a line reworded by the kinds and then again by the grammar's order. A branch
        from before both merges cleanly into the trunk that holds the last form; a merge that
        keeps either earlier form while a parent holds the last is refused."""
        moved = self.KIND.replace("withdrawn: the sampler", "withdrawn: then the sampler")
        self.copy("predictions.md")
        self.commit("predictions.md")
        log = self.results / "run_log.md"
        self.copy("run_log.md", "bench_fixture.md")
        base = log.read_text(encoding="utf-8").replace(self.REFUSED, self.NAMED)
        log.write_text(base, encoding="utf-8")
        self.commit("run_log.md", "bench_fixture.md")
        side = "| P-0001-side | P-0001 | abc | Darwin | published |\n"
        old = self.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        self.git("checkout", "-q", "-b", "side")
        log.write_text(base + side, encoding="utf-8")
        self.commit("run_log.md")
        self.git("checkout", "-q", old)
        (self.root / "scripts").mkdir(exist_ok=True)
        (self.root / check_predictions.REWORDINGS).write_text(json.dumps({"lines": {
            check_predictions.digest(self.NAMED): check_predictions.digest(self.KIND),
            check_predictions.digest(self.KIND): check_predictions.digest(moved)}}),
            encoding="utf-8")
        log.write_text(base.replace(self.NAMED, self.KIND), encoding="utf-8")
        self.commit("run_log.md")
        log.write_text(base.replace(self.NAMED, moved), encoding="utf-8")
        trunk = self.commit("run_log.md")
        self.git("merge", "-q", "--no-ff", "--no-commit", "-s", "ours", "side")
        log.write_text(base.replace(self.NAMED, moved) + side, encoding="utf-8")
        self.commit("run_log.md")
        code, output = check(self.root)
        self.assertEqual(code, 0, output)
        for kept in (self.NAMED, self.KIND):
            with self.subTest(kept=kept):
                self.git("checkout", "-q", "--detach", trunk)
                self.git("merge", "-q", "--no-ff", "--no-commit", "-s", "ours", "side")
                log.write_text(base.replace(self.NAMED, kept) + side, encoding="utf-8")
                self.commit("run_log.md")
                code, output = check(self.root)
                self.assertEqual(code, 1, output)
                self.assertIn("is back as it was", output)
                self.git("checkout", "-q", old)

    def test_require_before_a_run(self):
        code, output = check(self.root, "--require", "P-0001")
        self.assertEqual(code, 1, output)
        self.copy("predictions.md")
        code, output = check(self.root, "--require", "P-0001")
        self.assertEqual(code, 1, output)
        self.assertIn("prediction-uncommitted", output)
        self.commit("predictions.md")
        code, output = check(self.root, "--require", "P-0001")
        self.assertEqual(code, 0, output)

    def test_a_prediction_after_the_tree_its_run_measured(self):
        # r7-4: the run measured C0 and was logged; the prediction came after it, and the
        # result after that. The file was still first committed after the prediction.
        measured = self.commit()
        self.copy("run_log.md")
        self.commit("run_log.md")
        self.copy("predictions.md")
        self.commit("predictions.md")
        self.result("- commit: " + measured[:12] + " (clean)", "- prediction: P-0001",
                    "- run_id: P-0001-20261101T000000Z")
        self.commit("bench_fixture.md")
        code, output = check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(f"FAIL prediction-after-run results/bench_fixture.md: ", output)
        self.assertIn(f"is not in the tree the run measured, {measured[:12]}", output)

    def test_a_prediction_in_the_tree_its_run_measured(self):
        self.copy("predictions.md")
        self.commit("predictions.md")
        measured = self.commit()
        self.copy("run_log.md")
        self.result("- commit: " + measured[:12] + " (exported by debian_sync.sh)",
                    "- prediction: P-0001", "- run_id: P-0001-20261031T100005Z")
        self.commit("run_log.md", "bench_fixture.md")
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_measured_commit_the_history_does_not_hold(self):
        self.in_order()
        self.result("- commit: 0123456789ab (clean)", "- prediction: P-0001",
                    "- run_id: P-0001-20261031T100005Z")
        self.assert_fails("measured-commit-unknown")

    def test_a_prediction_committed_after_its_run_began(self):
        began = 1793440805  # 2026-10-31T10:00:05Z, the fixture run's start.
        self.copy("predictions.md")
        self.commit("predictions.md", at=began + 1)
        self.copy("run_log.md", "bench_fixture.md")
        self.commit("run_log.md", "bench_fixture.md", at=began + 60)
        code, output = check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn("FAIL prediction-after-run results/bench_fixture.md: ", output)
        self.assertIn("not before the run began, 20261031T100005Z", output)

    def test_with_no_measured_commit_the_same_second_does_not_order_them(self):
        began = 1793440805
        self.copy("predictions.md")
        self.commit("predictions.md", at=began)
        self.copy("run_log.md", "bench_fixture.md")
        self.commit("run_log.md", "bench_fixture.md", at=began + 60)
        self.assert_fails("prediction-after-run")

    def test_with_the_measured_commit_its_ancestry_orders_them(self):
        began = 1793440805
        self.copy("predictions.md")
        measured = self.commit("predictions.md", at=began)
        self.copy("run_log.md")
        self.result("- commit: " + measured[:12] + " (clean)", "- prediction: P-0001",
                    "- run_id: P-0001-20261031T100005Z")
        self.commit("run_log.md", "bench_fixture.md", at=began + 60)
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_run_id_the_log_holds_only_as_words(self):
        self.in_order()
        self.result("- prediction: P-0001", "- run_id: published")
        self.assert_fails("run-missing-from-log")
        self.result("- prediction: P-0001", "- run_id: P-0001-20261031T10")
        self.assert_fails("run-missing-from-log")

    def test_a_result_that_places_its_run_nowhere(self):
        self.in_order()
        with open(self.results / "run_log.md", "a", encoding="utf-8") as log:
            log.write("| P-0001-first | P-0001 | abc | Darwin | published |\n")
        self.result("- prediction: P-0001", "- run_id: P-0001-first")
        self.assert_fails("run-unplaced")

    def test_no_git_says_the_history_was_not_checked(self):
        self.copy("predictions.md", "run_log.md", "bench_fixture.md")
        code, output = check(self.root, "--no-git")
        self.assertEqual(code, 0, output)
        self.assertIn("check_predictions: ok, history not checked: --no-git was given", output)
        shutil.rmtree(self.root / ".git")
        code, output = check(self.root)
        self.assertEqual(code, 0, output)
        self.assertIn(f"check_predictions: ok, history not checked: {self.root.resolve()} has no "
                      ".git", output)
        self.assertNotIn("check_predictions: ok\n", output)

    def test_no_git_still_needs_the_prediction_on_record(self):
        self.copy("predictions.md", "run_log.md", "bench_fixture.md")
        code, output = check(self.root, "--no-git")
        self.assertEqual(code, 0, output)
        (self.results / "predictions.md").unlink()
        code, output = check(self.root, "--no-git")
        self.assertEqual(code, 1)
        self.assertIn("prediction-missing", output)


def run_log_at(root, commit):
    """The run log at a commit of the history, which git must give."""
    found = git_env.run(["git", "-C", str(root), "show", f"{commit}:{check_predictions.RUN_LOG}"],
                        capture_output=True, text=True, check=False)
    if found.returncode != 0:
        raise AssertionError(f"{commit} holds no {check_predictions.RUN_LOG}: {found.stderr.strip()}")
    return found.stdout


def rewording_logs(root, steps):
    """For each (before, after) of steps, the run log at the commit each id names, each resolved
    through scripts/commit_ids.py: in the history of HEAD, or through scripts/commit_ids.csv to a
    commit that is, never an object that merely lies in the store. Where the tree holds no whole
    history (no .git, or a shallow clone) it skips, as it always has; in a whole history an id
    that resolves nowhere fails, and is never a skip."""
    if commit_ids.history(root)[0] != commit_ids.FULL_HISTORY:
        before, after = steps[0]
        raise unittest.SkipTest(f"this clone does not hold {before} and {after} (a shallow one?), "
                                "so only the pin on the file's bytes is checked")
    resolver = commit_ids.Resolver(root)
    logs = []
    for before, after in steps:
        pair = []
        for cited in (before, after):
            try:
                pair.append(run_log_at(root, resolver.resolve(cited)))
            except commit_ids.Unresolved as error:
                raise AssertionError(f"{cited} {error}") from None
        logs.append(tuple(pair))
    return logs


def changed_lines(logs):
    """{digest of a line as it was: digest of the line it became} over each (before, after)."""
    expected = {}
    for old, new in logs:
        old, new = old.split("\n"), new.split("\n")
        if len(old) != len(new):
            raise AssertionError(f"a rewording changed the log's {len(old)} lines to {len(new)}")
        expected.update({check_predictions.digest(a): check_predictions.digest(b)
                         for a, b in zip(old, new) if a != b})
    return expected


class Rewordings(unittest.TestCase):
    """r14-5: scripts/run_log_rewordings.json is pinned, so that no entry added later lets an
    edit of the log through unseen. Its entries are exactly the lines that changed between the
    log before and after each rewording commit, below; the file's sha256 is pinned too, so that
    any change to it is a change to this test. The commits are cited by their ids of the earlier
    history and resolved through scripts/commit_ids.csv. In a clone without the whole history (a
    shallow one) or a tree without .git, the history half is skipped and says so, and the pin on
    the file's bytes still holds; in a whole history an id that resolves nowhere fails."""

    # (the commit before, the rewording commit): the kinds (2026-11-13), then the grammar's
    # order (r14-2), then six kinds the raw records support (r14-9), the same day.
    STEPS = (("95772ae", "940484d"), ("731ae85", "4fa29bb"), ("a9e5a2d", "5cbb02f"))
    SHA256 = "efd5e3d9b7634e192bdb8dfbadfe0eeee4cc972e71940eb5056198694a7104a4"
    ENTRIES = 172

    def test_the_file_is_pinned(self):
        path = REPO_ROOT / check_predictions.REWORDINGS
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), self.SHA256)
        self.assertEqual(len(check_predictions.rewordings(REPO_ROOT)), self.ENTRIES)

    def test_the_entries_are_the_rewording_commits_changes(self):
        self.assertEqual(check_predictions.rewordings(REPO_ROOT),
                         changed_lines(rewording_logs(REPO_ROOT, self.STEPS)))


LOG = "# Run log\n\n| Run | Prediction | Commit | OS | Outcome |\n|---|---|---|---|---|\n"


class RewordingSteps(unittest.TestCase):
    """rewording_logs() on a scratch history of a log reworded once: through the map, in the
    history, and never by a skip where the history is whole."""

    def setUp(self):
        self.scratch = test_commit_ids.Scratch(self)
        self.root = self.scratch.repo()
        log = Path(self.root / check_predictions.RUN_LOG)
        log.parent.mkdir()
        self.before = self.scratch.commit(self.root, {check_predictions.RUN_LOG: LOG + "| a |\n"})
        self.after = self.scratch.commit(self.root, {check_predictions.RUN_LOG: LOG + "| b |\n"})
        self.old = (test_commit_ids.earlier(self.before)[:7], test_commit_ids.earlier(self.after)[:7])

    def mapped(self, *pairs):
        rows = [(cited, commit, self.scratch.tree(self.root, commit)) for cited, commit in pairs]
        (self.root / commit_ids.MAP).parent.mkdir(exist_ok=True)
        (self.root / commit_ids.MAP).write_text(test_commit_ids.map_text(*rows), encoding="utf-8")

    def test_ids_of_the_earlier_history_are_read_through_the_map(self):
        self.mapped((self.old[0], self.before), (self.old[1], self.after))
        self.assertEqual(changed_lines(rewording_logs(self.root, [self.old])),
                         {check_predictions.digest("| a |"): check_predictions.digest("| b |")})

    def test_ids_of_the_history_are_read_as_they_are(self):
        self.assertEqual(len(rewording_logs(self.root, [(self.before[:7], self.after[:12])])), 1)

    def fails(self, steps, why):
        """rewording_logs fails on steps, saying why; a skip is a failure of this test."""
        try:
            rewording_logs(self.root, steps)
        except unittest.SkipTest as skip:
            self.fail(f"a whole history was skipped: {skip}")
        except AssertionError as error:
            self.assertIn(why, str(error))
        else:
            self.fail("an id that resolves nowhere was read")

    def test_an_id_that_resolves_nowhere_fails_and_is_no_skip(self):
        self.mapped((self.old[0], self.before))
        self.fails([self.old], f"{self.old[1]} is not in the history and matches no row")

    def test_a_commit_in_the_store_but_not_the_history_fails(self):
        stray = self.scratch.stray(self.root)
        self.assertEqual(run_log_at(self.root, stray), LOG + "| b |\n")
        self.fails([(self.before[:7], stray[:12])], f"{stray[:12]} is not in the history")

    def test_without_the_whole_history_it_skips_as_before(self):
        copy = self.scratch.root / "copy"
        shutil.copytree(self.root, copy, ignore=shutil.ignore_patterns(".git"))
        for root in (self.scratch.shallow_clone(self.root), copy):
            with self.subTest(root=root.name):
                with self.assertRaisesRegex(unittest.SkipTest, rf"this clone does not hold "
                                            rf"{self.old[0]} and {self.old[1]} \(a shallow one\?\)"):
                    rewording_logs(root, [self.old])


class MeasuredThroughTheMap(unittest.TestCase):
    """The commit a result says it measured, resolved through scripts/commit_ids.py: an id of the
    earlier history through its row, and never an object that merely lies in the store."""

    def setUp(self):
        self.scratch = test_commit_ids.Scratch(self)
        self.root = self.scratch.repo()
        (self.root / "results").mkdir()
        shutil.copy(FIXTURE / "predictions.md", self.root / "results" / "predictions.md")
        self.scratch.commit(self.root)
        self.measured = self.scratch.commit(self.root, {"src.txt": "the code measured\n"})

    def result(self, cited, rows=()):
        shutil.copy(FIXTURE / "run_log.md", self.root / "results" / "run_log.md")
        (self.root / "results" / "bench_fixture.md").write_text(
            f"# A fixture result\n\n- commit: {cited} (clean)\n- prediction: P-0001\n"
            "- run_id: P-0001-20261031T100005Z\n", encoding="utf-8")
        if rows:
            (self.root / "scripts").mkdir(exist_ok=True)
            (self.root / commit_ids.MAP).write_text(test_commit_ids.map_text(*rows),
                                                    encoding="utf-8")
        self.scratch.commit(self.root)

    def test_an_id_of_the_earlier_history_resolves_through_its_row(self):
        old = test_commit_ids.earlier(self.measured)[:12]
        self.result(old, [(old, self.measured, self.scratch.tree(self.root, self.measured))])
        code, output = check(self.root)
        self.assertEqual(code, 0, output)

    def test_a_word_longer_than_its_rows_form_is_unknown(self):
        # A wrong id that merely begins with a row's cited id resolves nowhere.
        old = test_commit_ids.earlier(self.measured)
        self.result(old, [(old[:12], self.measured, self.scratch.tree(self.root, self.measured))])
        code, output = check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(f"FAIL measured-commit-unknown results/bench_fixture.md: {old} is not in the "
                      "history and matches no row", output)

    def test_a_commit_line_that_is_not_an_id_is_refused(self):
        # A digit too many, a letter or _ after the id, or capitals: refused and named, never
        # taken for a file that names no measured commit.
        old = test_commit_ids.earlier(self.measured)
        rows = [(old[:12], self.measured, self.scratch.tree(self.root, self.measured))]
        for value in (old + "0", old[:12] + "_wrong", old[:12].upper()):
            with self.subTest(value=value):
                self.result(value, rows)
                code, output = check(self.root)
                self.assertEqual(code, 1, output)
                self.assertIn(f"FAIL measured-commit-malformed results/bench_fixture.md: "
                              f"'- commit: {value} (clean)' is not", output)

    def test_a_commit_line_in_a_form_measured_does_not_read_is_refused(self):
        # One id is the field, then nothing or a parenthesis of the tree's closed set: a second
        # id, backticks, a parenthesis or prose with an id in it, and `- Commits:` outside the
        # summed file are refused and named, so that no id stands in a results field unordered.
        # Each case starts from the file as the test writes it.
        old = test_commit_ids.earlier(self.measured)[:12]
        rows = [(old, self.measured, self.scratch.tree(self.root, self.measured))]
        other = self.measured[:12]
        for line in (f"- commit: `{old}`", f"- commit: {old}, {other}",
                     f"- commit: {old}, then {other}", f"- commit: {old} (then {other})",
                     f"- Commits: {old}"):
            with self.subTest(line=line):
                self.result(old, rows)
                path = self.root / "results" / "bench_fixture.md"
                path.write_text(path.read_text(encoding="utf-8").replace(
                    f"- commit: {old} (clean)", line), encoding="utf-8")
                code, output = check(self.root)
                self.assertEqual(code, 1, output)
                self.assertIn(f"FAIL measured-commit-malformed results/bench_fixture.md: "
                              f"{line!r} is not", output)

    def test_a_second_commit_line_is_refused(self):
        # Two field lines: MEASURED would read the first alone, so the file is refused, named.
        # A line that only resembles the field, beside it, is prose, and the field is read.
        old = test_commit_ids.earlier(self.measured)[:12]
        rows = [(old, self.measured, self.scratch.tree(self.root, self.measured))]
        path = self.root / "results" / "bench_fixture.md"
        for extra, code_word in ((f"- commit: {self.measured[:12]}", "measured-commit-twice"),
                                 (f"- Commit: {old}", "measured-commit-twice"),
                                 (f"- commit_id: {self.measured[:12]}", None)):
            with self.subTest(extra=extra):
                self.result(old, rows)
                path.write_text(path.read_text(encoding="utf-8") + extra + "\n",
                                encoding="utf-8")
                code, output = check(self.root)
                if code_word is None:
                    self.assertEqual(code, 0, output)
                else:
                    self.assertEqual(code, 1, output)
                    self.assertIn(f"FAIL {code_word} results/bench_fixture.md: holds 2 field "
                                  "lines", output)

    def test_without_its_row_an_id_of_the_earlier_history_is_unknown(self):
        old = test_commit_ids.earlier(self.measured)[:12]
        self.result(old)
        code, output = check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(f"FAIL measured-commit-unknown results/bench_fixture.md: {old} is not in the "
                      "history and matches no row", output)

    def test_a_row_whose_commit_has_another_tree_is_unknown(self):
        old = test_commit_ids.earlier(self.measured)[:12]
        first = self.scratch.git("-C", self.root, "rev-list", "--max-parents=0", "HEAD").strip()
        self.result(old, [(old, self.measured, self.scratch.tree(self.root, first))])
        code, output = check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn("whose tree is not the row's", output)

    def test_a_commit_in_the_store_but_not_the_history_is_unknown(self):
        stray = self.scratch.stray(self.root)
        self.result(stray[:12])
        code, output = check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(f"FAIL measured-commit-unknown results/bench_fixture.md: {stray[:12]} is not "
                      "in the history", output)


if __name__ == "__main__":
    unittest.main()
