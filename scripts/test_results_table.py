#!/usr/bin/env python3
"""results_table.py on a copy of the real results: what RESULTS.md, the README's headline and
WRITEUP.md's table of missed targets must show, and what each must refuse."""

import contextlib
import io
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gate_numbers  # noqa: E402
import gates  # noqa: E402
import results_table  # noqa: E402

REPO_ROOT = results_table.REPO_ROOT
SCRATCH = REPO_ROOT / "build"
SCRATCH.mkdir(exist_ok=True)
ORACLE = "results/oracle_12302019.md"
TRADES = "results/trades_10302019.md"
BOOK_FIXTURES = REPO_ROOT / "tests" / "fixtures" / "bench_results"
BOOK_FIXTURE = "good_book_mac.md"
BOOK = "bench_book_hash-linked_ram_fixture_12302019.md"  # Beside the real files, not over one.
HEADLINE_BOOK = "results/bench_book_paged-flat_ram_debian_12302019.md"
UNJUDGED_BOOK = "results/bench_book_paged-flat_ram_mac_12302019.md"
HEADLINE_BACKTEST = "results/backtest_quoting_debian_12302019.md"
PARSE = "results/parse_rate_debian_12302019.md"
# Where PARSE's T-PARSE-3 row says its bar's day is judged.
PARSE3_JUDGED = "judged on 10302019, in results/parse_rate_debian_10302019.md"


def tables_of(output):
    """RESULTS.md's tables, as results_table.py prints them: its second generated block."""
    return output.split("RESULTS.md:\n")[2]


class ResultsTable(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        shutil.copytree(REPO_ROOT / "results", self.root / "results")
        shutil.copy(REPO_ROOT / "README.md", self.root / "README.md")
        shutil.copy(REPO_ROOT / "RESULTS.md", self.root / "RESULTS.md")
        shutil.copy(REPO_ROOT / "WRITEUP.md", self.root / "WRITEUP.md")
        shutil.copy(REPO_ROOT / "BENCHMARKS.md", self.root / "BENCHMARKS.md")

    def run_table(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = results_table.main(["--root", str(self.root), *extra])
        return code, out.getvalue()

    def edit(self, name, old, new):
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, old)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def unpublish_bar_day(self):
        """The copy as it stood before T-PARSE-3's bar's day had its file: that file gone, the
        run-log rows of its prediction, which publishing it added, and the other day's T-PARSE-3
        row in the words its driver gave it then, that the bar's day was not measured. Both
        states of the pages are held so: the real one, and this one."""
        other = self.root / PARSE
        other.write_text(other.read_text(encoding="utf-8").replace(
            f"; {PARSE3_JUDGED} |", "; not measured on 10302019 |"), encoding="utf-8")
        path = self.root / "results" / results_table.PARSE_BAR_DAY
        if not path.is_file():
            return
        prediction = results_table.header_field(path.read_text(encoding="utf-8"), "prediction",
                                                results_table.PARSE_BAR_DAY)
        path.unlink()
        log = self.root / "results" / "run_log.md"
        lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
        log.write_text("".join(line for line in lines if not line.startswith("| ")
                               or line.split(" | ")[1] != prediction), encoding="utf-8")

    def bar_day_verdict(self):
        """T-PARSE-3's verdict word on its bar's day, read from that day's file, or None."""
        path = self.root / "results" / results_table.PARSE_BAR_DAY
        if not path.is_file():
            return None
        cells = results_table.one_target_row("T-PARSE-3", results_table.PARSE_BAR_DAY,
                                             path.read_text(encoding="utf-8"))
        return results_table.verdict_word(cells["Verdict"])

    def row(self, check, day):
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        rows = [line for line in output.splitlines()
                if line.startswith(f"| {check} | {day} |")]
        self.assertEqual(len(rows), 1, output)
        return rows[0]

    def test_the_repository_passes(self):
        code, output = self.run_table("--check")
        self.assertEqual(code, 0, output)

    def test_every_failing_verdict_is_shown(self):
        for day in ("10302019", "12302019"):
            self.assertIn("| **FAIL** |", self.row("T-INV-2", day))
            self.assertIn("strict:", self.row("T-INV-2", day))
        self.assertIn("| **NOT AVAILABLE** |", self.row("T-TRADE-2", "01302019_BX"))
        for day in ("10302019", "12302019"):
            self.assertIn("| PASS |", self.row("T-TRADE-2", day))

    def test_t_inv_3_stands_beside_t_inv_2_on_both_days(self):
        row = self.row("T-INV-3", "12302019")
        self.assertIn("| PASS | 0 violations: 0 crossed and 0 locked with no leftover", row)
        self.assertIn("22 of 33 resumptions", row)
        self.assertIn("2 of 8 resumptions", self.row("T-INV-3", "10302019"))

    def test_a_failed_t_inv_3_is_shown_failing(self):
        self.edit(ORACLE, "Verdict: **PASS**, 0 violations. This check",
                  "Verdict: **FAIL**, 3 violations. This check")
        row = self.row("T-INV-3", "12302019")
        self.assertIn("| **FAIL** | 3 violations:", row)

    def test_a_failed_t_trade_3_names_its_symbols(self):
        self.edit(TRADES, "| T-TRADE-3 | **PASS** | 0 |", "| T-TRADE-3 | **FAIL** | 2 |")
        self.edit(TRADES, "## Per message type\n",
                  "- equal_odd_lots 5766 of 5767 symbols\n"
                  "- `t3_odd_lots message=1 locate=1 symbol=BRK.A feed 1, MIDAS 2`\n\n"
                  "## Per message type\n")
        row = self.row("T-TRADE-3", "10302019")
        self.assertIn("| **FAIL** | odd-lot columns wrong on BRK.A, equal on 5766 of 5767", row)
        self.assertRegex(row, r"shares equal on ([\d,]+) of \1\b")

    def test_a_t_trade_3_failure_outside_the_odd_lots_names_its_column_and_symbol(self):
        self.edit(TRADES, "| T-TRADE-3 | **PASS** | 0 |", "| T-TRADE-3 | **FAIL** | 2 |")
        self.edit(TRADES, "## Per message type\n",
                  "- equal_shares 5766 of 5767 symbols\n"
                  "- equal_prints 5766 of 5767 symbols\n"
                  "- `t3_trade_shares message=1 locate=1 symbol=PLAB feed 200, MIDAS 100`\n"
                  "- `t3_trades message=1 locate=1 symbol=PLAB feed 2, MIDAS 1`\n\n"
                  "## Per message type\n")
        row = self.row("T-TRADE-3", "10302019")
        self.assertIn("| **FAIL** | trade_shares wrong on PLAB, trades wrong on PLAB; "
                      "equal_shares 5766 of 5767, equal_prints 5766 of 5767;", row)
        # Every failing row carries the pinned window's share count, odd lots wrong or not.
        self.assertRegex(row, r"; shares equal on [\d,]+ of [\d,]+;")
        self.assertNotIn("odd-lot", row)

    def test_a_day_of_another_venue_keeps_its_suffix_and_says_why_t_trade_2_did_not_run(self):
        row = self.row("T-TRADE-2", "01302019_BX")
        self.assertIn("| **NOT AVAILABLE** | CrossStats is Nasdaq's file of its own crosses, and "
                      "this is a BX feed", row)
        self.assertIn("(results/trades_01302019_BX.md)", row)
        self.assertIn("| PASS |", self.row("T-TRADE-2", "01302019"))

    def test_a_nasdaq_day_with_no_cross_file_says_so(self):
        # Every Nasdaq day now has its file, so the BX day's text stands in for one without.
        text = (self.root / "results" / "trades_01302019_BX.md").read_text(encoding="utf-8")
        old = ("T-TRADE-2 is not available on 01302019_BX: CrossStats is Nasdaq's file of its own "
               "crosses, and this is a BX feed, so ")
        self.assertEqual(text.count(old), 1)
        text = text.replace(old, "T-TRADE-2 is not available on 10302019: no CrossStats file for "
                                 "that day is in hand, so ")
        (self.root / TRADES).write_text(text, encoding="utf-8")
        row = self.row("T-TRADE-2", "10302019")
        self.assertIn("| **NOT AVAILABLE** | no CrossStats file for that day is in hand", row)

    def test_a_late_day_says_its_odd_lots_were_not_compared(self):
        self.edit(TRADES, "## Results\n", "## Results\n\nThe odd-lot columns were not compared.\n")
        self.assertIn("odd-lot columns not compared", self.row("T-TRADE-3", "10302019"))

    def test_every_row_says_whether_every_arm_agreed(self):
        for check in ("T-ORACLE-1", "T-INV-2", "T-ALLOC-1"):
            self.assertIn("; the same on 4 arms |", self.row(check, "12302019"))
        self.assertIn("; the same on 4 arms |", self.row("T-TRADE-5", "10302019"))

    def test_an_arm_with_another_verdict_fails_its_row(self):
        self.edit(ORACLE, "| `paged_flat` | PASS | PASS |", "| `paged_flat` | FAIL | PASS |")
        row = self.row("T-ORACLE-1", "12302019")
        self.assertIn("| **FAIL** |", row)
        self.assertIn("the arms disagree: paged_flat FAIL", row)
        self.assertIn("| PASS |", self.row("T-INV-1", "12302019"))

    def test_an_arm_with_another_trade_verdict_fails_its_row(self):
        self.edit(TRADES, "| `hash_flat` | PASS | PASS | PASS | PASS |",
                  "| `hash_flat` | PASS | PASS | PASS | FAIL |")
        row = self.row("T-TRADE-5", "10302019")
        self.assertIn("| **FAIL** |", row)
        self.assertIn("the arms disagree: hash_flat FAIL", row)

    def test_a_file_with_no_table_of_arms_is_refused(self):
        self.edit(ORACLE, "## Every arm of the fast book\n", "## Arms\n")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("Every arm of the fast book", output)

    def test_harness_rows_carry_their_label_and_host(self):
        _, output = self.run_table()
        rows = [line for line in output.splitlines() if line.startswith("| Harness proof")]
        self.assertEqual(len(rows), 2, output)
        self.assertIn("| debian |", rows[0])
        self.assertIn("| macOS (M4 Max) |", rows[1])

    def test_a_failed_run_stays_in_the_run_table(self):
        _, output = self.run_table()
        self.assertIn("`chase verdict FAIL`", output)
        self.assertIn("`refused at repetition 1`", output)

    def test_every_run_row_reaches_the_table(self):
        _, output = self.run_table()
        log = (self.root / "results" / "run_log.md").read_text(encoding="utf-8")
        runs = [line for line in log.splitlines() if line.startswith("| P-")]
        shown = [line for line in output.splitlines() if line.startswith("| `P-")]
        self.assertEqual(len(shown), len(runs))
        self.assertIn("| `P-0601-20261106T031311Z_scalar-w2-1` |", output)
        self.assertIn("| `P-0024-window-12302019` |", output)

    def test_of_the_rows_with_one_run_id_the_last_stands(self):
        path = self.root / "results" / "run_log.md"
        log = path.read_text(encoding="utf-8")
        lines = log.splitlines()
        rows = [number for number, line in enumerate(lines, 1)
                if line.startswith("| P-0023-20261110T103318Z |")]
        self.assertEqual(len(rows), 2)
        _, output = self.run_table()
        shown = [line for line in output.splitlines()
                 if line.startswith("| `P-0023-20261110T103318Z` |")]
        self.assertEqual([line.rsplit(" | ", 1)[1] for line in shown],
                         [f"no: `run_log.md:{rows[1]}` stands |", "yes |"])
        # A row appended for the run takes its place, and both earlier rows name it.
        path.write_text(log + "| P-0023-20261110T103318Z | P-0023 | abc | Darwin | withdrawn: "
                              "a test |\n", encoding="utf-8")
        _, output = self.run_table()
        shown = [line for line in output.splitlines()
                 if line.startswith("| `P-0023-20261110T103318Z` |")]
        self.assertEqual([line.rsplit(" | ", 1)[1] for line in shown],
                         [f"no: `run_log.md:{len(lines) + 1}` stands |"] * 2 + ["yes |"])

    def test_the_summary_gives_each_target_one_verdict_from_its_rows(self):
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        summary = output.split("RESULTS.md:\n")[1]
        # Missed if any row its bar judges is missed: T-BT-3 is met on the Mac, missed on Zen 1.
        self.assertIn("| T-BT-3 | real-day replay with shadow orders in real queues | **missed** | "
                      "debian: 1 missed; macOS: 1 met |", summary)
        self.assertIn("| T-INV-2 | the book is never crossed | **missed** | macOS: 9 FAIL, 1 PASS |",
                      summary)
        # T-PARSE-3 as its bar's day's file judges it, beside the other day's figure.
        word = self.bar_day_verdict()
        if word is not None:
            shown = "met" if word == "met" else "**missed**"
            self.assertIn(f"| T-PARSE-3 | strict decode of every field | {shown} | debian: 1 "
                          f"{word}, 1 above the bar on another day |", summary)
        self.assertIn("| T-BOOK-3 | book memory | met |", summary)
        _, targets = results_table.benchmark_targets(self.root)
        rows = [line.split(" | ")[0][2:] for line in summary.splitlines()
                if line.startswith("| ") and not line.startswith(("| Target |", "|---"))]
        self.assertEqual(rows, targets)
        # Before its bar's day had a file: no verdict, the other day's figure alone.
        self.unpublish_bar_day()
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        self.assertIn("| T-PARSE-3 | strict decode of every field | no verdict | debian: 1 above "
                      "the bar on another day |", output.split("RESULTS.md:\n")[1])
        self.edit("BENCHMARKS.md", "### T-PARSE-2:", "### T-PARSE-9: a target with no row\n"
                  "- **Target:** none.\n\n### T-PARSE-2:")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("BENCHMARKS.md: ['T-PARSE-9'] in no row or account of RESULTS.md's summary",
                      output)

    def test_the_readme_counts_the_summarys_verdicts(self):
        shown = [row[2] for row in results_table.summary_rows(self.root)]
        met, missed, none = (shown.count(word) for word in ("met", "**missed**", "no verdict"))
        self.assertEqual(met + missed + none, len(shown))
        self.assertTrue(met and missed and none)
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        self.assertEqual(output.split("README.md:\n")[2].splitlines()[0],
                         f"Of the {len(shown)} targets in [RESULTS.md's summary]"
                         f"(RESULTS.md#summary), {met} are met, {missed} are missed and {none} "
                         "have no verdict.")
        self.edit("README.md", f", {missed} are missed and", f", {missed - 1} are missed and")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"results_table: FAIL README\.md:\d+: differs from a fresh run")

    def test_the_fault_matrix_row_says_which_faults_this_host_did_not_run(self):
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        row = next(line for line in output.splitlines() if line.startswith("| Fault matrix |"))
        self.assertIn("; 14 faults for Linux only are not run on this host, and their run on a "
                      "host of that system is recorded in docs/NOTES.md |", row)

    def test_the_fuzz_run_has_a_row_beside_the_fault_matrix_and_in_the_run_table(self):
        row = self.row("Fuzzing", "none")
        self.assertIn("| macOS | 9 of 9 clean | every target 1,800 s, exit 0 and 0 crashes |", row)
        _, output = self.run_table()
        self.assertIn("| `fuzz-30min-20261113T121433Z` | `none: a check, not a measurement` |",
                      output)

    def test_fuzzing_is_met_only_while_its_file_shows_every_target_clean(self):
        self.edit("results/fuzz_30min_mac.md", "- Result: 9 of 9 clean", "- Result: 8 of 9 clean")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("results/fuzz_30min_mac.md: WRITEUP.md's table accounts Fuzzing met, and "
                      "the file does not show every target clean", output)

    def test_the_final_review_has_a_row_that_follows_its_file(self):
        text = (self.root / "results" / "final_review.md").read_text(encoding="utf-8")
        header = dict(re.findall(r"^- (\w+): (.*)$", text, re.MULTILINE))
        row = self.row("Final review", "none")
        self.assertIn(f"| none | {header['Result']} |", row)
        self.assertIn(f"| {header['Reviewers']} reviewers, {header['Findings']} findings "
                      f"({header['Severities']}); {header['Outcomes']} |", row)
        findings = int(header["Findings"])
        self.edit("results/final_review.md", f"- Findings: {findings}\n",
                  f"- Findings: {findings - 1}\n")
        self.assertIn(f"| {header['Reviewers']} reviewers, {findings - 1} findings (",
                      self.row("Final review", "none"))
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL RESULTS.md:", output)

    def test_a_run_row_the_table_cannot_place_is_refused(self):
        path = self.root / "results" / "run_log.md"
        path.write_text(path.read_text(encoding="utf-8")
                        + "| P-0999 typed by hand | P-0999 | abc | Darwin | published |\n",
                        encoding="utf-8")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"results_table: FAIL results/run_log\.md:\d+: a line of the "
                                 r"table that is not a run with five cells")

    def test_a_changed_verdict_changes_the_table_and_fails_the_check(self):
        self.edit(ORACLE, "Verdict, strict: **FAIL**", "Verdict, strict: **PASS**")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL RESULTS.md:", output)

    def test_a_row_typed_over_fails(self):
        self.edit("RESULTS.md", "| PASS | 0 divergences in 268", "| PASS | no divergences at all in 268")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)

    def test_a_line_typed_in_fails(self):
        self.edit("RESULTS.md", results_table.END, "| one more row |\n" + results_table.END)
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)

    def test_write_mends_what_check_refused(self):
        self.edit("RESULTS.md", "| PASS | 0 divergences in 268", "| PASS | no divergences at all in 268")
        self.edit("README.md", "| 5.15 M msg/s; `paged-flat`", "| 16.5 M msg/s; `paged-flat`")
        self.assertEqual(self.run_table("--write")[0], 0)
        self.assertEqual(self.run_table("--check")[0], 0)

    def test_a_missing_marker_fails(self):
        self.edit("RESULTS.md", results_table.END + "\n", "")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("marker", output)

    def test_a_results_file_with_no_reader_is_refused(self):
        (self.root / "results" / "new_kind.md").write_text("# New\n", encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("results/new_kind.md", output)

    def test_a_profile_gets_a_summary_row_and_one_without_a_summary_is_refused(self):
        text = ("# Flamegraph: replay on debian\n\n## Header\n\n- host: debian\n"
                "- commit: 0123456789ab (clean)\n- summary: 10 samples, cycles:u\n")
        path = self.root / "results" / "flamegraph_fixture_debian_12302019.md"
        path.write_text(text, encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        self.assertIn("| Flamegraph: replay on debian | debian | 10 samples, cycles:u | "
                      "`0123456789ab` |", output)
        path.write_text(text.replace("- summary:", "- note:"), encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)

    def test_a_verdict_no_row_took_up_is_refused(self):
        self.edit(ORACLE, "## T-ALLOC-1:", "## T-NEW-1: new\n\nVerdict: **FAIL**\n\n## T-ALLOC-1:")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("6 verdicts in the file, 5 rows", output)

    def test_every_book_target_reaches_the_book_targets_table(self):
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        books = sorted((self.root / "results").glob("bench_book_*.md"))
        self.assertGreater(len(books), 0)
        seen = 0
        for path in books:
            for cells in results_table.targets_table(path.name, path.read_text(encoding="utf-8")):
                verdict = cells["Verdict"]
                if verdict.startswith("missed: "):
                    verdict = "**missed**: " + verdict.removeprefix("missed: ")
                # A gap between ratios is written as a difference, never as a factor.
                verdict = results_table.ratio_gap(verdict)
                want = (f"| {cells['Target']} | ", f"| {cells['Bar']} | {cells['Bar set on']} | "
                        f"{cells['Measured here'] or '–'} | {verdict} | ",
                        f"(results/{path.name}) |")
                rows = [line for line in output.splitlines()
                        if line.startswith(want[0]) and want[1] in line and line.endswith(want[2])]
                self.assertEqual(len(rows), 1, f"{path.name} {cells['Target']}")
                seen += 1
        self.assertEqual(seen, 10 * len(books))
        self.assertIn("| **missed**: p50 by 19.14 ns, p99 by 288.86 ns, p99.9 by 598.00 ns |",
                      output)

    def test_a_book_miss_and_a_target_not_measured_keep_their_words(self):
        name = "results/bench_book_paged-flat_ram_debian_12302019.md"
        self.edit(name, "| missed: rate by 11.25 M msg/s |", "| missed: rate by 99.99 M msg/s |")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        self.assertIn("| rate 5.15 M msg/s | **missed**: rate by 99.99 M msg/s |", output)
        self.assertIn("| – | not measured in this run: needs the input mapped and the top of "
                      "book tracked |", output)

    def test_a_targets_verdict_no_row_took_up_is_refused(self):
        name = "results/backtest_shadow_debian_12302019.md"
        text = (self.root / name).read_text(encoding="utf-8")
        row = re.search(r"^\| T-BT-3 \|.*\|$", text, re.MULTILINE)[0]
        self.edit(name, row + "\n", row + "\n| T-BT-9 | ≥ 1 | 0 | missed: by 1 |\n")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {name}: its targets table gives 2 verdicts, and the "
                      "rows here take up 1", output)

    def test_a_book_targets_row_with_a_cell_missing_is_refused(self):
        name = "results/bench_book_paged-flat_ram_debian_12302019.md"
        self.edit(name, "| T-BOOK-3 | ≤ 1.4 GB of book | a size, comparable on any host | "
                        "book 0.69 GB | met |", "| T-BOOK-3 | ≤ 1.4 GB of book | met |")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("T-BOOK-3's row has 3 cells, its targets table 5", output)

    def test_a_trade_verdict_dropped_from_its_table_is_refused(self):
        self.edit(TRADES, "| T-TRADE-3 | **PASS** | 0 |\n", "")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)

    def test_a_benchmark_with_no_harness_label_is_held_to_the_book_rules(self):
        name = "results/bench_replay_stub_mac_12302019.md"
        text = (self.root / name).read_text(encoding="utf-8")
        (self.root / name).write_text(text.replace(results_table.HARNESS_LABEL, "A result."),
                                      encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("- design:", output)

    def test_a_harness_label_off_its_line_is_held_to_the_book_rules(self):
        name = "results/bench_replay_stub_mac_12302019.md"
        label = f"**{results_table.HARNESS_LABEL} "
        text = (self.root / name).read_text(encoding="utf-8")
        moved = text.replace(label, "**A result. ", 1).replace(
            "Numbers from the two hosts", f"Not the {results_table.HARNESS_LABEL} Numbers from "
            "the two hosts", 1)
        self.assertNotEqual(moved, text)
        (self.root / name).write_text(moved, encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("- design:", output)

    def test_a_book_file_labelled_the_stub_is_refused(self):
        stub = (self.root / "results/bench_replay_stub_mac_12302019.md").read_text(encoding="utf-8")
        (self.root / "results/bench_book_planted_mac_12302019.md").write_text(stub,
                                                                              encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("results/bench_book_planted_mac_12302019.md: a book file's name, labelled "
                      "the stub's", output)

    def add_book(self, fixture=BOOK_FIXTURE):
        name = f"results/{BOOK}"
        shutil.copy(BOOK_FIXTURES / fixture, self.root / name)
        return name

    def test_a_book_file_gets_a_row_of_its_own(self):
        self.add_book()
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        rows = [line for line in output.splitlines()
                if line.startswith("| `hash-linked` |") and f"(results/{BOOK})" in line]
        self.assertEqual(len(rows), 1, output)
        # r5-2: a Mac run from before the sampler rule says, in its row, that none ran beside it.
        self.assertIn("| ram | not tracked | 12302019 | macOS (M4 Max) | not pinned; sampler: "
                      f"{results_table.check_results.SAMPLER_BEFORE_RULE} |", rows[0])
        self.assertIn(f"[results/{BOOK}](results/{BOOK})", rows[0])
        self.assertIn("macOS cannot pin a thread", output)

    def test_a_book_file_missing_a_field_is_refused(self):
        name = self.add_book()
        for line in ("- design: ", "- input: ", "- top_of_book: ",
                     "| Batch mean per book message, ns |", "| Book memory, MiB |",
                     "| Throughput, messages/s |"):
            with self.subTest(line=line):
                self.add_book()
                path = self.root / name
                text = path.read_text(encoding="utf-8")
                kept = [row for row in text.splitlines(keepends=True) if not row.startswith(line)]
                self.assertNotEqual(len(kept), len(text.splitlines()), line)
                path.write_text("".join(kept), encoding="utf-8")
                code, output = self.run_table()
                self.assertEqual(code, 1, output)
                self.assertIn(f"results_table: FAIL {name}", output)

    def test_a_book_figure_that_is_not_a_number_is_refused(self):
        name = self.add_book()
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        path.write_text(re.sub(r"^\| Book memory, MiB \| [^|]+\|", "| Book memory, MiB | n/a |",
                               text, count=1, flags=re.MULTILINE), encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("Book memory, MiB is 'n/a', not a figure", output)

    def test_t_oracle_2_gets_one_row_from_the_sum_of_the_sessions(self):
        import oracle_sessions  # noqa: PLC0415

        path = self.root / "results" / oracle_sessions.OUT
        path.write_text(oracle_sessions.generate(self.root), encoding="utf-8")
        if "Verdict: **PASS**" in path.read_text(encoding="utf-8"):  # Shown failing, either way.
            self.edit(f"results/{oracle_sessions.OUT}", "Verdict: **PASS**", "Verdict: **FAIL**")
        self.assertIn("| **FAIL** | 0 divergences in ", self.row("T-ORACLE-2", "every session"))
        self.edit(f"results/{oracle_sessions.OUT}", "Verdict: **FAIL**", "Verdict: **PASS**")
        self.assertIn("| PASS | 0 divergences in ", self.row("T-ORACLE-2", "every session"))

    def test_a_backtest_file_gets_a_row_of_its_own(self):
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import test_backtest_results  # noqa: E402, PLC0415

        name = "backtest_shadow_fixture_12302019.md"
        (self.root / "results" / name).write_text(test_backtest_results.SHADOW, encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        rows = [line for line in output.splitlines() if f"(results/{name})" in line]
        self.assertEqual(len(rows), 1, output)
        self.assertIn("| shadow | T-BT-3 | 12302019 | macOS (M4 Max) | not pinned; sampler: "
                      f"{results_table.check_results.SAMPLER_BEFORE_RULE} | ≥ 4.61 M "
                      "messages/s | 5,425,845 messages/s |", rows[0])
        self.assertIn("| met | `abc` |", rows[0])
        path = self.root / "results" / name
        path.write_text(test_backtest_results.SHADOW.replace("| Engine events/s |", "| x |"),
                        encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL results/{name}", output)

    def test_an_alloc_file_gets_a_row_for_each_arm_and_its_fault_check(self):
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import test_alloc_results  # noqa: E402, PLC0415

        name = "alloc_arms_fixture_12302019.md"
        path = self.root / "results" / name
        path.write_text(test_alloc_results.GOOD, encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        rows = [line for line in output.splitlines()
                if line.startswith("| ") and f"(results/{name})" in line]
        self.assertEqual([row.split(" | ")[0][2:] for row in rows],
                         list(test_alloc_results.ARMS), output)
        self.assertIn("| malloc-fresh | 12302019 | macOS (M4 Max) | not pinned |", rows[0])
        self.assertIn("| – |", rows[0])
        for row in rows:
            arm = row.split(" | ")[0][2:]
            judged = "zero" if arm in test_alloc_results.POOLS else "not judged: a heap arm"
            self.assertIn(f"| {judged} |", row)
        self.assertIn("it read: PASS: no page fault", output)
        self.assertIn("the pools' pages requested as `huge-if-offered`.", output)
        path.write_text(re.sub(r"(?m)^\| pool-fifo \| all \|.*\n", "", test_alloc_results.GOOD),
                        encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL results/{name}: pool-fifo has no latency", output)

    def test_an_spsc_file_gets_a_row_for_each_comparison(self):
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import test_spsc_results  # noqa: E402, PLC0415

        name = "spsc_queues_fixture_12302019.md"
        (self.root / "results" / name).write_text(test_spsc_results.QUEUES_FILE,
                                                  encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        rows = [line for line in output.splitlines() if f"(results/{name})" in line]
        self.assertEqual(len(rows), 3, output)
        self.assertIn("| T-SPSC-1 | boost rtt / project rtt | 12302019 | macOS (M4 Max) | "
                      "neither thread pinned | 1.78× | ≥ 1.16× | host differs | `abc` |", rows[0])
        # A two-thread run on debian names both cores, the peer's from its own field.
        self.assertIn("| T-SPSC-3 | pipelined time / single-threaded time | 12302019 | debian | "
                      "pinned to cores 4 and 6 |", output)
        path = self.root / "results" / name
        path.write_text(re.sub(r"(?m)^\| T-SPSC-\d \|.*\n", "", test_spsc_results.QUEUES_FILE),
                        encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL results/{name}: no SPSC target row", output)

    def test_a_wasm_file_gets_a_row_of_its_own(self):
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import test_demo  # noqa: E402, PLC0415
        import wasm_report  # noqa: E402, PLC0415

        native, browser, stderr = test_demo.records()
        name = "wasm_replay_mac_12302019.md"
        path = self.root / "results" / name
        path.write_text(wasm_report.render(native, browser, stderr, stderr), encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        results_page = tables_of(output)
        rows = [line for line in results_page.splitlines() if f"(results/{name})" in line]
        self.assertEqual(len(rows), 1, output)
        self.assertIn("| T-WASM-1 | TEST | 12302019 | macOS (M4 Max) | Google Chrome for Testing "
                      "153.0.8010.12 | 24,875,622 | 19,083,969 | 1.30× | browser differs: Google "
                      "Chrome for Testing 153.0.8010.12, not Google Chrome | `0123456789ab` |",
                      rows[0])
        self.edit(f"results/{name}", "| Native, messages/s |", "| x |")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL results/{name}", output)

    def test_t_mm_2_shows_each_spread_and_its_verdict(self):
        row = self.row("T-MM-2", "none")
        self.assertIn("| **FAIL** | average spread 1.4918, 1.3490, 3.0317 against the paper's "
                      "1.49, 1.35, 3.02: 2 of 3 match at two decimals;", row)
        self.edit("results/mm_as_tables.md", "**Verdict: FAIL**", "**Verdict: PASS**")
        rows = [line for line in results_table.generate(self.root)
                if line.startswith("| T-MM-2 | none |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("| PASS |", rows[0])
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL results/mm_as_tables.md: T-MM-2 is PASS, and "
                      "WRITEUP.md's table names it as a miss", output)
        self.edit("results/mm_as_tables.md", "| 0.01 | 1.35 | 1.3490 |", "| 0.01 | 1.35 | x |")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL results/mm_as_tables.md: 2 average spreads, not 3",
                      output)

    def test_the_market_maker_shows_every_run_of_its_report_day(self):
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        rows = [line for line in output.splitlines() if line.startswith(("| AMD | ", "| BYND | "))]
        self.assertEqual(len(rows), 14, output)
        self.assertIn("an FOMC day. No edge is claimed. 2 symbols on one day", output)
        self.assertNotIn("One symbol-day", output)

    def test_the_targets_held_by_tests_name_real_tests_and_no_file(self):
        cmake = (REPO_ROOT / "tests" / "CMakeLists.txt").read_text(encoding="utf-8")
        registered = (set(re.findall(r"^\s*itch_add_test\((\w+)", cmake, re.MULTILINE))
                      | set(re.findall(r"add_test\(NAME (\w+)", cmake)))
        gates = (REPO_ROOT / "scripts" / "gates.py").read_text(encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        for target, _, tests, gate_names in results_table.HELD_BY_TESTS:
            for name in tests:
                self.assertIn(name, registered, f"{target}: {name} is no ctest entry")
                self.assertIn(f"`{name}`", output)
            for name in gate_names:
                self.assertIn(f'Gate("{name}"', gates, f"{target}: {name} is no gate")
                self.assertIn(f"`{name}`", output)
            self.assertIn(target, results_table.ACCOUNTED)
            for path in (self.root / "results").glob("*.md"):
                self.assertNotRegex(path.read_text(encoding="utf-8"),
                                    rf"(?m)^\| {re.escape(target)} \|", path.name)
        self.assertIn("T-BT-2 and T-MM-1 have no row here: no results file holds them", output)

    def test_a_market_maker_run_dropped_from_a_table_is_refused(self):
        name = "results/mm_pnl_12302019.md"
        text = (self.root / name).read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| GLFT Base | +"))
        self.edit(name, row + "\n", "")
        code, output = self.run_table()
        self.assertEqual(code, 1)
        self.assertIn("results_table: FAIL results/mm_pnl_12302019.md: AMD's tables do not have "
                      "one row a run", output)

    def test_no_stray_markup_in_generated_cells(self):
        # Every target row has its table's cells, no more: a stray | in a cell adds one.
        _, output = self.run_table()
        header = None
        for line in output.splitlines():
            if not line.startswith("|"):
                header = None
                continue
            header = header or line
            line = line.removesuffix(" " + results_table.NOT_MEASURED_MARK)
            if line.startswith("| T-"):
                self.assertEqual(len(re.findall(r" \| ", line)),
                                 len(re.findall(r" \| ", header)), line)


    # The README's headline

    def headline(self):
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        lines = output.split("README.md:\n", 1)[1].split("RESULTS.md:\n", 1)[0].splitlines()
        return [line for line in lines if re.match(r"\| .* \((T-[A-Z0-9]+-\d+)\) \|", line)]

    def test_the_headline_has_its_targets_in_order_each_from_its_file(self):
        rows = self.headline()
        self.assertEqual([re.search(r"\((T-[A-Z0-9]+-\d+)\) \|", row)[1] for row in rows],
                         [target for target, *_ in results_table.HEADLINE])
        oracle, alloc, book, design, backtest = rows
        # Each first cell is what the row measures, then its target.
        # Not "after every message": what is compared after each message is what it can change.
        # The second book said for what it is, not as a third party's.
        self.assertTrue(oracle.startswith("| Agreement with a second, simple book that shares no "
                                          "code with the fast one, over whole sessions "
                                          "(T-ORACLE-2) | "), oracle)
        # The bar whole: its sessions and its floor of messages, as BENCHMARKS.md gives it.
        self.assertIn("| 0 divergences over 10 full sessions and at least 3,037,078,470 messages "
                      "compared | 0 divergences in 3,081,392,329 "
                      "messages over 10 sessions | Apple M4 Max | met | "
                      "[results/oracle_sessions.md]", oracle)
        # The control's count says why it is there: the counter does see allocations.
        self.assertIn("| 0 allocations after warm-up in 268,744,780 messages; the same in all four "
                      "designs; the counter sees 324,511,069 in the second, simple book, so it "
                      "does catch allocations | Apple M4 Max | met |", alloc)
        # The gap in words, so that it cannot be read as a factor; the host by its core's name.
        self.assertIn("| ≥ 16.4 M msg/s (Ryzen 7 9700X) | 5.15 M msg/s; `paged-flat`, day in "
                      "memory, code of 4 November 2026, changed since | Zen 1 host | "
                      "**missed**: 11.25 M msg/s short |", book)
        # Each gap is named as the ratio's shortfall, and an aged heap is said in words.
        self.assertIn("| ≥ 4.0× the map book's throughput, same run (a ratio on one host) | 2.54× "
                      "a `std::map` book on a fresh heap; 2.81× one on an aged heap (fragmented "
                      "first, then churned before each add); `paged-flat`, day in memory, "
                      "code of 4 November 2026, changed since | Zen 1 host | **missed**: "
                      "the ratio 1.46 short of the bar on a fresh heap, 1.19 short on an aged "
                      "one |", design)
        # An engine event is said, beside the messages/s that is not the bar's unit.
        self.assertTrue(backtest.startswith(
            "| The backtester replaying a whole day, quoting, with its queue model; an engine "
            "event is a message, or a delivery, arrival, report or wake it causes (T-BT-1) | "),
            backtest)
        # Its bar says what it is, as BENCHMARKS.md does: not a top-tier figure.
        self.assertIn("| ≥ 2.00 M engine events/s (a small unreviewed repo on a synthetic feed) | "
                      "4.68 M engine events/s (4.57 M messages/s) | Zen 1 host | met |", backtest)
        self.edit("BENCHMARKS.md", "- **Comparability:** a small unreviewed repo on a synthetic "
                  "feed,", "- **Comparability:** a repo on a synthetic feed,")
        self.assertIn("| ≥ 2.00 M engine events/s (a repo on a synthetic feed) |",
                      self.headline()[4])
        self.edit("BENCHMARKS.md", "- **Comparability:** a repo on a synthetic feed,",
                  "- **Comparablity:** a repo on a synthetic feed,")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("no comparability line for T-BT-1", output)
        for row in rows:
            self.assertNotIn("map-fresh", row)
            self.assertNotIn("core 4", row)
            self.assertNotRegex(row, r"by \d+(?:\.\d+)?×")

    def test_t_bt_1_is_compared_in_events_a_second_the_unit_of_its_bar(self):
        # The backtest table reads the Summary's Engine events/s median.
        self.edit(HEADLINE_BACKTEST, "| Engine events/s | 4,677,511 |",
                  "| Engine events/s | 4,677,512 |")
        code, output = self.run_table()
        self.assertIn("| ≥ 2.00 M engine events/s | 4,677,512 engine events/s | 0.98% | "
                      "4,570,542 messages/s | met |", output)
        self.edit(HEADLINE_BACKTEST, "| Engine events/s | 4,677,512 |",
                  "| Engine events/s | 4,677,511 |")
        # A file whose bar is not BENCHMARKS.md's is refused.
        self.edit("BENCHMARKS.md", "- **Target:** ≥ 2.0 M events/s on one thread",
                  "- **Target:** ≥ 2.5 M events/s on one thread")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {HEADLINE_BACKTEST}: T-BT-1's bar is '≥ 2.00 M "
                      "engine events/s', and BENCHMARKS.md's is ≥ 2.50 M engine events/s", output)
        # A bar whose unit in BENCHMARKS.md is not the one compared is refused.
        self.edit("BENCHMARKS.md", "- **Target:** ≥ 2.5 M events/s on one thread",
                  "- **Target:** ≥ 2.0 M messages/s on one thread")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL BENCHMARKS.md: T-BT-1's bar is in messages/s, and this "
                      "script compares it in engine events/s", output)

    def test_a_second_thread_pinned_elsewhere_is_named_as_such(self):
        code, output = self.run_table()
        self.assertIn("| T-SPSC-3 | pipelined time / single-threaded time | 12302019 | debian | "
                      "pinned to cores 4 and 6 |", tables_of(output))
        self.edit("results/spsc_pipeline_debian_12302019.md",
                  "- peer_pinning: pinned to core 6:", "- peer_pinning: not pinned:")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        self.assertIn("| T-SPSC-3 | pipelined time / single-threaded time | 12302019 | debian | "
                      "pinned to core 4; the second thread not pinned |", tables_of(output))

    def test_a_headline_row_typed_over_fails(self):
        self.edit("README.md", "| 5.15 M msg/s; `paged-flat`", "| 16.5 M msg/s; `paged-flat`")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"results_table: FAIL README\.md:\d+: differs from a fresh run")
        self.assertIn("results_table: ok, RESULTS.md", output)

    def test_a_headline_value_follows_its_file(self):
        self.edit(HEADLINE_BOOK, "| rate 5.15 M msg/s | missed: rate by 11.25 M msg/s |",
                  "| rate 5.16 M msg/s | missed: rate by 11.24 M msg/s |")
        self.assertIn("| 5.16 M msg/s; `paged-flat`", self.headline()[2])
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"results_table: FAIL README\.md:\d+: differs from a fresh run")

    def test_a_stale_results_page_fails_and_both_pages_are_checked(self):
        self.edit("results/backtest_shadow_debian_12302019.md",
                  "| Replay rate, messages/s | 3,509,307 |", "| Replay rate, messages/s | 3,509,308 |")
        self.edit("README.md", "| 5.15 M msg/s; `paged-flat`", "| 16.5 M msg/s; `paged-flat`")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"results_table: FAIL RESULTS\.md:\d+: differs from a fresh run")
        self.assertRegex(output, r"results_table: FAIL README\.md:\d+: differs from a fresh run")

    def test_a_missing_results_page_fails(self):
        (self.root / "RESULTS.md").unlink()
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL RESULTS.md: the page is not there", output)

    def test_a_missing_headline_marker_fails(self):
        self.edit("README.md", results_table.HEAD_END + "\n", "")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL README.md: the two marker lines", output)

    def test_a_headline_with_no_missed_target_is_refused(self):
        text = (self.root / HEADLINE_BOOK).read_text(encoding="utf-8")
        text = text.replace("| missed: rate by 11.25 M msg/s |", "| met |")
        text = text.replace("| missed: over map-fresh by 1.46×, over map-aged by 1.19× |",
                            "| met |")
        (self.root / HEADLINE_BOOK).write_text(text, encoding="utf-8")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL the headline shows no missed target", output)

    def test_a_headline_row_with_no_verdict_is_refused(self):
        self.edit(HEADLINE_BACKTEST, "(4.57 M messages/s) | met |",
                  "(4.57 M messages/s) | host differs: a macOS figure |")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {HEADLINE_BACKTEST}: T-BT-1's verdict is 'host "
                      "differs', neither met nor missed", output)

    def test_a_headline_file_that_is_gone_is_refused(self):
        (self.root / HEADLINE_BACKTEST).unlink()
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {HEADLINE_BACKTEST}: the headline's T-BT-1 row names "
                      "it, and it is not there", output)

    def test_a_headline_target_missing_from_its_targets_table_is_refused(self):
        self.edit(HEADLINE_BACKTEST, "| T-BT-1 | ≥ 2.00 M", "| T-BT-9 | ≥ 2.00 M")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn("T-BT-9 is not a backtest target this script knows the unit of", output)

    def test_an_arm_that_allocated_misses_the_alloc_headline(self):
        self.edit(ORACLE, "| `paged_flat` | PASS | PASS | FAIL, 18,958 crossed and 1,018 locked | "
                          "PASS | PASS |",
                  "| `paged_flat` | PASS | PASS | FAIL, 18,958 crossed and 1,018 locked | "
                  "PASS | FAIL |")
        alloc = self.headline()[1]
        self.assertIn("the arms disagree: paged_flat FAIL", alloc)
        self.assertIn("| **missed** |", alloc)

    def test_the_headline_is_four_or_five_rows(self):
        for chosen in (results_table.HEADLINE[:3],
                       results_table.HEADLINE + results_table.HEADLINE[:1]):
            with self.assertRaisesRegex(results_table.TableError, "rows, not 4 to 5"):
                results_table.headline(self.root, chosen)
        self.assertEqual(len(results_table.headline(self.root, results_table.HEADLINE[:4], ())), 6)

    def unjudged(self):
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        lines = output.split("README.md:\n", 1)[1].split("RESULTS.md:\n", 1)[0].splitlines()
        return [line for line in lines if line.startswith("On the Apple M4 Max")]

    def test_the_mac_figure_stands_under_the_table_with_no_verdict(self):
        self.assertEqual(self.unjudged(), [
            "On the Apple M4 Max, the same full-depth rebuild (T-BOOK-1) ran at 21.87 M msg/s, the "
            "median of three repetitions, not pinned and with no load sampler beside it, "
            "code of 3 November 2026, changed since "
            f"([{UNJUDGED_BOOK}]({UNJUDGED_BOOK})). It has no verdict, since its bar, ≥ 16.4 M "
            "msg/s, was set on a Ryzen 7 9700X under x86 Linux."])
        # A run under the sampler rule carries no such words.
        self.edit(UNJUDGED_BOOK, f"- sampler: {results_table.check_results.SAMPLER_BEFORE_RULE}\n", "")
        code, output = self.run_table()
        self.assertNotIn("no load sampler", output[output.index("README.md:\n"):])
        self.assertFalse(any("21.87" in row for row in self.headline()))

    def test_a_book_run_of_later_code_is_not_called_changed_since(self):
        self.assertEqual(sum("changed since" in row for row in self.headline()), 2)
        self.edit(HEADLINE_BOOK, "- commit: e0f9bb8101a2", "- commit: 1234567890ab")
        self.assertFalse(any("changed since" in row for row in self.headline()))

    def test_the_mac_figure_follows_its_file(self):
        self.edit(UNJUDGED_BOOK, "| rate 21.87 M msg/s | host differs",
                  "| rate 21.88 M msg/s | host differs")
        self.assertIn("ran at 21.88 M msg/s, the median", self.unjudged()[0])
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"results_table: FAIL README\.md:\d+: differs from a fresh run")

    def test_an_unjudged_figure_with_a_verdict_is_refused(self):
        text = (self.root / UNJUDGED_BOOK).read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| T-BOOK-1 |"))
        self.edit(UNJUDGED_BOOK, row, row[:row.index("| host differs")] + "| met |")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {UNJUDGED_BOOK}: T-BOOK-1's verdict is 'met', not "
                      "host differs", output)

    def test_an_unjudged_figure_from_debian_is_refused(self):
        self.edit(UNJUDGED_BOOK, "- host: macOS (M4 Max)\n", "- host: debian\n")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {UNJUDGED_BOOK}: its host is debian", output)


    def test_a_parse_file_gets_a_row_for_each_pass(self):
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        results_page = tables_of(output)
        rows = [line for line in results_page.splitlines()
                if f"]({PARSE})" in line and line.startswith("| ")]
        self.assertEqual([row.split(" | ")[0] for row in rows],
                         ["| T-PARSE-1", "| T-PARSE-2", "| T-PARSE-3"], output)
        self.assertEqual(rows[0], "| T-PARSE-1 | the framing walk | 12302019 | debian | pinned to "
                         "core 4 | 298,983,253 | 295,511,473 | 305,215,684 | 0.95% | 9.180 | ≥ 709 "
                         "M msg/s and 21.8 GB/s | **missed**: 410.02 M msg/s and 12.62 GB/s under "
                         f"the bar | `6d53ed4cf1e2` | [{PARSE}]({PARSE}) |")
        # T-PARSE-3's bar is another day's: no verdict word, what was seen, and where the bar's
        # day is judged once it has a file, or that it was not measured before.
        if self.bar_day_verdict() is not None:
            self.assertIn("| ≥ 93.9 M msg/s and 2.89 GB/s, on 10302019 | above the bar on "
                          "12302019, a day other than the bar's; judged on 10302019, in "
                          "results/parse_rate_debian_10302019.md |", rows[2])
        self.unpublish_bar_day()
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        rows = [line for line in tables_of(output).splitlines()
                if f"]({PARSE})" in line and line.startswith("| ")]
        self.assertIn("| ≥ 93.9 M msg/s and 2.89 GB/s, on 10302019 | above the bar on 12302019, "
                      "a day other than the bar's; not measured on 10302019 |", rows[2])
        self.edit(PARSE, "| T-PARSE-2, itch-book's decode of its ten types, GB/s |", "| x |")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {PARSE}", output)

    def test_a_parse_verdict_no_row_took_up_is_refused(self):
        self.edit(PARSE, "| T-PARSE-3 | ≥ 93.9 M", "| T-PARSE-9 | ≥ 93.9 M")
        code, output = self.run_table()
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {PARSE}", output)


class MissedTargets(unittest.TestCase):
    """WRITEUP.md's table of every target missed or not measured."""

    setUp = ResultsTable.setUp
    run_table = ResultsTable.run_table
    edit = ResultsTable.edit
    unpublish_bar_day = ResultsTable.unpublish_bar_day
    bar_day_verdict = ResultsTable.bar_day_verdict

    def missed(self):
        """RESULTS.md's table of every target missed or not measured, each row in full."""
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        block = output.split("RESULTS.md:\n")[3].split("WRITEUP.md:\n", 1)[0]
        return block[block.index("| Target |"):]

    def short(self):
        """WRITEUP.md's table: one short line a target."""
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        return output.split("WRITEUP.md:\n", 1)[1]

    def add_bar_day(self, verdict):
        """A parse-rate file of T-PARSE-3's bar's day, 10302019, made from 12302019's: its own
        day in its name and title, T-PARSE-1 and -2 judged on 12302019, T-PARSE-3 given verdict.
        Not a result: a test's copy, so that both states of the pages are held before the run."""
        text = (self.root / PARSE).read_text(encoding="utf-8").replace("12302019", "10302019")
        rows = {
            "T-PARSE-1": "| T-PARSE-1 | ≥ 709 M msg/s and 21.8 GB/s, on 12302019 | 298.98 M msg/s, "
                         "9.180 GB/s, the median | under the bar on 10302019 by 410.02 M msg/s, a "
                         "day other than the bar's; judged on 12302019 |",
            "T-PARSE-2": "| T-PARSE-2 | ≥ 199 M msg/s and 6.1 GB/s, on 12302019 | 140.97 M msg/s, "
                         "4.328 GB/s, the median | under the bar on 10302019 by 58.03 M msg/s, a day "
                         "other than the bar's; judged on 12302019 |",
            "T-PARSE-3": "| T-PARSE-3 | ≥ 93.9 M msg/s and 2.89 GB/s, on 10302019 | 117.74 M msg/s, "
                         f"3.615 GB/s, the median | {verdict} |"}
        lines = [rows.get(line.split(" | ")[0][2:], line) if line.startswith("| T-PARSE-") and
                 line.count(" | ") == 3 else line for line in text.splitlines()]
        # Its input condition is the bench's own copy, as the driver's header line says.
        at = next(index for index, line in enumerate(lines) if line.startswith("- "))
        lines.insert(at, "- input_condition: the bench's own copy: every page of the copy "
                     "bench_parse reads the day into, found in memory before and after each timed "
                     "pass, in every process; the file's pages in the page cache recorded, not "
                     "required")
        (self.root / "results" / results_table.PARSE_BAR_DAY).write_text(
            "\n".join(lines) + "\n", encoding="utf-8")

    def test_t_parse_3_says_its_bar_day_is_not_measured_until_it_has_a_file(self):
        # Rule: until 10302019 has a file, its row and RESULTS.md's line say the day is not
        # measured and a run is registered; then they follow the file, met or missed. On the
        # real tree, whichever state it is in, no generated line says an unmeasured day that has
        # a file; the rest is held from the state before the file, then with test files.
        self.assertEqual(self.unrun_words(), [])
        # The other day's row says where the bar's day is judged: with that file gone, or there
        # with no verdict for T-PARSE-3, the row is refused, not shown naming a file that does
        # not judge it.
        bar_day = self.root / "results" / results_table.PARSE_BAR_DAY
        text = bar_day.read_text(encoding="utf-8")
        bar_day.unlink()
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL results/{results_table.PARSE_BAR_DAY}: T-PARSE-3's row "
                      "of 12302019 says it is judged there, and the file is not there\n", output)
        bar_day.write_text(text.replace("the median | met |", "the median | above the bar |"),
                           encoding="utf-8")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL results/{results_table.PARSE_BAR_DAY}: T-PARSE-3's row "
                      "of 12302019 says it is judged there, and the file gives it 'above the "
                      "bar'\n", output)
        self.setUp()
        self.unpublish_bar_day()
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        # The day is named wherever "that day" could be read as the day measured (r18-13).
        self.assertIn("\n\nT-PARSE-3's bar is set on 10302019. It has not been measured on "
                      "10302019 yet; the prediction for that run is committed", output)
        self.assertIn("above its bar of 93.9 M msg/s, set on 10302019. It has not been measured "
                      "on 10302019 yet; the prediction for that run is committed. [file](results/"
                      "parse_rate_debian_12302019.md)", self.short())
        self.assertNotIn("that day", self.short())
        self.assertIn("; not measured on 10302019 |", tables_of(output))
        self.assertIn("No parse rate was timed on the Mac: the three bars are set on x86 Linux",
                      tables_of(output))
        self.assertIn("One input condition is used. On [results/parse_rate_debian_12302019.md]("
                      "results/parse_rate_debian_12302019.md) the machine check found every page of "
                      "the file in the page cache before the first process ran. The bench's own copy "
                      "of the day is the input condition the prediction for 10302019 commits, and "
                      "no run has used it yet.", tables_of(output))
        self.assertEqual(self.unrun_words(), [])
        self.add_bar_day("missed: 1.00 M msg/s under the bar")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        self.assertNotIn("not been measured on 10302019", output)
        self.assertIn("T-PARSE-3 is judged on its bar's own day, 10302019, in [results/"
                      "parse_rate_debian_10302019.md]", output)
        self.assertNotIn("; not measured on 10302019 |", tables_of(output))
        self.assertIn("Two input conditions are used. On [results/parse_rate_debian_10302019.md]("
                      "results/parse_rate_debian_10302019.md) the condition is the bench's own copy "
                      "of the day: every page of it found in memory before and after each timed "
                      "pass", tables_of(output))
        self.assertIn("On [results/parse_rate_debian_12302019.md](results/parse_rate_debian_"
                      "12302019.md) the machine check found every page of the file in the page "
                      "cache", tables_of(output))
        self.assertNotIn("no run has used it yet", output)
        self.assertIn("; judged on 10302019, in results/parse_rate_debian_10302019.md |",
                      tables_of(output))
        self.assertIn("vs 93.9 M msg/s, 1.00 M msg/s short. "
                      "[file](results/parse_rate_debian_10302019.md)", self.short())
        # Once the day has a file, no generated line says it is not measured (r18-16).
        self.assertEqual(self.unrun_words(), [])
        self.assertRegex(output, r"\| T-PARSE-3 \| [^|]* \| \*\*missed\*\* \| debian: 1 missed, ")
        self.add_bar_day("met")
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        self.assertNotIn("(T-PARSE-3)", self.short())
        self.assertNotIn("| T-PARSE-3 |", self.missed())
        self.assertRegex(output, r"\| T-PARSE-3 \| [^|]* \| met \| debian: 1 met, ")
        self.assertEqual(self.unrun_words(), [])
        code, output = self.run_table("--write")
        self.assertEqual(code, 0, output)
        code, output = self.run_table("--check")
        self.assertEqual(code, 0, output)

    def unrun_words(self):
        """The generated sentences and rows that say T-PARSE-3's bar day is not measured, as
        gates.py's parse3-bar-day reads them, when that day has a file; [] when it has none."""
        if not (self.root / "results" / results_table.PARSE_BAR_DAY).is_file():
            return []
        code, output = self.run_table()
        self.assertEqual(code, 0, output)
        return [unit for _, unit in gates.units_of(output)
                if gates.PARSE3_UNRUN.search(unit) and gates.PARSE3_NAMED.search(unit)]

    def test_the_writeup_table_has_one_short_line_a_target(self):
        table = self.short()
        rows = [line for line in table.splitlines() if line.startswith("- **")]
        targets = [re.match(r"- \*\*(T-[A-Z0-9]+-\d+), ", row)[1] for row in rows]
        self.assertEqual(len(targets), len(set(targets)), targets)
        full = {line.split(" | ")[0][2:].split(",")[0] for line in self.missed().splitlines()
                if line.startswith("| T-")}
        self.assertEqual(set(targets), full)
        # One figure against its bar, the gap in words, from the row that decides the verdict or
        # the worst, and how many more rows RESULTS.md has.
        self.assertIn("- **T-LAT-3, the budget Nasdaq's peak rate sets, on any host:** At p99.9 a "
                      "message takes 1,472.00 ns vs 750 ns, 722.00 ns over. [file](", table)
        self.assertIn("- **T-SPSC-1, the ring's round trip vs boost, moodycamel and "
                      "rigtorp:** This ring's round trip over moodycamel's is measured at "
                      "1.35× vs a bar of at most 1.00×; two more in RESULTS.md.", table)
        # A latency line gives the quantile missed by the most nanoseconds, not the first.
        self.assertIn("- **T-LAT-1, each operation's latency, vs itch-book:** At p99.9 a replace "
                      "takes 2,734.28 ns vs 945 ns, 1,789.28 ns over; eleven more in RESULTS.md.",
                      table)
        self.assertIn("At p99.9 a message takes 1,472.00 ns vs 874 ns, 598.00 ns over; two more",
                      table)
        self.assertNotRegex(table, r"At p50 ")
        # T-DESIGN-1's why: each book's counters, cited to its own file, and the cause inferred.
        self.assertIn("the map book's counter pass: 2272.754 cycles and 5.287 DRAM fills a "
                      "message ([file](results/bench_book_map-fresh_ram_debian_12302019.md)); the "
                      "fast book's: 1141.088 cycles and 1.972 fills ([file](results/bench_book_"
                      "paged-flat_ram_debian_12302019.md)); the gap as DRAM waits is inferred.",
                      table)
        self.assertNotIn("is DRAM misses", table)
        missed = self.missed()
        self.assertIn("the fast book 1141.088, 581.789 and 1.972; inferred, not measured: most of "
                      "the map book's extra cycles are waits on DRAM;", missed)
        # T-BOOK-1's why gives the linked pair's exception; T-BOOK-2's run with counters has none.
        self.assertIn("except between the two linked-level arms: `paged-linked` makes fewer fills "
                      "than `hash-linked` and is no faster;", missed)
        self.assertNotIn("its speed follows its DRAM fills", missed)
        # T-BOOK-2's why links each of the four arms' files of the run with counters.
        self.assertIn("in the run of the same four arms with counters ([results/bench_book_"
                      "paged-flat_mapped_top_counters_debian_12302019.md](results/bench_book_"
                      "paged-flat_mapped_top_counters_debian_12302019.md), ", missed)
        for arm in ("hash-flat", "paged-linked", "hash-linked"):
            self.assertIn(f"(results/bench_book_{arm}_mapped_top_counters_debian_12302019.md)",
                          missed)
        self.assertIn("), every fast arm runs about the same instructions a message, and from the "
                      "fastest arm to the slowest, speed falls as DRAM fills rise; not "
                      "established:", missed)
        self.assertIn("gives the deciding row, or the worst: for latency, the largest gap in ns.",
                      table)
        self.assertIn("- **T-TRADE-3, each symbol's continuous volume vs SEC MIDAS:** On the "
                      "M4 Max, 38 violations on 30 May 2019, none allowed; three more in "
                      "RESULTS.md;", table)
        self.assertIn("- **T-DESIGN-1, speed over a `std::map` book in the same run:** Measured at "
                      "2.54× the speed of a `std::map` book on a fresh heap vs 4.0×: missed, "
                      "1.46 below it;", table)
        # T-SPSC-2 names its row's technique; old orders take most DRAM fills, said once.
        self.assertIn("Caching the indices, with `%` wrapping, is measured at 0.89× vs a "
                      "bar of at least 3.90×", table)
        self.assertIn(results_table.MISS_OPENING, table)
        self.assertEqual(table.count("host's share"), 1)
        self.assertIn("In the book's runs, messages naming an order a second old or more make "
                      "most DRAM fills.", table)
        # r18-30: the oracle file counts crosses in normal trading too, each inside a reopening
        # window, so the why says both.
        self.assertIn("every cross is the feed's, outside normal trading or inside a reopening "
                      "window.", table)
        # T-PERF-1 says what its figure is over: book messages, not every message.
        self.assertIn("per book message (one that can change a book), vs carteret on a Zen "
                      "3:** 2.002 per book message vs at most 0.623, 1.379 over.", table)
        self.assertIn("branch misses per message, vs Market-Core, an open-source project:** "
                      "2.102 per message vs at most 2.04, 0.062 over.", table)
        for line in table.splitlines():
            self.assertLessEqual(line.count("not established"), 1, line)
        for word in ("…", "...", "UNCONFIRMED", "raw", "r0843", "rate by", "withdrawn or stopped",
                     "Zen 1;", "| ", "P-0", "that day"):
            self.assertNotIn(word, table)
        # The wording a reader of the page asked for: a figure beside its bar or a source
        # compared with takes "vs", and a rate by its unit "per"; "a message takes" stays.
        self.assertNotRegex(table, r"\bagainst\b")
        self.assertNotRegex(table, r"(?<![\w.])\d[\d.,]* a (?:book )?message\b")
        block = table.split("WRITEUP.md:", 1)[0].rsplit("<!--", 1)[0]
        self.assertLessEqual(len(block.split()), gates.MISSED_LIST_WORDS)
        self.assertIn("(RESULTS.md#every-target-missed-or-not-measured)", table)
        self.edit("WRITEUP.md", "over moodycamel's is measured at 1.35×", "over moodycamel's is "
                  "measured at 1.34×")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"results_table: FAIL WRITEUP\.md:\d+: differs from a fresh run")

    def test_each_ring_line_is_held_by_the_number_gate_in_its_words(self):
        # A ring line's figures stood in the gate's reading by the word "against", which the
        # results file's verdict cell shares; "vs" is in none, so each is held by "measured"
        # and "bar" instead, whichever comparison of T-SPSC-1 or T-SPSC-2 is the worst.
        rows = [row for row in results_table.missed_rows(self.root)
                if row[0].startswith(("T-SPSC-1,", "T-SPSC-2,"))]
        self.assertEqual(len(rows), 7, rows)
        for row in rows:
            sentence = results_table.ring_line([row])[0]
            bare = sentence.replace(" is measured at ", " is ").replace(" vs a bar of ", " vs ")
            for said, code in ((sentence, 0), (bare, 1)):
                with self.subTest(row=row[0], said=said):
                    page = f"- {said[0].upper()}{said[1:]}. [file]({row[7].split('](')[1]}\n"
                    (self.root / "WRITEUP.md").write_text(page, encoding="utf-8")
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        got = gate_numbers.main(["--root", str(self.root), "--page", "WRITEUP.md"])
                    self.assertEqual(got, code, out.getvalue())

    def test_the_writeup_table_has_every_miss_each_from_its_file(self):
        table = self.missed()
        self.assertIn("| T-SPSC-1, project rtt / rigtorp rtt | ≤ 1.00× | 1.16× | 1.16× against "
                      "≤ 1.00× | debian |", table)
        for line in table.splitlines()[2:]:
            if line.startswith("|"):
                self.assertTrue(line.endswith(results_table.NOT_MEASURED_MARK)
                                or "](results/" in line.split(" | ")[-1], line)
        self.assertIn("| T-BOOK-4 |", table)
        self.assertIn("3 runs logged under P-0502, none published: 2 withdrawn, 1 stopped or "
                      "refused", table)

    def test_a_failing_trade_check_gives_its_size_from_its_file(self):
        table = self.missed()
        self.assertIn("| T-TRADE-3, 03272019 | exact, with no tolerance | 2 violations | shares, "
                      "the feed's against MIDAS: PLAB 72996 against 72896 | macOS |", table)
        self.assertIn("| T-TRADE-5, 03272019 | exact, with no tolerance | 2 violations | each "
                      "`E`'s price against the best, as ITCH prints prices: RBZ at 216400 with "
                      "the best at 180500; RBZ at 270000 with the best at 290500 | macOS |", table)
        self.assertNotIn("any violation fails", table)
        # A violation the file counts and does not print leaves the gap unknown: refused.
        self.edit("results/trades_03272019.md", "- check t3_trade_shares (T-TRADE-3): 1 violations",
                  "- check t3_trade_shares (T-TRADE-3): 2 violations")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("results/trades_03272019.md: T-TRADE-3 prints 1 violations in full and "
                      "counts 2, so its gap cannot be given whole", output)

    def test_a_full_row_typed_over_fails(self):
        self.edit("RESULTS.md", "| T-SPSC-1, project rtt / rigtorp rtt | ≤ 1.00× | 1.16× |",
                  "| T-SPSC-1, project rtt / rigtorp rtt | ≤ 1.00× | 1.17× |")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"results_table: FAIL RESULTS\.md:\d+: differs from a fresh run")

    def test_a_missed_row_whose_file_calls_it_met_is_refused(self):
        self.edit("results/spsc_queues_debian_12302019.md",
                  "| missed: 1.16× against ≤ 1.00× |", "| met |")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("T-SPSC-1 is 'met', not missed, and WRITEUP.md's table names it as a miss",
                      output)

    def test_a_benchmark_target_with_no_row_or_account_is_refused(self):
        with open(self.root / "BENCHMARKS.md", "a", encoding="utf-8") as benchmarks:
            benchmarks.write("\n### T-NEW-1: a target no row names\n\n- **Target:** none.\n")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("BENCHMARKS.md: ['T-NEW-1'] in no row or account", output)

    def test_a_not_measured_target_with_a_published_run_is_refused(self):
        with open(self.root / "results" / "run_log.md", "a", encoding="utf-8") as log:
            log.write("| P-0502-20991231T000000Z | P-0502 | 000000000000 (clean) | Darwin | "
                      "published: a run planted by the test |\n")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("P-0502 has a published run or none, and WRITEUP.md's table says T-BOOK-4 "
                      "was never measured", output)

    def test_the_parse_targets_are_measured_rows_from_their_file(self):
        # T-PARSE-1 and T-PARSE-2 are judged on 12302019, so their rows read the same whether
        # T-PARSE-3's bar's day has its file or not; with it, T-PARSE-3 is in the table only if
        # that file misses it.
        parse_rows = ("| T-PARSE-1 | ≥ 709 M msg/s and 21.8 GB/s | 298.98 M msg/s, 9.180 GB/s, "
                      "the median | 410.02 M msg/s and 12.62 GB/s under the bar | debian |",
                      "| T-PARSE-2 | ≥ 199 M msg/s and 6.1 GB/s | 140.97 M msg/s, 4.328 GB/s, "
                      "the median | 58.03 M msg/s and 1.77 GB/s under the bar | debian |")
        word = self.bar_day_verdict()
        if word is not None:
            table = self.missed()
            self.assertEqual("| T-PARSE-3 |" in table, word != "met", word)
            for row in parse_rows:
                self.assertIn(row, table)
        self.unpublish_bar_day()
        table = self.missed()
        for row in parse_rows:
            self.assertIn(row, table)
        self.assertIn("| T-PARSE-3 | ≥ 93.9 M msg/s and 2.89 GB/s, on 10302019 | 117.74 M msg/s, "
                      "3.615 GB/s, the median, on 12302019 | above the bar on 12302019, a day other "
                      "than the bar's; not measured on 10302019 | debian |", table)
        for line in table.splitlines():
            if line.startswith("| T-PARSE-"):
                self.assertFalse(line.endswith(results_table.NOT_MEASURED_MARK), line)
                self.assertIn(f"]({PARSE}) |", line)

    def test_a_parse_target_on_another_day_with_a_bare_met_is_refused(self):
        self.edit(PARSE, "| above the bar on 12302019, a day other than the bar's; "
                  f"{PARSE3_JUDGED} |", "| met |")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn(f"{PARSE}: T-PARSE-3's bar is set on 10302019, and the file, of 12302019, "
                      "gives it 'met': another day's bar is not met or missed", output)

    def test_a_parse_row_judged_on_a_day_not_its_bar_days_is_refused(self):
        # The day the row says its bar is judged on must be its bar's day and the named file's,
        # refused when the tables are made, not only by --check's comparison with the pages.
        for day, name in (("11302019", "parse_rate_debian_10302019.md"),
                          ("10302019", "parse_rate_debian_12302019.md"),
                          ("12302019", "parse_rate_debian_12302019.md")):
            with self.subTest(day=day, name=name):
                self.setUp()
                self.edit(PARSE, f"; {PARSE3_JUDGED} |", f"; judged on {day}, in results/{name} |")
                code, output = self.run_table()
                self.assertEqual(code, 1, output)
                self.assertIn(f"results_table: FAIL results/{name}: T-PARSE-3's row of 12302019 "
                              f"says it is judged on {day} there, and its bar is '≥ 93.9 M msg/s "
                              "and 2.89 GB/s, on 10302019'\n", output)

    def test_a_verdict_word_for_another_days_bar_is_refused(self):
        words = f"above the bar on 12302019, a day other than the bar's; {PARSE3_JUDGED}"
        for given in ("met", "met; measured on 12302019, not the bar's 10302019, which is not on "
                      "this host: the two days are compared under Caveats",
                      "missed: 21.67 M msg/s and 0.67 GB/s under the bar; measured on 12302019, "
                      "not the bar's 10302019", "above the bar"):
            with self.subTest(given=given):
                self.setUp()
                self.edit(PARSE, f"| {words} |", f"| {given} |")
                code, output = self.run_table("--check")
                self.assertEqual(code, 1, output)
                self.assertIn(f"{PARSE}: T-PARSE-3's bar is set on 10302019, and the file, of "
                              f"12302019, gives it {given!r}: another day's bar is not met or "
                              "missed", output)

    def test_a_parse_target_whose_bar_names_no_other_day_is_refused(self):
        # In both states of the bar's day: with its file, and as before it.
        for unpublished in (False, True):
            with self.subTest(unpublished=unpublished):
                self.setUp()
                if unpublished:
                    self.unpublish_bar_day()
                self.edit(PARSE, "| ≥ 93.9 M msg/s and 2.89 GB/s, on 10302019 |",
                          "| ≥ 93.9 M msg/s and 2.89 GB/s |")
                code, output = self.run_table("--check")
                self.assertEqual(code, 1, output)
                self.assertIn(f"results_table: FAIL {PARSE}: T-PARSE-3's bar is '≥ 93.9 M msg/s "
                              "and 2.89 GB/s', not one set on another day than 12302019, though "
                              "the file says its figure is on a day other than the bar's\n",
                              output)

    def test_an_other_day_row_whose_bar_names_no_day_is_refused(self):
        # r22-1: before its bar's day has a file, T-PARSE-3's row in the table is the other
        # day's; a bar that names no day, with a verdict that does not say another day's either,
        # gets past parse_rows and is refused by other_day_row.
        self.unpublish_bar_day()
        self.edit(PARSE, "| ≥ 93.9 M msg/s and 2.89 GB/s, on 10302019 | 117.74 M msg/s, 3.615 GB/s, "
                  "the median | above the bar on 12302019, a day other than the bar's; not "
                  "measured on 10302019 |", "| ≥ 93.9 M msg/s and 2.89 GB/s | 117.74 M msg/s, "
                  "3.615 GB/s, the median | above the bar on 12302019 |")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn(f"results_table: FAIL {PARSE}: T-PARSE-3's bar is '≥ 93.9 M msg/s and 2.89 "
                      "GB/s', not one set on another day than 12302019, and WRITEUP.md's table "
                      "shows it so\n", output)

    def test_a_parse_miss_whose_file_calls_it_met_is_refused(self):
        self.edit(PARSE, "| missed: 58.03 M msg/s and 1.77 GB/s under the bar |", "| met |")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("T-PARSE-2 is 'met', not missed", output)

    def test_a_missing_writeup_marker_fails(self):
        self.edit("WRITEUP.md", results_table.MISS_END + "\n", "")
        code, output = self.run_table("--check")
        self.assertEqual(code, 1, output)
        self.assertIn("results_table: FAIL WRITEUP.md: the two marker lines", output)


if __name__ == "__main__":
    unittest.main()
