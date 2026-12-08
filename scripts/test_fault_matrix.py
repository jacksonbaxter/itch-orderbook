#!/usr/bin/env python3
"""Self-test of fault_matrix.py on a throwaway project.

The matrix decides what counts as proof, so its own verdicts need showing to fail.
Each test builds a tiny project: payload.txt, read by check.py, which passes when the
payload says "good". The real CMake path is used with a project that has no compiler
in it, so that a build failure is a real one and the whole file runs in seconds.
"""

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fault_matrix as fm  # noqa: E402
import results_table  # noqa: E402

SCRATCH = fm.REPO_ROOT / "build"
SCRATCH.mkdir(exist_ok=True)

CHECK = """\
import sys
from pathlib import Path
text = Path(__file__).with_name("payload.txt").read_text()
print("payload:", text.strip())
if "hang" in text:
    import time
    time.sleep(60)
if "crash" in text:
    import os
    import signal
    os.kill(os.getpid(), signal.SIGTERM)
if "other" in text:
    print("something else went wrong")
    sys.exit(3)
if "good" not in text:
    print("CHECK FAILED: payload is broken")
    sys.exit(1)
"""

CMAKE = """\
cmake_minimum_required(VERSION 3.28)
project(selftest LANGUAGES NONE)
add_custom_target(payload ALL COMMAND ${CMAKE_COMMAND} -E true)
"""

PRESETS = {
    "version": 6,
    "configurePresets": [{"name": "plain", "generator": "Ninja",
                          "binaryDir": "${sourceDir}/build/${presetName}"}],
    "buildPresets": [{"name": "plain", "configurePreset": "plain"}],
}

# The most characters of a match a Signature seen cell shows, as the page states it in words:
# fault_matrix.SHOWN, which test_the_page_states_its_bound_in_words holds to it.
SHOWN = 400


def path_of(*names):
    """An absolute path from its names: no path a gate refuses is written whole in this file."""
    return "/" + "/".join(names)


def folder_names(root_length, bases):
    """bases, each lengthened by the same run of x's, the fewest that keep every folder's path
    under a root of root_length characters from being SHOWN // 2 or one less long: a folder
    that long, at the start of a match, ends where the first half of its cell ends, or one
    before, so that no other folder can start before that place and none lies across it."""
    half = SHOWN // 2
    for extra in range(2 * len(bases) + 1):
        names = [base + "x" * extra for base in bases]
        if not {root_length + 1 + len(name) for name in names} & {half - 1, half}:
            return names
    raise AssertionError("no lengthening keeps the folders off the cut")


def cut_layout(ends, first, second, marks):
    """A match laid out as (text, placeholder or None) parts: the folder ends at both ends,
    first placed to lie across the place the cell's first half ends, second placed to lie across
    the place its last half begins (across_both_cuts() says whether they do), and every folder
    of marks between, apart by ',' and '=', which no placeholder rule reads as part of a path,
    with enough '=' that the match, its folders replaced, is longer than SHOWN."""
    half = SHOWN // 2
    parts = [ends, (",", None),
             ("=" * max(0, half - len(ends[0]) - 1 - len(first[0]) // 2), None), first,
             (",", None)]
    for mark in marks:
        parts += [mark, (",", None)]
    parts += [("=" * (SHOWN + 50), None), second,
              ("=" * max(0, half - 1 - len(ends[0]) - len(second[0]) // 2), None),
              (",", None), ends]
    return parts


def across_both_cuts(parts):
    """Whether a folder of parts lies across each place the cell is cut: the end of its first
    SHOWN // 2 characters, and the start of its last."""
    half = SHOWN // 2
    spans, start = [], 0
    for text, mark in parts:
        spans.append((start, start + len(text), mark))
        start += len(text)
    return all(any(first < cut < last for first, last, mark in spans if mark)
               for cut in (half, start - half))


TREE = ["CMakeLists.txt", "CMakePresets.json", "check.py", "payload.txt", "input.bin", "notes.txt"]


def good_fault(**changes):
    fault = {
        "id": "good",
        "breaks": "the payload",
        "check": "check.py",
        "mutations": [{"file": "payload.txt", "old": "good", "new": "bad"}],
        "command": ["{python}", "{tree}/check.py"],
        "expect": {"signature": "CHECK FAILED"},
    }
    fault.update(changes)
    return fault


class Matrix(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "faults").mkdir()
        (self.root / "CMakeLists.txt").write_text(CMAKE, encoding="utf-8")
        (self.root / "CMakePresets.json").write_text(json.dumps(PRESETS), encoding="utf-8")
        (self.root / "check.py").write_text(CHECK, encoding="utf-8")
        (self.root / "payload.txt").write_text("good\n", encoding="utf-8")
        (self.root / "input.bin").write_bytes(b"\x00\x01\x02\x03")
        (self.root / "notes.txt").write_text("twin twin\n", encoding="utf-8")
        self.output = ""

    def define(self, *faults, area="demo", tree=None):
        document = {"area": area, "tree": tree or TREE, "faults": list(faults)}
        path = self.root / "faults" / f"{area}.json"
        path.write_text(json.dumps(document), encoding="utf-8")

    def matrix(self, *extra, report=True):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fm.main(["--root", str(self.root), "--faults-dir", str(self.root / "faults"),
                            "--build-root", str(self.root / "work"),
                            *(["--out", str(self.root / "report.md")] if report else []),
                            *extra])
        self.output = out.getvalue() + err.getvalue()
        return code

    def verdict_row(self, fault_id="good"):
        for line in (self.root / "report.md").read_text(encoding="utf-8").splitlines():
            if line.startswith(f"| `{fault_id}`"):
                return line
        self.fail(f"no row for {fault_id}")

    def assert_verdict(self, verdict, fault_id="good"):
        self.assertIn(f"| {verdict} |", self.verdict_row(fault_id))

    def test_without_gits_list_the_run_stops_before_any_copy(self):
        """Where git cannot list its repository-location variables, the run stops with exit 2
        and its message before it makes a folder, copies the tree or starts a command; --list
        needs no git."""
        self.define(good_fault())
        failure = fm.git_env.GitEnvError("git_env: git was not found on PATH (a test)")
        with mock.patch.object(fm.git_env, "local_env_vars", side_effect=failure):
            self.assertEqual(self.matrix(), 2, self.output)
            self.assertIn("fault matrix: git_env: git was not found on PATH (a test)",
                          self.output)
            self.assertNotIn("Traceback", self.output)
            work = self.root / "work"
            self.assertEqual(sorted(work.rglob("*")) if work.exists() else [], [],
                             "the stopped run left something under its build root")
            self.assertEqual(self.matrix("--list"), 0, self.output)

    def test_a_caught_fault_is_detected(self):
        self.define(good_fault())
        self.assertEqual(self.matrix(), 0, self.output)
        self.assert_verdict(fm.DETECTED)
        self.assertIn("1 of 1 detected", (self.root / "report.md").read_text(encoding="utf-8"))

    def test_the_mutant_is_injected_only_into_the_copy(self):
        self.define(good_fault())
        self.matrix()
        self.assertEqual((self.root / "payload.txt").read_text(encoding="utf-8"), "good\n")

    def test_old_text_that_is_absent_is_stale(self):
        self.define(good_fault(mutations=[{"file": "payload.txt", "old": "gone", "new": "x"}]))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.STALE)
        self.assertIn("occurs 0 times", self.output)

    def test_old_text_that_occurs_twice_is_stale(self):
        self.define(good_fault(mutations=[{"file": "notes.txt", "old": "twin", "new": "x"}]))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.STALE)
        self.assertIn("occurs 2 times", self.output)

    def test_a_missing_file_is_stale(self):
        self.define(good_fault(mutations=[{"file": "nope.txt", "old": "a", "new": "b"}]))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.STALE)

    def test_a_stale_fault_fails_the_run_even_when_the_rest_pass(self):
        self.define(good_fault(),
                    good_fault(id="old", mutations=[{"file": "payload.txt", "old": "x", "new": "y"}]))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.DETECTED)
        self.assert_verdict(fm.STALE, "old")

    def test_an_input_mutation_that_changes_nothing_is_stale(self):
        self.define(good_fault(mutations=[],
                               inputs=[{"file": "input.bin", "op": "truncate", "size": 100}]))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.STALE)

    def test_a_fault_for_another_system_is_listed_and_not_run(self):
        # The fault would be undetected if it ran; on another system it is not run.
        self.define(good_fault(),
                    good_fault(id="linux", system="Linux",
                               mutations=[{"file": "notes.txt", "old": "twin twin", "new": "x"}]))
        self.assertEqual(self.matrix("--system", "Darwin"), 0, self.output)
        self.assert_verdict(fm.DETECTED)
        self.assert_verdict(fm.OTHER_HOST, "linux")
        report = (self.root / "report.md").read_text(encoding="utf-8")
        self.assertIn("1 of 1 detected", report)
        self.assertIn("Not run on this host: 1, for Linux only", report)
        self.assertIn("1 for another system not run", self.output)

    def test_a_run_in_which_no_fault_ran_fails(self):
        self.define(good_fault(id="linux", system="Linux"))
        self.assertEqual(self.matrix("--system", "Darwin"), 1, self.output)
        self.assert_verdict(fm.OTHER_HOST, "linux")
        self.assertIn("fault matrix: FAIL no fault ran", self.output)

    def test_a_later_edit_an_earlier_one_disturbed_is_stale(self):
        # Each old text occurs once in the file, but the second is gone once the first is made.
        self.define(good_fault(mutations=[
            {"file": "payload.txt", "old": "good", "new": "bad"},
            {"file": "payload.txt", "old": "good\n", "new": "worse\n"}]))
        self.assertEqual(self.matrix(), 1, self.output)
        self.assert_verdict(fm.STALE)
        self.assertIn("occurs 0 times, not once, after the edits before it", self.output)

    def test_a_later_edit_of_the_text_an_earlier_one_made_is_not_stale(self):
        self.define(good_fault(mutations=[
            {"file": "payload.txt", "old": "good", "new": "nearly so"},
            {"file": "payload.txt", "old": "nearly so", "new": "bad"}]))
        self.assertEqual(self.matrix(), 0, self.output)
        self.assert_verdict(fm.DETECTED)

    def test_an_input_after_a_mutation_of_its_file_is_tried_on_the_mutated_text(self):
        self.define(good_fault(mutations=[{"file": "payload.txt", "old": "good", "new": "gone"}],
                               inputs=[{"file": "payload.txt", "op": "replace_text",
                                        "old": "good", "new": "bad"}]))
        # The input's old text is gone once the mutation is made, so the fault is stale: had it
        # not been found so, inject() would stop the run on it.
        (fault,) = fm.load_faults(self.root / "faults")
        self.assertIn("payload.txt: replace_text cannot apply", fm.find_stale(fault, self.root) or "")
        self.assertEqual(self.matrix(), 1, self.output)
        self.assert_verdict(fm.STALE)

    def test_a_fault_for_this_system_runs(self):
        self.define(good_fault(id="linux", system="Linux",
                               mutations=[{"file": "notes.txt", "old": "twin twin", "new": "x"}]))
        self.assertEqual(self.matrix("--system", "Linux"), 1)
        self.assert_verdict(fm.UNDETECTED, "linux")

    def test_a_fault_for_another_system_is_still_checked_for_staleness(self):
        self.define(good_fault(system="Linux",
                               mutations=[{"file": "payload.txt", "old": "gone", "new": "x"}]))
        self.assertEqual(self.matrix("--system", "Darwin"), 1)
        self.assert_verdict(fm.STALE)

    def test_an_unknown_system_is_a_definition_error(self):
        self.define(good_fault(system="Plan9"))
        self.assertEqual(self.matrix(), 2)

    def test_a_fault_with_no_effect_is_undetected(self):
        self.define(good_fault(mutations=[{"file": "notes.txt", "old": "twin twin", "new": "x"}]))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.UNDETECTED)

    def test_a_failing_control_fails_the_run_and_no_mutant_runs(self):
        (self.root / "payload.txt").write_text("broken before any fault\n", encoding="utf-8")
        self.define(good_fault(mutations=[{"file": "payload.txt", "old": "broken", "new": "b"}]))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.NOT_RUN)
        self.assertIn("control FAILED", self.output)
        self.assertIn("exited 1 on the clean tree", self.output)

    def test_a_control_runs_on_the_faults_own_tree_and_not_a_wider_one(self):
        self.define(good_fault(), area="wide")
        narrow = [name for name in TREE if name != "payload.txt"]
        self.define(good_fault(id="narrow", expect={"signature": "CHECK FAILED"},
                               mutations=[{"file": "notes.txt", "old": "twin twin", "new": "t"}]),
                    area="narrow", tree=narrow)
        self.assertEqual(self.matrix(), 1)
        self.assertIn("exited 1 on the clean tree", self.output)
        self.assert_verdict(fm.NOT_RUN, "narrow")

    def test_a_signature_seen_on_the_clean_tree_fails_the_control(self):
        self.define(good_fault(expect={"signature": "payload:"}))
        self.assertEqual(self.matrix(), 1)
        self.assertIn("signature appears on the clean tree", self.output)
        self.assert_verdict(fm.NOT_RUN)

    def test_a_failure_without_the_signature_is_not_a_detection(self):
        self.define(good_fault(mutations=[{"file": "payload.txt", "old": "good", "new": "good other"}]))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.WRONG_SIGNATURE)

    def test_a_crash_does_not_count_unless_the_signature_says_so(self):
        # The child dies by SIGTERM, not os.abort(), which macOS reports as a crash of Python.app
        # with a dialog. SIGTERM is not the SIGKILL a timeout gets, so the exit column tells the
        # two apart: a timeout has none.
        crash = [{"file": "payload.txt", "old": "good", "new": "good crash"}]
        self.define(good_fault(mutations=crash))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.WRONG_SIGNATURE)
        self.assertIn(f"| {-signal.SIGTERM} |", self.verdict_row())

        (self.root / "check.py").write_text(
            CHECK.replace('import os\n', 'import os\n    print("planted crash", flush=True)\n'),
            encoding="utf-8")
        self.define(good_fault(mutations=crash, expect={"signature": "planted crash"}))
        self.assertEqual(self.matrix(), 0, self.output)
        self.assert_verdict(fm.DETECTED)
        self.assertIn(f"| {-signal.SIGTERM} |", self.verdict_row())

    def test_the_wrong_exit_code_is_not_a_detection(self):
        self.define(good_fault(expect={"signature": "CHECK FAILED", "exit": 2}))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.WRONG_SIGNATURE)

    def test_a_check_that_never_ends_is_a_timeout(self):
        self.define(good_fault(mutations=[{"file": "payload.txt", "old": "good", "new": "good hang"}],
                               timeout=1))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.TIMEOUT)
        self.assertIn(f"| {fm.TIMEOUT} |  |", self.verdict_row())

    def test_a_mutant_that_does_not_build_is_an_error_and_not_a_detection(self):
        self.define(good_fault(
            mutations=[{"file": "CMakeLists.txt", "old": "-E true", "new": "-E false"}],
            build={"preset": "plain", "targets": ["payload"], "gtest": False}))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.BUILD_ERROR)

    def test_a_mutant_that_does_not_configure_is_an_error_and_not_a_detection(self):
        self.define(good_fault(
            mutations=[{"file": "CMakeLists.txt", "old": "project(selftest", "new": "projec(selftest"}],
            build={"preset": "plain", "targets": ["payload"], "gtest": False}))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.BUILD_ERROR)

    def test_a_clean_build_that_fails_fails_the_control(self):
        cmake = self.root / "CMakeLists.txt"
        cmake.write_text(CMAKE.replace("-E true", "-E false"), encoding="utf-8")
        self.define(good_fault(build={"preset": "plain", "targets": ["payload"], "gtest": False}))
        self.assertEqual(self.matrix(), 1)
        self.assert_verdict(fm.NOT_RUN)

    def test_a_check_that_is_the_build_can_detect(self):
        self.define(good_fault(
            mutations=[{"file": "CMakeLists.txt", "old": "-E true", "new": "-E false"}],
            build={"preset": "plain", "targets": [], "gtest": False},
            command=["cmake", "--build", "--preset", "plain", "--target", "payload"],
            expect={"signature": "FAILED: "}))
        self.assertEqual(self.matrix(), 0, self.output)
        self.assert_verdict(fm.DETECTED)

    def test_input_operations(self):
        data = b"\x00\x01\x02\x03"
        self.assertEqual(fm.flip_byte(data, {"offset": 1}), b"\x00\x00\x02\x03")
        self.assertEqual(fm.truncate(data, {"size": -1}), b"\x00\x01\x02")
        self.assertEqual(fm.delete_bytes(data, {"offset": 1, "length": 2}), b"\x00\x03")
        self.assertEqual(json.loads(fm.json_set(b'{"a": {"b": 1}}', {"path": ["a", "b"], "value": 2})),
                         {"a": {"b": 2}})

    def test_duplicate_bytes_repeats_a_span_in_place(self):
        self.assertEqual(fm.duplicate_bytes(b"abcd", {"offset": 1, "length": 2}), b"abcbcd")

    def test_replace_text_needs_exactly_one_occurrence(self):
        self.assertEqual(fm.replace_text(b"a,b,c", {"old": "b", "new": "x"}), b"a,x,c")
        with self.assertRaises(fm.DefinitionError):
            fm.replace_text(b"a,a", {"old": "a", "new": "x"})
        with self.assertRaises(fm.DefinitionError):
            fm.replace_text(b"a", {"old": "b", "new": "x"})

    def test_input_fault_is_applied_to_the_copy(self):
        (self.root / "check.py").write_text(
            CHECK + 'if Path(__file__).with_name("input.bin").read_bytes()[0] != 0:\n'
                    '    print("INPUT CHANGED")\n    sys.exit(1)\n',
            encoding="utf-8")
        self.define(good_fault(mutations=[], expect={"signature": "INPUT CHANGED"},
                               inputs=[{"file": "input.bin", "op": "flip_byte", "offset": 0}]))
        self.assertEqual(self.matrix(), 0, self.output)
        self.assertEqual((self.root / "input.bin").read_bytes()[0], 0)

    def test_definition_errors_stop_the_run(self):
        cases = {
            "unknown key": good_fault(surprise=1),
            "no signature": good_fault(expect={}),
            "bad regex": good_fault(expect={"signature": "("}),
            "injects nothing": good_fault(mutations=[]),
            "build placeholder without a build": good_fault(command=["{build}/x"]),
            "no-op mutation": good_fault(mutations=[{"file": "a", "old": "b", "new": "b"}]),
        }
        for name, fault in cases.items():
            with self.subTest(name):
                self.define(fault)
                self.assertEqual(self.matrix(), 2, self.output)

    def test_duplicate_ids_are_refused_across_areas(self):
        self.define(good_fault(), area="one")
        self.define(good_fault(), area="two")
        self.assertEqual(self.matrix(), 2)
        self.assertIn("duplicate id", self.output)

    def test_area_must_match_its_file(self):
        (self.root / "faults" / "named.json").write_text(
            json.dumps({"area": "other", "faults": []}), encoding="utf-8")
        self.assertEqual(self.matrix(), 2)

    def test_selection_list_and_unknown_names(self):
        self.define(good_fault(), area="one")
        self.define(good_fault(id="second"), area="two")
        self.assertEqual(self.matrix("--list"), 0)
        self.assertIn("good", self.output)
        self.assertIn("second", self.output)
        self.assertEqual(self.matrix("--area", "two"), 0, self.output)
        self.assertNotIn("| `good`", (self.root / "report.md").read_text(encoding="utf-8"))
        self.assertEqual(self.matrix("--only", "good"), 0, self.output)
        self.assertNotIn("| `second`", (self.root / "report.md").read_text(encoding="utf-8"))
        self.assertEqual(self.matrix("--only", "nothing"), 2)
        self.assertEqual(self.matrix("--area", "nothing"), 2)

    def test_the_report_holds_no_scratch_path(self):
        """A match naming a file in the scratch tree: the row writes the tree <tree>. HOME is the
        scratch root and the temporary folder lies in it, so that what the row would show
        without the tree's mark, <home> and the rest of the path, is the same wherever the
        checkout lies, and the page passes the gates either way."""
        temp = self.root / "tmp-zq"
        temp.mkdir()
        (self.root / "check.py").write_text(
            CHECK.replace('print("CHECK FAILED: payload is broken")',
                          'print("CHECK FAILED in", __file__)'), encoding="utf-8")
        self.define(good_fault(expect={"signature": "CHECK FAILED in .*"}))
        with mock.patch.dict(os.environ, {"TMPDIR": str(temp), "HOME": str(self.root)}), \
                mock.patch.object(tempfile, "tempdir", str(temp)):
            code = self.matrix()
        self.assertTrue(code == 0, f"the run exited {code}")
        self.assertTrue(str(self.root) not in self.verdict_row(),
                        "the row shows the scratch root's path")
        self.assertTrue("<tree>" in self.verdict_row(), "the scratch tree is not written <tree>")

    def printing_fault(self, text):
        """The one fault good, its check made to print text and fail on the broken payload, and
        its signature text itself, so that the match is text whole."""
        (self.root / "check.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            "if 'good' not in Path(__file__).with_name('payload.txt').read_text():\n"
            f"    sys.stdout.write({text!r})\n    sys.exit(1)\n", encoding="utf-8")
        self.define(good_fault(expect={"signature": re.escape(text), "exit": 1}))

    def seen_cell(self):
        """The good row's Signature seen cell, for a match that holds no backtick or pipe."""
        row = self.verdict_row()
        return row[row.rindex("| `") + 3:-3]

    def read_as_results(self, page):
        """results_table.py's exit and output, run over a copy of the tree's results, its
        pages and BENCHMARKS.md, with page as results/fault_matrix.md."""
        root = Path(tempfile.mkdtemp(prefix="reader-", dir=self.root))
        shutil.copytree(fm.REPO_ROOT / "results", root / "results")
        for name in ("README.md", "RESULTS.md", "WRITEUP.md", "BENCHMARKS.md"):
            shutil.copy(fm.REPO_ROOT / name, root / name)
        (root / "results" / "fault_matrix.md").write_text(page, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = results_table.main(["--root", str(root)])
        return code, out.getvalue()

    def test_a_long_match_is_cut_to_its_first_and_last_part(self):
        text = "".join(f"<{at:04d}>" for at in range(250))
        self.printing_fault(text)
        self.assertEqual(self.matrix(), 0, self.output)
        cell = self.seen_cell()
        half = SHOWN // 2
        marker = f" [... {len(text) - SHOWN} characters left out ...] "
        self.assertLessEqual(len(cell), SHOWN + len(marker), "the cell is not bounded")
        self.assertTrue(cell.startswith(text[:half] + " [... "), cell)
        self.assertTrue(cell.endswith(" ...] " + text[-half:]), cell)

    def test_the_cut_gives_how_many_characters_it_leaves_out(self):
        pattern = "".join(f"<{at:04d}>" for at in range(250))
        for length in (SHOWN, SHOWN + 1, len(pattern)):
            with self.subTest(length=length):
                text = pattern[:length]
                self.printing_fault(text)
                self.assertEqual(self.matrix(), 0, self.output)
                cell = self.seen_cell()
                if length == SHOWN:
                    self.assertEqual(cell, text, "a match no longer than the bound is cut")
                    continue
                found = re.search(r" \[\.\.\. (.*?) left out \.\.\.\] ", cell)
                self.assertIsNotNone(found, f"the cut is not marked: {cell}")
                self.assertRegex(found[1], r"^\d+ characters?$", "the cut gives no count")
                self.assertEqual(int(found[1].split()[0]), length - SHOWN,
                                 "the cut's count is wrong")
                self.assertEqual(found[1], "1 character" if length == SHOWN + 1
                                 else f"{length - SHOWN} characters",
                                 "the cut's word for its count is wrong")

    def test_a_newline_in_a_match_leaves_its_row_one_line(self):
        self.printing_fault("\nfirst\nsecond\n\n third\n")
        self.assertEqual(self.matrix(), 0, self.output)
        self.assertTrue(self.verdict_row().endswith("| `first second third` |"),
                        f"a newline in the match broke its row: {self.verdict_row()!r}")

    def test_a_pipe_in_a_match_is_escaped(self):
        self.printing_fault("|a|b|")
        self.assertEqual(self.matrix(), 0, self.output)
        row = self.verdict_row()
        self.assertTrue(row.endswith("| `\\|a\\|b\\|` |")
                        and len(re.split(r"(?<!\\)\|", row)) == 10,
                        f"a pipe in the match split its row: {row!r}")

    def test_a_backtick_in_a_match_is_written_as_a_quote(self):
        self.printing_fault("`a`b`")
        self.assertEqual(self.matrix(), 0, self.output)
        self.assertTrue(self.verdict_row().endswith("| `'a'b'` |"),
                        f"a backtick in the match ended its code span: {self.verdict_row()!r}")

    def test_verdict_marks_in_a_match_are_not_read_as_verdicts(self):
        self.printing_fault("**FAIL** **PASS** **Verdict: NOT_AVAILABLE**")
        code = self.matrix()
        self.assertNotIn("verdicts in the file", self.output,
                         "the match's verdict marks are read as verdicts")
        self.assertEqual(code, 0, self.output)
        self.assertTrue(self.verdict_row().endswith(
            "| `\\*\\*FAIL\\*\\* \\*\\*PASS\\*\\* \\*\\*Verdict: NOT_AVAILABLE\\*\\*` |"),
            self.verdict_row())
        page = (self.root / "report.md").read_text(encoding="utf-8")
        self.assertEqual(results_table.VERDICT_MARK.findall(page), [])

    def test_a_page_from_a_match_of_marks_pipes_backticks_and_newlines_passes_the_reader(self):
        """The cell of a long match holding verdict marks, pipes, backticks and newlines all
        through it and at both ends: the page passes results_table.py's own read of a copy of
        the tree's results, with it as results/fault_matrix.md."""
        marked = "\n**FAIL**|`**PASS**`|\n**Verdict: NOT_AVAILABLE**\n`|"
        text = marked + "".join(f"{marked} line {at} | `x` **PASS**\n" for at in range(20)) + marked
        self.assertGreater(len(text), SHOWN)
        self.printing_fault(text)
        self.assertEqual(self.matrix(), 0, self.output)
        page = (self.root / "report.md").read_text(encoding="utf-8")
        code, output = self.read_as_results(page)
        self.assertEqual(code, 0, output)
        self.assertIn(" characters left out ...] ", self.verdict_row())

    def test_a_page_the_reader_would_refuse_fails_the_run_and_is_not_written(self):
        """The cell as written before it was bounded and its marks escaped: a by-id run of a
        fault whose match holds verdict marks fails, with --out or without, and names its row;
        the page already at --out's path is left as it was."""
        self.printing_fault("**FAIL** then **PASS**")
        report = self.root / "report.md"
        report.write_text("an earlier page\n", encoding="utf-8")

        def old_cell(text):
            return " ".join(text.split()).replace("|", "\\|").replace("`", "'")

        reading = getattr(fm, "page_refusal", None)
        with mock.patch.object(fm, "excerpt", old_cell, create=True), \
                mock.patch.object(fm, "page_refusal", wraps=reading, create=True) as spy:
            self.assertEqual(self.matrix("--only", "good"), 3,
                             f"the by-id run with --out passed a page the reader refuses: "
                             f"{self.output}")
            printed = self.output
            self.assertIn("fault matrix: FAIL scripts/results_table.py would refuse this run's "
                          "page: results/fault_matrix.md: 2 verdicts in the file, 0 rows; 2 in "
                          f"the row of good; {report} was not written\n", printed)
            self.assertEqual(report.read_text(encoding="utf-8"), "an earlier page\n",
                             "a refused page was written over the earlier one")
            # The real reader, over the very page the run composed and refused, refuses it in
            # the words the run printed before its list of rows.
            code, output = self.read_as_results(spy.call_args.args[0])
            self.assertEqual(code, 1, output)
            self.assertRegex(output, r"\Aresults_table: FAIL [^\n]*\n\Z")
            said = output.removeprefix("results_table: FAIL ").removesuffix("\n")
            self.assertIn(f"would refuse this run's page: {said}; 2 in the row of good;", printed,
                          "the run's refusal is not the reader's")
            self.assertEqual(self.matrix("--only", "good", report=False), 3,
                             f"the by-id run without --out passed a page the reader refuses: "
                             f"{self.output}")
            self.assertIn("2 verdicts in the file, 0 rows; 2 in the row of good\n", self.output)

    def composed_page(self):
        """The page of a run of the one fault good, which the reader takes."""
        self.define(good_fault())
        self.assertEqual(self.matrix(), 0, self.output)
        page = (self.root / "report.md").read_text(encoding="utf-8")
        self.assertIsNone(fm.page_refusal(page))
        return page

    def assert_refused_as_the_reader_refuses(self, page, how):
        refusal = fm.page_refusal(page)
        self.assertIsNotNone(refusal, f"page_refusal() accepts a page the reader refuses {how}")
        code, output = self.read_as_results(page)
        self.assertEqual((code, output), (1, f"results_table: FAIL {refusal}\n"),
                         "page_refusal()'s refusal is not the reader's")

    def test_a_page_the_reader_refuses_in_fault_row_is_refused_alike(self):
        page = re.sub(r"^- Result: .*\n", "", self.composed_page(), flags=re.MULTILINE)
        self.assert_refused_as_the_reader_refuses(page, "in fault_row(), its Result line gone")

    def test_a_page_with_a_targets_table_is_refused_alike(self):
        page = (self.composed_page() + "\n## Targets\n\n| Target | Verdict |\n|---|---|\n"
                "| T-DEMO-1 | met |\n")
        self.assert_refused_as_the_reader_refuses(page, "for its targets table")

    def test_the_page_states_its_bound_in_words(self):
        """The page's opening lines state the bound, and what is done to a match, in words,
        which gate_numbers.py does not read as figures, and SHOWN is the bound they state."""
        self.define(good_fault())
        self.assertEqual(self.matrix(), 0, self.output)
        page = (self.root / "report.md").read_text(encoding="utf-8")
        header = " ".join(page[:page.index("\n|")].split())
        self.assertIn("Where the text, its folders replaced, is over four hundred characters long, "
                      "the cell gives its first two hundred and its last two hundred,", header,
                      "the page does not state the bound")
        self.assertIn("Every text cell of a row (What it breaks, Check that must catch it, "
                      "Injected in and Signature seen), and each control failure line, is written "
                      "on one line. Each run of white space is one space, and white space at the "
                      "start or end is dropped. Each `|` is written `\\|`, each `*` `\\*` and each "
                      "backtick `'`; inside a code-formatted cell, `\\*` shows as written. A "
                      "character that is not printable and not white space, and each "
                      f"`{fm.SHOWN_OPEN}`, is written visibly: `{fm.SHOWN_OPEN}U+`, its code point "
                      f"in hexadecimal, then `{fm.SHOWN_CLOSE}`.", header,
                      "the page does not say what is done to a cell")
        for said, missing in (
                ("The text is counted and cut before it is written on one line as above, and the "
                 "whole text, or each part of a cut one, is then written so on its own.",
                 "that the text is counted and cut before it is written on one line"),
                ("So each character counts as one, each of a run of white space among them.",
                 "that each character counts as one"),
                ("A character that is not white space shows as one character, as two when it is "
                 "a `|` or a `*`, and as eight to ten when it is written visibly.",
                 "what a character counted shows as"),
                ("A run of white space shows as one space, and as none at the start or end of the "
                 "text or of a part.", "what a run of white space shows as"),
                ("A cell can therefore show more than four hundred characters, not counting the "
                 "marker of a cut, or fewer.", "that a cell can show more than the bound, or fewer")):
            self.assertIn(said, header, f"the page does not say {missing}")
        self.assertEqual(getattr(fm, "SHOWN", None), SHOWN, "the bound is not the one stated")

    @staticmethod
    def as_the_page_says(text):
        """The Signature seen cell of text worked out from the page's opening lines alone: the
        text counted and cut first, then the whole text, or each part, written on one line."""
        def written(part):
            shown = []
            for character in re.sub(r"\s+", " ", part).strip():
                if character in "|*":
                    shown.append("\\" + character)
                elif character == "`":
                    shown.append("'")
                elif character == fm.SHOWN_OPEN or not character.isprintable():
                    shown.append(f"{fm.SHOWN_OPEN}U+{ord(character):04X}{fm.SHOWN_CLOSE}")
                else:
                    shown.append(character)
            return "".join(shown)
        if len(text) <= SHOWN:
            return written(text)
        left = len(text) - SHOWN
        unit = "character" if left == 1 else "characters"
        return (f"{written(text[:SHOWN // 2])} [... {left} {unit} left out ...] "
                f"{written(text[-(SHOWN // 2):])}")

    def test_a_cell_shows_what_the_page_says_of_its_count(self):
        """Texts at the bound and either side of it, of |, *, runs of white space across the
        places a cell is cut, and characters written visibly: each cell is what the page's
        opening lines say, longer than the bound or shorter, and so is a row's on a page."""
        o = fm.SHOWN_OPEN
        cases = [
            ("four hundred | characters", "|" * SHOWN),
            ("four hundred and one * characters", "*" * (SHOWN + 1)),
            ("runs of white space across both places a cell is cut",
             "a" * 190 + "\t" * 20 + "b" * 200 + "\n " * 15 + "c" * 190),
            ("characters written visibly in eight, nine and ten characters",
             "\0" * 300 + "\U000E0001" * 50 + "\U00100000" * 50),
            ("a text long only in its white space", "a" * 150 + " " * 200 + "b" * 150),
            ("|, *, a backtick, an escape and an open bracket at the places a cell is cut",
             "x" * 197 + f"|*`\x1b{o}" + "y" * 300 + f"{o}\x1b`*|" + "z" * 195),
        ]
        for label, text in cases:
            self.assertEqual(fm.excerpt(text), self.as_the_page_says(text),
                             f"the cell is not what the page's opening lines say of {label}")
        self.assertEqual(len(fm.excerpt("|" * SHOWN)), 2 * SHOWN)
        self.assertLess(len(fm.excerpt(cases[4][1])), SHOWN)
        self.assertEqual(len(fm.excerpt(cases[3][1])), 300 * 8 + 50 * 9 + 50 * 10)
        label, text = cases[-1]
        self.printing_fault(text)
        code, page = self.composed_run()
        row = next(line for line in page.splitlines() if line.startswith("| `good`"))
        self.assertTrue(row.endswith(f"| `{self.as_the_page_says(text)}` |"),
                        f"the page's row is not what its opening lines say of {label}")
        self.assertEqual(code, 0, self.output)

    def test_the_page_says_which_paths_it_writes_as_placeholders(self):
        """The page's opening lines say, in words, which folders it writes as placeholders, and
        where."""
        page = self.composed_page()
        header = " ".join(page[:page.index("\n|")].split())
        self.assertIn("In the text matched, and nowhere else on the page, three folders are "
                      "written as placeholders: the fault's scratch copy of the tree as `<tree>`, "
                      "then the run's temporary folder as `<tmp>`, then the home folder as "
                      "`<home>`.", header, "the page does not say what it writes for a path")
        self.assertIn("The other cells and the control failure lines have no folder replaced.",
                      header, "the page does not say which cells it leaves as they are")

    # A match, a control failure line and the pages below hold paths of this run's own folders,
    # and pages a gate refuses. No message of these tests gives one of them, so that a fault
    # caught here puts none of them into its own row of the page.

    def placeholder_folders(self):
        """For the test's length: TMPDIR a symlink to a folder, tempfile's temporary folder
        another, and HOME a third, all in the scratch root, their names lengthened as
        folder_names() gives so that cut_layout() can lay a match out around them."""
        names = folder_names(len(str(self.root)), ("tmp-real-zq", "tmp-link-zq", "tmp-own-zq",
                                                   "home-zq"))
        real = self.root / names[0]
        real.mkdir()
        link = self.root / names[1]
        link.symlink_to(real, target_is_directory=True)
        own = self.root / names[2]
        own.mkdir()
        home = self.root / names[3]
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.dict(os.environ, {"TMPDIR": str(link),
                                                         "HOME": str(home)}))
        stack.enter_context(mock.patch.object(tempfile, "tempdir", str(own)))
        self.addCleanup(stack.close)
        return link, real, own, home

    def composed_run(self, *extra, report=True):
        """The run's exit and the page it composed, written or not."""
        with mock.patch.object(fm, "page_refusal", wraps=fm.page_refusal) as spy:
            code = self.matrix(*extra, report=report)
        self.assertTrue(spy.called, "the run composed no page")
        return code, spy.call_args.args[0]

    def test_a_match_holding_the_temp_and_home_folders_shows_neither(self):
        """A match that holds the temporary folder as TMPDIR gives it, resolved and as tempfile
        gives it, or the home folder: first each alone, in a match short enough that its cell is
        not cut, which shows the folder's placeholder; then all of them, at both ends of the
        match, across each place its cell is cut and between: the cell is the match with each
        written <tmp> or <home>, then cut. A folder whose path is longer than half the cell
        cannot stand whole in either half of a cut cell, so whether a folder is shown is asked
        of the short match. That match is the folder's path and "/a", so it is shown whole only
        while each folder's path is at most SHOWN - 2 characters long: with the scratch root in
        the checkout's build folder, a checkout path of at most 368 characters. With a longer
        one the test fails with "a folder's path of ... characters is too long for a match the
        cell shows whole"."""
        link, real, own, home = self.placeholder_folders()
        marks = [(str(link), "<tmp>"), (str(real), "<tmp>"), (str(own), "<tmp>"),
                 (str(home), "<home>")]
        shows = ["the cell shows the temporary folder as TMPDIR gives it",
                 "the cell shows the temporary folder with its links resolved",
                 "the cell shows the temporary folder as tempfile gives it",
                 "the cell shows the home folder"]
        for (form, mark), said in zip(marks, shows):
            with self.subTest(folder=mark, form=marks.index((form, mark))):
                self.assertTrue(len(form) + 2 <= SHOWN,
                                f"a folder's path of {len(form)} characters is too long for a "
                                "match the cell shows whole")
                self.printing_fault(f"{form}/a")
                code, page = self.composed_run()
                row = next(line for line in page.splitlines() if line.startswith("| `good`"))
                self.assertTrue(row.endswith(f"| `{mark}/a` |"), said)
                self.assertTrue(code == 0, f"the run exited {code}")
        half = SHOWN // 2
        for turn in range(len(marks)):
            parts = cut_layout(*(marks[(turn + step) % len(marks)] for step in range(3)), marks)
            text = "".join(form for form, _ in parts)
            shown = "".join(form if mark is None else mark for form, mark in parts)
            with self.subTest(turn=turn):
                self.assertTrue(
                    across_both_cuts(parts),
                    "the test could not lay the match out with a folder across each place the "
                    f"cell is cut, for folder paths of {sorted({len(f) for f, _ in marks})} "
                    "characters")
                self.printing_fault(text)
                code, page = self.composed_run()
                row = next(line for line in page.splitlines() if line.startswith("| `good`"))
                cell = row[row.rindex("| `") + 3:-3]
                cut = (f"{shown[:half]} [... {len(shown) - SHOWN} characters left out ...] "
                       f"{shown[-half:]}")
                self.assertTrue(cell == cut,
                                "the cell is not the match with its folders replaced, then cut")
                self.assertTrue(code == 0, f"the run exited {code}")

    def test_the_match_layout_puts_a_folder_across_each_cut_for_roots_of_10_to_500_characters(self):
        """For scratch roots of each length from ten to five hundred characters, the folders
        placeholder_folders() would make lay out, in each of the match test's four turns, with a
        folder across each place the cell is cut. This is the layout of the match test's second
        step alone: its first step's limit on a folder's length is the match test's own."""
        bases = ("tmp-real-zq", "tmp-link-zq", "tmp-own-zq", "home-zq")
        unmade = []
        for length in range(10, 501):
            root = "/" + "r" * (length - 1)
            marks = [(f"{root}/{name}", "<x>") for name in folder_names(length, bases)]
            for turn in range(len(marks)):
                parts = cut_layout(*(marks[(turn + step) % len(marks)] for step in range(3)),
                                   marks)
                if not across_both_cuts(parts):
                    unmade.append((length, turn))
        self.assertEqual(unmade, [], "no layout for these root lengths and turns")

    def test_a_temp_folder_under_var_or_tmp_is_replaced_with_private_and_without(self):
        """On macOS /var and /tmp are links into /private: a temporary folder under either is
        replaced in both forms, whichever of them TMPDIR and tempfile give."""
        for given, other in ((path_of("var", "folders", "zq", "T"),
                              path_of("private", "var", "folders", "zq", "T")),
                             (path_of("private", "tmp", "zq"), path_of("tmp", "zq"))):
            with self.subTest(given=given), \
                    mock.patch.dict(os.environ, {"TMPDIR": given,
                                                 "HOME": str(self.root / "home-zq")}), \
                    mock.patch.object(tempfile, "tempdir", given):
                self.assertEqual(fm.with_placeholders(f"{given}/a,{other}/b {other}"),
                                 "<tmp>/a,<tmp>/b <tmp>",
                                 "a temporary folder is not replaced with /private and without")

    def test_a_folder_inside_another_is_written_by_its_own_placeholder(self):
        """The scratch tree inside the temporary folder inside the home folder: each is written
        by its own placeholder, the tree first, then the temporary folder, then the home."""
        home = self.root / "home-zq"
        temp = home / "tmp"
        tree = temp / "faults" / "good"
        with mock.patch.dict(os.environ, {"TMPDIR": str(temp), "HOME": str(home)}), \
                mock.patch.object(tempfile, "tempdir", str(temp)):
            shown = fm.with_placeholders(fm.with_tree_mark(f"{tree}/a {temp}/b {home}/c", tree))
        self.assertEqual(shown, "<tree>/a <tmp>/b <home>/c",
                         "a folder inside another is not written by its own placeholder")

    def test_an_empty_or_root_folder_replaces_nothing(self):
        """A home or temporary folder that is empty, / or relative gives no form to replace."""
        text = "/usr/bin/env ran tmp/x in /, then ./y"
        for folder in ("", "/", "tmp"):
            with self.subTest(folder=folder), \
                    mock.patch.dict(os.environ, {"TMPDIR": folder, "HOME": folder}), \
                    mock.patch.object(tempfile, "tempdir", folder):
                self.assertEqual(fm.with_placeholders(text), text,
                                 "an empty, root or relative folder is replaced")

    def test_a_definition_cell_and_a_control_failure_line_are_written_as_given(self):
        """What it breaks, and a control failure line, come from the fault file, not from a
        command's output: a temporary folder in either is written as the file gives it."""
        shared = path_of("var", "zq-shared")
        own = self.root / "tmp-own-zq"
        own.mkdir()
        self.define(good_fault(breaks=f"the payload under {shared}/x",
                               command=["{python}", f"{shared}/x.py"]))
        with mock.patch.dict(os.environ, {"TMPDIR": shared, "HOME": str(self.root / "home-zq")}), \
                mock.patch.object(tempfile, "tempdir", str(own)):
            code, page = self.composed_run()
        row = next(line for line in page.splitlines() if line.startswith("| `good`"))
        self.assertIn(f"| the payload under {shared}/x |", row,
                      "a definition cell is put through the placeholders")
        self.assertIn(f"- Control failure: {{python}} {shared}/x.py: exited 2 on the clean tree\n",
                      page, "a control failure line is put through the placeholders")
        self.assertEqual(code, 1, self.output)

    def test_a_folder_after_a_letter_or_an_escape_is_still_replaced(self):
        """A compiler flag (-I, -L) or a repr escape (\\n) puts a letter straight before a path:
        the tree, a temporary folder inside the home folder and the home folder are replaced
        there all the same."""
        home = self.root / "home-zq"
        temp = home / "tmp"
        tree = temp / "faults" / "good"
        with mock.patch.dict(os.environ, {"TMPDIR": str(temp), "HOME": str(home)}), \
                mock.patch.object(tempfile, "tempdir", str(temp)):
            self.assertTrue(fm.with_tree_mark(f"-I{tree}/include '\\n{tree}/a'", tree)
                            == "-I<tree>/include '\\n<tree>/a'",
                            "the tree after a letter is not written <tree>")
            self.assertTrue(fm.with_placeholders(f"-L{temp}/lib '\\n{temp}/b'")
                            == "-L<tmp>/lib '\\n<tmp>/b'",
                            "a temporary folder inside the home folder, after a letter, is not "
                            "written <tmp>")
            self.assertTrue(fm.with_placeholders(f"-I{home}/include '\\n{home}/c'")
                            == "-I<home>/include '\\n<home>/c'",
                            "the home folder after a letter is not written <home>")

    def test_a_longer_name_after_the_home_folder_shows_none_of_it(self):
        """The home folder's path followed by _x, by 2 or by .git: each is written from <home> on,
        so that no part of the home folder is shown."""
        home = self.root / "home-zq"
        temp = self.root / "tmp-zq"
        with mock.patch.dict(os.environ, {"TMPDIR": str(temp), "HOME": str(home)}), \
                mock.patch.object(tempfile, "tempdir", str(temp)):
            shown = fm.with_placeholders(f"{home}_x {home}2 {home}.git/y {home}")
        self.assertTrue(shown == "<home>_x <home>2 <home>.git/y <home>",
                        "a longer name after the home folder leaves the home folder shown")

    def test_a_shared_temp_folder_is_replaced_only_as_a_path_of_its_own(self):
        """A temporary folder outside the home folder, such as /tmp, is left where it is the
        middle of a longer path or follows a letter (-I/tmp/x is left too: the folder is
        shared, not private, and the letter cannot be told from a longer path's), and where a
        longer name starts with it; it is replaced as a path of its own."""
        shared = path_of("tmp", "zq")
        with mock.patch.dict(os.environ, {"TMPDIR": shared, "HOME": str(self.root / "home-zq")}), \
                mock.patch.object(tempfile, "tempdir", shared):
            inside = f"/a/b{shared}/x -I{shared}/y"
            self.assertEqual(fm.with_placeholders(inside), inside,
                             "a shared temporary folder is taken out of a longer path")
            longer = f"{shared}-other/z {shared}.d/w {shared}/v"
            self.assertEqual(fm.with_placeholders(longer),
                             f"{shared}-other/z {shared}.d/w <tmp>/v",
                             "a longer name after a temporary folder is half replaced")

    def test_a_form_that_ends_a_longer_one_is_not_replaced_inside_it(self):
        """/var/... and /private/var/... are forms of one tree: the longer is replaced first,
        so that the shorter is not replaced inside it."""
        tree = path_of("var", "folders", "zq", "faults", "good")
        longer = path_of("private", "var", "folders", "zq", "faults", "good")
        self.assertEqual(fm.with_tree_mark(f"{longer}/x {tree}/y", tree), "<tree>/x <tree>/y",
                         "a shorter form is replaced inside a longer one")

    def test_the_home_folder_is_found_with_home_unset(self):
        """Without HOME the home folder is the user's entry, as Path.home() gives it; where the
        user has no entry, as in some containers, there is none to give, and the placeholders
        still run and replace no home folder."""
        import pwd  # noqa: PLC0415
        unset = {name: value for name, value in os.environ.items() if name != "HOME"}
        try:
            home = pwd.getpwuid(os.getuid()).pw_dir
        except KeyError:
            home = None
        if home is not None and home.rstrip("/"):
            with mock.patch.dict(os.environ, unset, clear=True):
                shown = fm.with_placeholders(f"{home}/x")
            self.assertTrue(shown == "<home>/x",
                            "without HOME the home folder is not written <home>")
        with mock.patch.dict(os.environ, unset, clear=True), \
                mock.patch.object(pwd, "getpwuid", side_effect=KeyError("no entry")):
            shown = fm.with_placeholders("/x/y")
        self.assertEqual(shown, "/x/y", "without HOME or a user entry a folder is replaced")

    def test_the_gate_checks_scratch_root_is_removed(self):
        """The root the gate check writes the page into is gone after the check, whether the
        page passes or is refused."""
        page = self.composed_page()
        refused = page + path_of("home", "zq-someone", "x") + "\n"
        temp = self.root / "gate-temp"
        temp.mkdir()
        with mock.patch.object(tempfile, "tempdir", str(temp)):
            self.assertEqual(fm.gate_refusals(page), [], "a gate refuses a clean page")
            self.assertTrue(not any(temp.iterdir()),
                            "the gate check's scratch root is left behind after a pass")
            self.assertTrue(fm.gate_refusals(refused), "a page with a home path passes the gates")
            self.assertTrue(not any(temp.iterdir()),
                            "the gate check's scratch root is left behind after a refusal")

    def gates_over(self, page, names, env=None):
        """scripts/gates.py's exit and its FAIL lines, the script run as a program with --only
        each of names over a root that holds page alone, as results/fault_matrix.md."""
        root = Path(tempfile.mkdtemp(prefix="gates-", dir=self.root))
        (root / "results").mkdir()
        (root / "results" / "fault_matrix.md").write_text(page, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-B", str(fm.REPO_ROOT / "scripts" / "gates.py"), "--root", str(root),
             *[word for name in names for word in ("--only", name)]],
            capture_output=True, text=True, env={**os.environ, **(env or {})}, check=False)
        return result.returncode, [line for line in result.stdout.splitlines()
                                   if line.startswith("gates: FAIL ")]

    @staticmethod
    def gates_reading_the_page():
        """The gates whose file set in this tree holds results/fault_matrix.md, in order."""
        page = fm.REPO_ROOT / "results" / "fault_matrix.md"
        return [gate.name for gate in fm.gates.gates() if page in set(gate.files(fm.REPO_ROOT))]

    def assert_run_refused_by_gate(self, text, gate, env=None):
        """A by-id run of the fault whose match is text fails with exit 3, with --out or without,
        and gives the gate's refusal of the page's row, with the page's line, in the words of
        scripts/gates.py, which refuses the page the same way run as a program; the page already
        at --out's path is left as it was. HOME is a folder of the test's own, so that no home
        folder of the machine's is a form of the path in text."""
        env = {"HOME": str(self.root / "home-zq"), **(env or {})}
        self.printing_fault(text)
        report = self.root / "report.md"
        report.write_text("an earlier page\n", encoding="utf-8")
        with mock.patch.dict(os.environ, env):
            code, page = self.composed_run("--only", "good")
        self.assertTrue(code == 3, f"the by-id run with --out exited {code}, not 3, on a page the "
                                   f"{gate} gate refuses")
        lead = "fault matrix: FAIL scripts/gates.py would refuse this run's page: "
        given = [line.removeprefix(lead) for line in self.output.splitlines()
                 if line.startswith(lead)]
        unwritten = f"; {report} was not written"
        self.assertTrue(given and all(line.endswith(unwritten) for line in given),
                        "the run does not say, in each gate's line, that its page was not written")
        given = [line.removesuffix(unwritten) for line in given]
        row = next(number for number, line in enumerate(page.splitlines(), start=1)
                   if line.startswith("| `good`"))
        self.assertTrue(any(line.startswith(f"gates: FAIL {gate} results/fault_matrix.md:{row}: ")
                            for line in given),
                        f"the run does not give the {gate} gate's refusal of the page's line {row}")
        self.assertTrue(report.read_text(encoding="utf-8") == "an earlier page\n",
                        "a page a gate refuses was written over the earlier one")
        code, said = self.gates_over(page, [gate], env)
        self.assertTrue(code == 1 and said == [line for line in given
                                               if line.startswith(f"gates: FAIL {gate} ")],
                        f"scripts/gates.py does not refuse the page by the {gate} gate as the run "
                        "said it would")
        with mock.patch.dict(os.environ, env):
            code, _ = self.composed_run("--only", "good", report=False)
        self.assertTrue(code == 3, f"the by-id run without --out exited {code}, not 3, on a page "
                                   f"the {gate} gate refuses")

    def test_a_page_with_a_home_path_fails_the_run_by_its_gate_and_is_not_written(self):
        """A match holding a home path no folder of this run's is: the home-path gate refuses
        the page, and the run fails and writes nothing."""
        self.assert_run_refused_by_gate(f"CHECK FAILED in {path_of('home', 'zq-someone', 'x')}",
                                        "home-path")

    def test_a_page_with_a_private_address_fails_the_run_by_its_gate(self):
        self.assert_run_refused_by_gate(f"CHECK FAILED at {'.'.join(['192', '168', '0', '7'])}",
                                        "private-address")

    def test_a_page_with_a_private_name_fails_the_run_by_its_gate(self):
        self.assert_run_refused_by_gate("CHECK FAILED on zqprivatename", "private-name",
                                        {fm.gates.PRIVATE_NAMES_ENV: "zqprivatename"})

    def test_a_debian_page_without_a_run_start_is_refused_by_the_linux_sampler_rule(self):
        """No run's cell can give the page a header section; a page edited to have one that
        names the debian host is refused by the linux-sampler-rule gate, as gates.py refuses it."""
        page = self.composed_page() + "\n## Header\n\n- host: debian\n"
        refused = fm.gate_refusals(page)
        self.assertTrue(any(line.startswith("gates: FAIL linux-sampler-rule results/fault_matrix"
                                            ".md:1: run-start-unknown: ") for line in refused),
                        "a debian page with no run start passes the linux-sampler-rule gate")
        code, said = self.gates_over(page, ["linux-sampler-rule"])
        self.assertTrue(code == 1 and said == refused,
                        "scripts/gates.py does not refuse the page as gate_refusals() does")

    def test_a_clean_page_passes_every_gate_that_reads_it(self):
        page = self.composed_page()
        self.assertEqual(fm.gate_refusals(page), [], "a gate refuses a clean page")
        self.assertEqual(self.gates_over(page, self.gates_reading_the_page()), (0, []),
                         "scripts/gates.py refuses a clean page")

    def test_the_page_is_held_to_every_gate_that_reads_the_file(self):
        """gate_refusals() runs over a page every gate whose file set in this tree holds
        results/fault_matrix.md and no other, and its docstring names them."""
        reading = self.gates_reading_the_page()
        self.assertTrue(reading, "no gate reads results/fault_matrix.md")
        page = self.composed_page()
        with mock.patch.object(fm.gates, "run_gate", wraps=fm.gates.run_gate) as spy:
            fm.gate_refusals(page)
        self.assertEqual([call.args[0].name for call in spy.call_args_list], reading,
                         "the page is not held to every gate that reads the file, and no other")
        doc = " ".join(fm.gate_refusals.__doc__.split())
        named = re.search(r"those gates are (.*?)\. ", doc)
        self.assertEqual(re.split(r", | and ", named[1]) if named else [], reading,
                         "gate_refusals() does not name the gates it holds the page to")

    def test_a_gate_that_raises_refuses_the_page(self):
        page = self.composed_page()
        with mock.patch.object(fm.gates, "run_gate", side_effect=RuntimeError("a test")):
            refused = fm.gate_refusals(page)
        self.assertEqual(refused, [f"gates: FAIL {name}: raised RuntimeError: a test"
                                   for name in self.gates_reading_the_page()],
                         "a gate that raises does not refuse the page")

    def test_a_gate_that_exits_refuses_the_page(self):
        page = self.composed_page()
        with mock.patch.object(fm.gates, "run_gate", side_effect=SystemExit(2)):
            try:
                refused = fm.gate_refusals(page)
            except SystemExit:
                self.fail("a gate that exits stops the page check instead of refusing the page")
        self.assertEqual(refused, [f"gates: FAIL {name}: raised SystemExit: 2"
                                   for name in self.gates_reading_the_page()],
                         "a gate that exits does not refuse the page in the stated words")

    def test_a_control_character_in_a_match_is_written_visibly(self):
        """NUL, ESC, DEL, a C1 control and a zero-width space in a match are each written as
        the open bracket, U+ and the code point, then the close bracket; a run of white space
        that holds no space, here a vertical tab and a line separator, is one space."""
        self.printing_fault("CHECK\0FAILED \x1b[1m\x7f\x9b\u200b\x0b\u2028end")
        code, page = self.composed_run()
        row = next(line for line in page.splitlines() if line.startswith("| `good`"))
        o, c = fm.SHOWN_OPEN, fm.SHOWN_CLOSE
        self.assertTrue(row.endswith(f"| `CHECK{o}U+0000{c}FAILED {o}U+001B{c}[1m{o}U+007F{c}"
                                     f"{o}U+009B{c}{o}U+200B{c} end` |"),
                        f"a control character in a match is not written visibly: {row!r}")
        self.assertEqual(code, 0, self.output)

    def test_a_written_character_and_its_written_form_read_apart(self):
        """The open bracket is itself written visibly, so a NUL and the text that would stand
        for it do not read the same."""
        o, c = fm.SHOWN_OPEN, fm.SHOWN_CLOSE
        self.assertNotEqual(fm.table_text("a\0b"), fm.table_text(f"a{o}U+0000{c}b"),
                            "a NUL and its written form read the same")
        self.assertEqual(fm.table_text(f"{o}"), f"{o}U+27E6{c}")

    def test_the_compiler_line_writes_a_control_character_visibly(self):
        compiler = self.root / "compiler.py"
        compiler.write_text(f"#!{sys.executable}\nimport sys\n"
                            "sys.stdout.write('cc\\x1b[1m version\\0 9 (x)\\n')\n",
                            encoding="utf-8")
        compiler.chmod(0o755)
        with mock.patch.dict(os.environ, {"CXX": str(compiler)}):
            described = fm.compiler_description()
        o, c = fm.SHOWN_OPEN, fm.SHOWN_CLOSE
        self.assertEqual(described, f"cc{o}U+001B{c}[1m version{o}U+0000{c} 9",
                         "the compiler line is not written as a cell is")

    def test_a_page_gates_py_reads_as_binary_is_refused(self):
        """A NUL makes gates.read_text() take the page for binary, and each gate whose file set
        holds the page passes it unread, scripts/gates.py itself included, though it holds a
        home path: the page check refuses it, and a run whose page holds one, its cells written
        as before control characters were written visibly, fails with exit 3 and writes
        nothing."""
        page = self.composed_page() + path_of("home", "zq-someone", "x") + "\0\n"
        refused = fm.gate_refusals(page)
        self.assertIn("results/fault_matrix.md is read as binary by gates.read_text(), so every "
                      "gate would pass it unread", refused,
                      "a page gates.py reads as binary is not refused")
        code, said = self.gates_over(page, self.gates_reading_the_page())
        self.assertEqual((code, said), (0, []), "scripts/gates.py reads the page after all")

        def old_cell(text):
            return (" ".join(text.split()).replace("|", "\\|").replace("*", "\\*")
                    .replace("`", "'"))

        self.printing_fault("CHECK FAILED \0")
        report = self.root / "report.md"
        report.write_text("an earlier page\n", encoding="utf-8")
        with mock.patch.object(fm, "table_text", old_cell):
            code = self.matrix("--only", "good")
        self.assertEqual(code, 3, "a run whose page gates.py reads as binary does not fail")
        self.assertIn("fault matrix: FAIL scripts/gates.py would refuse this run's page: "
                      "results/fault_matrix.md is read as binary by gates.read_text(), so every "
                      f"gate would pass it unread; {report} was not written\n", self.output)
        self.assertEqual(report.read_text(encoding="utf-8"), "an earlier page\n",
                         "a page gates.py reads as binary was written")


# Each libFuzzer search among the faults, by target: the fewest executions it may run, and the
# slowest rate, in executions a second, that its timeout must allow for. A search with a budget
# in seconds finds less on a busy machine, and libFuzzer's corpus reload, once a second, re-runs
# files at a point the clock sets and so changes the path of the search: the final full check at
# 6508b0d missed simd-fuzz-kernels-oracle that way. A count of runs with the reload off makes the
# count at which a search finds its fault independent of the machine's load (shown for one build
# on one Mac, docs/NOTES.md). At this code, each floor is no fewer runs than any control of its
# old budget in seconds ran; older fuzz_book code ran about 20,800 in 121 s. Over the largest
# count at which an earlier search, under the old command, found its fault (the last progress
# line before the failure, so a lower bound), each floor is: fuzz_book 10.3 times 486,
# fuzz_decode 391 times 1,788, fuzz_lookahead 10.0 times 29,979, fuzz_reader 37.2 times 40,369,
# fuzz_packets about 8.2 times 1,221,985 (the gate's run at 6508b0d, after this floor was set),
# and fuzz_kernels 4.9 times 205,000 and 4.0 times the gate's miss at 251,901, since it slows to
# about 1,000 runs a second as its inputs grow. Each rate is below both averages measured for
# the target: its control at this floor in the locked run at 9cef38c, and its 30-minute run
# (fuzz_book 38.8 and 37.4, fuzz_decode 21,875 and 20,990, fuzz_kernels 2,674 and 1,165,
# fuzz_lookahead 771 and 752, fuzz_packets 119,047 and 101,761, fuzz_reader 30,612 and 25,972).
FUZZ_SEARCHES = {
    "fuzz_book": (5_000, 30),
    "fuzz_decode": (700_000, 20_000),
    "fuzz_kernels": (1_000_000, 1_000),
    "fuzz_lookahead": (300_000, 700),
    "fuzz_packets": (10_000_000, 80_000),
    "fuzz_reader": (1_500_000, 25_000),
}
# The only flags a search may take, each at most once. A value of None is checked in the test
# (-seed from 1 to 2^32 - 1, since 0 asks libFuzzer to make one up and libFuzzer keeps the seed
# in an unsigned int, so 2^32 would be 0 again; -runs from the floor to 2^31 - 1, since it keeps
# -runs in an int, where 2^32 - 1 would be -1, no limit); any other flag fails, so one that reads
# the clock or unfixes the seed (-max_total_time, -timeout, -entropic_scale_per_exec_time, -jobs,
# -fork, ...) cannot slip in, nor a dictionary.
SEARCH_FLAGS = {
    "-seed": None,
    "-runs": None,
    "-reload": "0",
    "-print_final_stats": "1",
    "-artifact_prefix": "{build}/fuzz/artifacts/",
}
REQUIRED_SEARCH_FLAGS = {"-seed", "-runs", "-reload"}
MOST_SEED = 2**32 - 1
MOST_RUNS = 2**31 - 1
# Words that start libFuzzer's own clock-bound run, whatever runs them: its smoke tests'
# label and test preset, check.sh's stage and ctest's tests of that name, and the flag they
# stop on.
CLOCK_WORDS = ("fuzz-smoke", "fuzz_smoke", "max_total_time")
# What builds libFuzzer in: the CMake option (and ITCH_FUZZ_SMOKE_SECONDS, the smoke run's
# length), fuzzer anywhere in a sanitizer list, as a flag or as ITCH_SANITIZE's value, and
# libFuzzer's runtime library.
LIBFUZZER_BUILD = re.compile(r"ITCH_FUZZ|fsanitize=[\w,-]*fuzzer|SANITIZE\W+[\w,-]*fuzzer"
                             r"|[\w-],fuzzer|clang_rt\.fuzzer|libFuzzer\.a|-lFuzzer\b")
# Programs that take code inline, by name without its version (python3.15 is python), with
# the letters of the short flag that gives it and its long flags: a fault runs files, so that
# every word it runs is a word this rule reads.
INLINE_CODE = {"sh": ("c", ()), "bash": ("c", ()), "zsh": ("c", ()), "dash": ("c", ()),
               "ksh": ("c", ()), "{python}": ("c", ()), "python": ("c", ()),
               "perl": ("eE", ()), "ruby": ("e", ()), "node": ("ep", ("--eval", "--print"))}
# env's flag that splits one word into the words it runs: -S STRING, -SSTRING, --split-string.
ENV_SPLIT = re.compile(r"-[A-Za-z]*S(.*)|--split-string(?:=(.*))?", re.DOTALL)
CHECK_SH = re.compile(r"(?<![\w.-])check\.sh(?![\w.-])")
CHECK_SH_FLAGS = {"--quick", "--without-browser"}
# Where {tree} stands when a path word is resolved: the matrix puts each fault's tree at
# build/faults/<id>, so {tree}/../.. is the build folder of the tree it runs from.
FAULT_TREE = "/repo/build/faults/fault"
# The file that decides how each fuzz target builds and what ctest runs of it.
FUZZ_CMAKE = "fuzz/CMakeLists.txt"
# The files that decide what is built and how: CMake's lists, its modules and the presets.
BUILD_FILE_NAMES = {"cmakelists.txt", "cmakepresets.json", "cmakeuserpresets.json"}


def normal_name(name):
    """A file name as the disk reads it: resolved (./fuzz and fuzz/../fuzz are fuzz) and
    case-folded, since the Mac's disk ignores case."""
    return os.path.normpath(name).casefold()


def is_build_file(name):
    name = normal_name(name)
    return name.rsplit("/", 1)[-1] in BUILD_FILE_NAMES or name.endswith(".cmake")


def edits_of(fault):
    """Each edit a fault makes, its mutations then its inputs, the order inject() makes them
    in: the file as spelled, the files it changes (a folder's files for remove_files), the
    texts it takes out and puts in, and whether it is an input."""
    edits = [(mutation["file"], [mutation["file"]],
              [mutation.get("old", ""), mutation.get("new", "")], False)
             for mutation in fault.mutations]
    for spec in fault.inputs:
        changed, texts = [spec["file"]], []
        if spec["op"] == "remove_files":
            folder = fm.REPO_ROOT / spec["file"]
            if folder.is_dir():
                changed += [f"{spec['file']}/{entry.name}" for entry in sorted(folder.iterdir())]
        elif spec["op"] == "replace_text":
            texts = [spec.get("old", ""), spec.get("new", "")]
        elif spec["op"] == "json_set":
            texts = [json.dumps(spec.get("path")), json.dumps(spec.get("value"))]
        edits.append((spec["file"], changed, texts, True))
    return edits


def path_tokens(word, preset):
    """The pieces of a word that may be paths, lowercased, since the Mac's disk ignores case.
    {tree} is put in place, and {build} too where a piece climbs with .., and each piece is
    resolved, so that build/./fuzz and {tree}/../../fuzz read as the folders they are."""
    if ".." in word:
        word = word.replace("{build}", f"{FAULT_TREE}/build/{preset or 'none'}")
    word = word.replace("{tree}", FAULT_TREE)
    return [(os.path.normpath(token) if "/" in token else token).lower()
            for token in re.split(r"[\s'\"=,;:()\[\]]+", word) if token]


def program(word):
    """The program a word runs: its file name in lower case without a version, so that
    /usr/bin/python3.15 and PERL5.34 are python and perl."""
    return word if word.startswith("{") else re.sub(r"[\d.-]+$", "", Path(word).name.casefold())


def split_env(command):
    """The command with each argument of env's -S read as the words env makes of it, those
    split again where they hold another env -S. \\_ is a space there; a string with an open
    quote is split at its spaces."""
    words = []
    for at, word in enumerate(command):
        found = ENV_SPLIT.fullmatch(word)
        if not (found and "env" in map(program, command[:at])):
            words.append(word)
            continue
        text = found[1] or found[2]
        if not text:
            text = command[at + 1] if at + 1 < len(command) else ""
        text = text.replace("\\_", " ")
        try:
            split = shlex.split(text)
        except ValueError:
            split = text.split()
        words += [word] + split_env(split)
    return words


def runs_code_inline(command):
    """Whether a shell, Python or another interpreter in the command is given code inline,
    env -S's words read as words of the command."""
    command = split_env(command)
    for at, word in enumerate(command):
        letters, longs = INLINE_CODE.get(program(word), ("", ()))
        if letters and any(re.fullmatch(rf"-[A-Za-z]*[{letters}][A-Za-z]*", later)
                           or later.partition("=")[0] in longs
                           for later in command[at + 1:]):
            return True
    return False


def check_sh_problem(command):
    """What is wrong with how a command runs check.sh, or None. It is run only as
    [bash|sh] {tree}/scripts/check.sh, then --only NAME, --quick or --without-browser."""
    places = [at for at, word in enumerate(command) if CHECK_SH.search(word)]
    if not places:
        return None
    if not (places == [0] and command[0] == "{tree}/scripts/check.sh"
            or places == [1] and command[0] in {"bash", "sh"}
            and command[1] == "{tree}/scripts/check.sh"):
        return "runs check.sh in no form this rule knows"
    rest, chosen, at = command[places[0] + 1:], False, 0
    while at < len(rest):
        if rest[at] == "--only":
            if at + 1 == len(rest) or rest[at + 1].startswith("-"):
                return "gives check.sh an --only with no stage"
            chosen, at = True, at + 2
        elif rest[at] in CHECK_SH_FLAGS:
            chosen, at = chosen or rest[at] == "--quick", at + 1
        else:
            return f"gives check.sh {rest[at]!r}, not --only NAME, --quick or --without-browser"
    return None if chosen else "runs check.sh with no --only, so every stage, fuzz_smoke among them"


# The constants CMake's if() reads a variable holding as false, in any case; NOTFOUND and a
# value ending in -NOTFOUND are false too, but only in capitals. Any other value is true.
CMAKE_FALSE = {"0", "OFF", "NO", "FALSE", "N", "IGNORE", ""}


def cmake_true(value):
    """Whether CMake's if() reads a preset's value as true: a string, a JSON boolean or a typed
    {"type": ..., "value": ...}, false for CMAKE_FALSE's constants in any case and for NOTFOUND
    and a -NOTFOUND ending in capitals only. An absent value is false."""
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return False
    text = str(value)
    return not (text.upper() in CMAKE_FALSE or text == "NOTFOUND" or text.endswith("-NOTFOUND"))


def libfuzzer_presets(presets_text=None):
    """The configure presets that link libFuzzer (ITCH_FUZZ true, or fuzzer in the value of one
    of its cache variables, inherited or not), the test presets that run them, and the build
    folders they write, from CMakePresets.json."""
    if presets_text is None:
        presets_text = (fm.REPO_ROOT / "CMakePresets.json").read_text(encoding="utf-8")
    presets = json.loads(presets_text)
    configure = {preset["name"]: preset for preset in presets["configurePresets"]}

    def setting(name, key):
        preset = configure[name]
        if key in preset.get("cacheVariables", {}):
            return preset["cacheVariables"][key]
        parents = preset.get("inherits", [])
        for parent in [parents] if isinstance(parents, str) else parents:
            value = setting(parent, key)
            if value is not None:
                return value
        return None

    def cache_values(name):
        preset = configure[name]
        parents = preset.get("inherits", [])
        return [*preset.get("cacheVariables", {}).values(),
                *(value for parent in ([parents] if isinstance(parents, str) else parents)
                  for value in cache_values(parent))]

    fuzzing = {name for name in configure if cmake_true(setting(name, "ITCH_FUZZ"))
               or "fuzzer" in str(cache_values(name)).lower()}
    tests = {preset["name"] for preset in presets.get("testPresets", [])
             if preset.get("configurePreset") in fuzzing}
    return fuzzing, tests, {f"build/{name}" for name in fuzzing}


class CommittedFaults(unittest.TestCase):
    def test_every_committed_fault_loads_and_is_not_stale(self):
        faults = fm.load_faults(fm.REPO_ROOT / "scripts" / "faults")
        self.assertGreater(len(faults), 0)
        for fault in faults:
            self.assertIsNone(fm.find_stale(fault, fm.REPO_ROOT), fault.id)

    def test_no_cell_a_fault_file_gives_holds_a_tag(self):
        # What it breaks and Check that must catch it are not code-formatted on the page, where
        # a renderer would drop a <tmp> or any other text between angle brackets as a tag.
        for fault in fm.load_faults(fm.REPO_ROOT / "scripts" / "faults"):
            for text in (fault.breaks, fault.check):
                self.assertNotRegex(text, r"<[^>\s]*>", fault.id)

    def test_the_matrix_area_copies_every_file_a_fault_injects_into(self):
        # The test above runs again in the matrix area's copy, as that area's control, and a
        # file a fault edits or reads that the copy lacks fails it only hours into a full run.
        faults = fm.load_faults(fm.REPO_ROOT / "scripts" / "faults")
        trees = {fault.tree for fault in faults if fault.area == "matrix"}
        self.assertEqual(len(trees), 1)
        tree = trees.pop()
        for fault in faults:
            for name in [m["file"] for m in fault.mutations] + [i["file"] for i in fault.inputs]:
                inside = any(name == entry or name.startswith(entry.rstrip("/") + "/")
                             for entry in tree)
                self.assertTrue(inside, f"{fault.id}: {name} is not in the matrix area's tree")

    def test_a_presets_itch_fuzz_is_read_as_cmakes_if_reads_it(self):
        # For the rule below: ITCH_FUZZ true in any of CMake's spellings, a JSON boolean or the
        # typed form makes a libFuzzer preset; one of CMake's false constants, or none, does not.
        presets = json.loads((fm.REPO_ROOT / "CMakePresets.json").read_text(encoding="utf-8"))
        self.assertEqual(libfuzzer_presets(json.dumps(presets))[:2], ({"fuzz"}, {"fuzz-smoke"}))
        release = next(preset for preset in presets["configurePresets"]
                       if preset["name"] == "release")
        for value, linked in [("TRUE", True), ("1", True), (True, True), ("on", True),
                              ({"type": "BOOL", "value": "ON"}, True), ("y", True),
                              ("0.0", True), ("notfound", True), ("NotFound", True),
                              ("itch-notfound", True), ("OFF", False), (False, False),
                              ("0", False), ("", False), ("no", False), ("Ignore", False),
                              ("NOTFOUND", False), ("ITCH-NOTFOUND", False),
                              ({"type": "BOOL", "value": "OFF"}, False)]:
            release.setdefault("cacheVariables", {})["ITCH_FUZZ"] = value
            self.assertEqual("release" in libfuzzer_presets(json.dumps(presets))[0], linked,
                             value)

    def test_every_fuzz_search_counts_executions_and_reads_no_clock(self):
        # Held by the build. Only a build on a libFuzzer preset (the fuzz preset; read from
        # CMakePresets.json) has binaries that mutate, and every other build's fuzz binaries are
        # the standalone runner, which only replays. So a fault on a libFuzzer preset runs a
        # search and nothing else, and a search runs only there. Every word of a command that
        # names a fuzz target (a fuzz/fuzz_*.cpp, read whole and in any case, so fuzz_mold is not
        # seen in fuzz_mold_feed and FUZZ_MOLD is fuzz_mold) must be in one of three forms:
        #   A search: the command is {build}/fuzz/<target>, the flags SEARCH_FLAGS allows, then
        #   exactly the output corpus {build}/fuzz/corpus/<target> and the seeds
        #   {tree}/fuzz/corpus/<target>. It needs one -seed from 1 to 2^32 - 1, -runs from the
        #   floor to 2^31 - 1, -reload=0, and a timeout the count fits in at a third of the
        #   target's slowest rate, so a slow machine takes longer and never turns a find into
        #   undetected.
        #   A replay: ctest --preset <p> -R ^corpus_<target>$, the standalone runner, which runs
        #   the target once on each committed seed with no mutation, so no clock decides what runs.
        #   A corpus path, {build} or {tree}/fuzz/corpus/<target>[/<file>]: data, not a binary.
        # Outside a search, no word runs a {build}/fuzz/ binary, starts the clock-bound smoke run
        # (CLOCK_WORDS), builds libFuzzer in (LIBFUZZER_BUILD), names a libFuzzer preset after
        # --preset or as --preset=, or names a libFuzzer build's folder, read as a resolved path
        # in any case. No program INLINE_CODE lists, named in any case and with or without a
        # version, is given code inline by a flag it lists there, the words env -S makes of its
        # argument read as words of the command; and check.sh runs only in its direct form with
        # its stages named. A fault's edits are read too, its mutations then its inputs in the
        # order they are made, each file named as the disk reads it (resolved and case-folded):
        # no input edits a build file (a CMakeLists.txt, a .cmake file or the presets) or
        # removes the files of a folder that holds one; nothing edits fuzz/CMakeLists.txt; no
        # text an edit takes out or puts in (a replace_text's, a json_set's path and value)
        # spells a clock word, a libFuzzer build word or a libFuzzer build's folder, but in
        # edits of scripts/faults/ and of Markdown pages; and with all of the fault's mutations
        # of CMakePresets.json made in order, the presets can be read (Python's json, which
        # refuses a byte-order mark CMake reads past, and every preset they inherit from found)
        # and give libFuzzer to no other preset: none has ITCH_FUZZ true, as CMake's if() reads
        # it (anything but absent, 0, OFF, NO, FALSE, N, IGNORE or the empty string, in any case,
        # or NOTFOUND or a value ending in -NOTFOUND, in capitals), or fuzzer in the value of a
        # cache variable, its own or inherited.
        # The rule fails closed, so it refuses some faults that would be honest, each with a
        # message that names what it refused: any edit of fuzz/CMakeLists.txt, such as one that
        # drops a target's registration to show its replay going missing, and any edit whose
        # text spans a clock word or a libFuzzer build word, such as max_total_time in
        # fuzz_report.py, fuzz_smoke or fuzz-smoke in check.sh, or ITCH_FUZZ in CMakeLists.txt
        # or cmake/ItchOptions.cmake; and check.sh run by any path but {tree}/scripts/check.sh.
        # It refuses no committed fault.
        # What the rule cannot see: a program the command runs, a repository script or binary
        # as the tree holds it after the fault's edits, that itself builds or runs a libFuzzer
        # binary or starts the smoke run; a libFuzzer binary, build or preset reached by a
        # spelling these patterns do not list (a name put together at run time, a link, an
        # environment variable); code given inline to a program INLINE_CODE does not list (awk,
        # say) or by a flag it does not list for that program (perl -M, node --import, say); an
        # edit of a fuzz target's source, or of the code it builds from, that changes libFuzzer's
        # flags or reads the clock when the binary runs (an LLVMFuzzerInitialize that adds
        # -max_total_time to argv, its name split across two string literals, say); and
        # an edit that turns libFuzzer on or starts the smoke run without spelling any of these
        # words in the text it takes out or puts in: a mutation of CMakePresets.json that puts
        # fuzzer in a preset's environment in a spelling these patterns do not list (a JSON
        # escape, fuzz\u0065r, or a preset macro, $env{NAME}), a mutation of another build file
        # than fuzz/CMakeLists.txt and CMakePresets.json (the ITCH_FUZZ option's default turned
        # from OFF to ON, say), an edit, by mutation or input, of a file that is not a build file
        # (a script, or a file a build file reads), an input's byte edit (flip_byte, truncate,
        # delete_bytes, duplicate_bytes), whose bytes it does not read as text, and any edit of
        # scripts/faults/ or of a Markdown page.
        targets = {path.stem for path in (fm.REPO_ROOT / "fuzz").glob("fuzz_*.cpp")}
        self.assertGreaterEqual(len(targets), 9)
        presets_text = (fm.REPO_ROOT / "CMakePresets.json").read_text(encoding="utf-8")
        fuzzing, fuzz_tests, fuzz_folders = libfuzzer_presets(presets_text)
        self.assertEqual((fuzzing, fuzz_tests), ({"fuzz"}, {"fuzz-smoke"}))
        mentions = {name: re.compile(rf"(?<![A-Za-z0-9_]){name}(?![A-Za-z0-9_])")
                    for name in targets}
        folders = [re.compile(rf"(?<![\w-]){re.escape(folder)}(?![\w-])")
                   for folder in fuzz_folders]
        corpus = re.compile(r"\{(?:build|tree)\}/fuzz/corpus/(fuzz_\w+)(?:/[^/]+)?")
        searches = 0
        for fault in fm.load_faults(fm.REPO_ROOT / "scripts" / "faults"):
            command = fault.command
            preset = fault.build["preset"] if fault.build else None
            replay = (len(command) == 5 and command[:2] == ["ctest", "--preset"]
                      and command[3] == "-R")
            search = None
            for at, word in enumerate(command):
                for name in sorted(name for name in targets if mentions[name].search(word.lower())):
                    if at == 0 and word == f"{{build}}/fuzz/{name}":
                        search = name
                    elif not (corpus.fullmatch(word) and corpus.fullmatch(word).group(1) == name
                              or replay and at == 4 and word == f"^corpus_{name}$"):
                        self.fail(f"{fault.id}: {word!r} names fuzz target {name} in no form "
                                  "this rule knows")
                if "{build}/fuzz/" in word and not (
                        at == 0 and word in {f"{{build}}/fuzz/{name}" for name in targets}
                        or corpus.fullmatch(word)
                        or word == "-artifact_prefix=" + SEARCH_FLAGS["-artifact_prefix"]):
                    self.fail(f"{fault.id}: {word!r} runs a fuzz binary in no form this rule "
                              "knows")
                if any(clock in word.lower() for clock in CLOCK_WORDS):
                    self.fail(f"{fault.id}: {word!r} starts a fuzz run that stops on the clock")
                if LIBFUZZER_BUILD.search(word):
                    self.fail(f"{fault.id}: {word!r} builds libFuzzer in outside a search")
                if (at > 0 and command[at - 1] == "--preset" and word in fuzzing | fuzz_tests
                        or any(word == f"--preset={name}" for name in fuzzing | fuzz_tests)):
                    self.fail(f"{fault.id}: {word!r} names a libFuzzer build outside a search")
                if any(folder.search(token) for token in path_tokens(word, preset)
                       for folder in folders):
                    self.fail(f"{fault.id}: {word!r} names a libFuzzer build's folder outside "
                              "a search")
            if runs_code_inline(command):
                self.fail(f"{fault.id}: gives code inline, where this rule cannot read its words")
            problem = check_sh_problem(command)
            if problem:
                self.fail(f"{fault.id}: {problem}")
            mutated = presets_text
            for name, changed, texts, is_input in edits_of(fault):
                kind, normal = "an input" if is_input else "a mutation", normal_name(name)
                for each in changed:
                    if is_input and is_build_file(each):
                        self.fail(f"{fault.id}: an input edits {each}, a build file, which only "
                                  "a mutation this rule reads may change")
                if normal.startswith("scripts/faults/") or normal.endswith(".md"):
                    continue
                if normal == normal_name(FUZZ_CMAKE):
                    self.fail(f"{fault.id}: a mutation of {FUZZ_CMAKE} changes how a fuzz target "
                              "builds and what ctest runs of it")
                for text in texts:
                    for clock in CLOCK_WORDS:
                        if clock in text.lower():
                            self.fail(f"{fault.id}: {kind} of {name} spells {clock!r}, which "
                                      "starts a fuzz run that stops on the clock")
                    found = LIBFUZZER_BUILD.search(text)
                    if found:
                        self.fail(f"{fault.id}: {kind} of {name} spells {found[0]!r}, which "
                                  "builds libFuzzer in")
                    if any(folder.search(token) for token in path_tokens(text, preset)
                           for folder in folders):
                        self.fail(f"{fault.id}: {kind} of {name} names a libFuzzer build's "
                                  "folder")
                if normal == "cmakepresets.json" and texts[0]:
                    mutated = mutated.replace(texts[0], texts[1])
            try:
                after = libfuzzer_presets(mutated)[:2]
            except Exception as error:  # noqa: BLE001  (any presets it cannot follow fail)
                self.fail(f"{fault.id}: its mutations of CMakePresets.json, made in order, leave "
                          f"presets this rule cannot read ({type(error).__name__})")
            if after != (fuzzing, fuzz_tests):
                self.fail(f"{fault.id}: its mutations of CMakePresets.json, made in order, make "
                          f"{sorted(after[0] | after[1])} the libFuzzer presets")
            if preset in fuzzing and search is None:
                self.fail(f"{fault.id}: a fault on the {preset} preset runs a search and "
                          "nothing else")
            if search is None:
                continue
            self.assertIn(preset, fuzzing, f"{fault.id}: a search runs only on a libFuzzer "
                                           "preset, where its binary mutates")
            searches += 1
            self.assertIn(search, FUZZ_SEARCHES, f"{fault.id}: no floor for {search} here")
            floor, rate = FUZZ_SEARCHES[search]
            flags = [word for word in command[1:] if word.startswith("-")]
            self.assertEqual([word for word in command[1:] if not word.startswith("-")],
                             [f"{{build}}/fuzz/corpus/{search}", f"{{tree}}/fuzz/corpus/{search}"],
                             f"{fault.id}: a search reads its output corpus and its seeds, no more")
            values = {}
            for flag in flags:
                name, _, value = flag.partition("=")
                self.assertIn(name, SEARCH_FLAGS,
                              f"{fault.id}: {flag} is not a flag a fuzz search may take")
                self.assertNotIn(name, values, f"{fault.id}: {name} given twice")
                values[name] = value
            self.assertEqual(REQUIRED_SEARCH_FLAGS - set(values), set(),
                             f"{fault.id}: a search needs -seed, -runs and -reload")
            for name, fixed in SEARCH_FLAGS.items():
                if fixed is not None and name in values:
                    self.assertEqual(values[name], fixed, f"{fault.id}: {name} must be {fixed}")
            self.assertRegex(values["-seed"], r"^[1-9][0-9]*$",
                             f"{fault.id}: -seed must be a fixed seed of at least 1")
            self.assertLessEqual(int(values["-seed"]), MOST_SEED,
                                 f"{fault.id}: -seed above {MOST_SEED} wraps in libFuzzer's "
                                 "unsigned int, and 2^32 is 0 there, a seed from the clock")
            self.assertRegex(values["-runs"], r"^[0-9]+$", f"{fault.id}: -runs=N, N a count")
            runs = int(values["-runs"])
            self.assertGreaterEqual(runs, floor, f"{fault.id}: -runs below {search}'s floor")
            self.assertLessEqual(runs, MOST_RUNS,
                                 f"{fault.id}: -runs above {MOST_RUNS} wraps in libFuzzer's int, "
                                 "and 2^32 - 1 is -1 there, no limit")
            self.assertGreaterEqual(fault.timeout, 3 * runs / rate,
                                    f"{fault.id}: timeout too short for -runs={runs}")
        # Seven when this test was written; every one added since is held to the same rule.
        self.assertGreaterEqual(searches, 7, "the faults hold fewer searches than the seven this "
                                "rule was written with")

    def test_a_tool_that_only_fails_detects_no_tool_fault(self):
        # Each mm-select and mm-cli fault breaks one rule of its tool; a tool that just exits 1
        # breaks every case, and its output must match none of their signatures.
        faults = [fault for fault in fm.load_faults(fm.REPO_ROOT / "scripts" / "faults")
                  if fault.id.startswith(("mm-select-", "mm-cli-"))]
        # Ten when this test was written; every one added since is held to the same rule.
        self.assertGreaterEqual(len(faults), 10)
        broken = "/usr/bin/false" if Path("/usr/bin/false").exists() else "/bin/false"
        with tempfile.TemporaryDirectory(dir=SCRATCH) as scratch:
            outputs = {}
            oracle = str(fm.REPO_ROOT / "tests" / "fixtures" / "oracle")
            for prefix, script, extra in (("mm-select-", "test_select_cli.py", scratch),
                                          ("mm-cli-", "test_mm_cli.py", oracle)):
                done = subprocess.run([sys.executable, "-B", str(fm.REPO_ROOT / "tests" / script),
                                       broken, extra], capture_output=True, text=True,
                                      check=False, timeout=120)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                outputs[prefix] = done.stdout + done.stderr
        for fault in faults:
            output = outputs["mm-select-" if fault.id.startswith("mm-select-") else "mm-cli-"]
            self.assertNotEqual(fm.judge(fault, 1, output)[0], fm.DETECTED, fault.id)

    def test_the_six_required_parser_faults_exist(self):
        ids = {fault.id for fault in fm.load_faults(fm.REPO_ROOT / "scripts" / "faults")}
        required = {"parser-field-offset", "parser-read-be48-eight-bytes",
                    "parser-length-table-entry", "parser-truncated-frame-check-removed",
                    "parser-unknown-type-not-skipped", "parser-byte-order"}
        self.assertEqual(required - ids, set())


if __name__ == "__main__":
    unittest.main()
