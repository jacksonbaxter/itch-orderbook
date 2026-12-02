#!/usr/bin/env python3
"""Shows every check failing on a fault injected for it.

A check that cannot fail proves nothing. Each fault here breaks one thing on purpose,
in a scratch copy of the tree, and names the check that must catch it. A fault passes
only if that check fails with the expected signature. The verdicts are:

    detected         the check failed and printed the signature. The only pass.
    undetected       the check passed on the broken tree.
    wrong-signature  the check failed some other way, a crash included.
    timeout          the check did not finish.
    stale            a mutation's old text does not occur exactly once, or an input
                     mutation changes nothing, so the fault no longer injects anything.
                     Each is tried on the text the ones before it left, as they are
                     applied, so a later edit an earlier one disturbed is stale too.
    build-error      the mutant did not build. This is not a detection. Faults aimed
                     at the compiler build in their command, with empty build targets.
    not-run          a control failed, so no mutant was run.

Before any mutant runs, each distinct command runs on a clean copy of its fault's own
tree and must pass without printing the signature. A failed control fails the whole run.

Adding an area means adding scripts/faults/<area>.json:

    {
      "area": "<the file's stem>",
      "tree": ["paths to copy"],           optional, default DEFAULT_TREE
      "faults": [{
        "id": "unique-across-all-areas",
        "breaks": "what the fault breaks",
        "check": "the check that must catch it",
        "mutations": [{"file": "...", "old": "exact text", "new": "..."}],
        "inputs": [{"file": "...", "op": "flip_byte", "offset": 11}],
        "build": {"preset": "release", "targets": ["test_wire"], "gtest": true},
        "command": ["{build}/tests/test_wire"],
        "expect": {"signature": "regex", "exit": 1},
        "timeout": 300,
        "system": "Linux"                  optional: run only on this platform.system()
      }]
    }

mutations and inputs may be used together, and at least one is required. build is
optional. expect.exit is optional and defaults to any non-zero exit. A fault with a system
breaks code that only that system builds or runs, such as the Linux receive modes: on any
other host it is checked for staleness, then listed as other-host and left out of the count,
and it is run on a host of its own system with --area. A fault is never given a system to
keep it from running where it can run. Commands run in
the tree copy, with {tree}, {build} and {python} substituted. Input ops are flip_byte
(offset, mask), truncate (size, negative counts from the end), delete_bytes (offset,
length), duplicate_bytes (offset, length), json_set (path, value), replace_text (old,
new, which must occur exactly once) and remove_files.

    fault_matrix.py --list
    fault_matrix.py [--only ID] [--area NAME] [--log-dir DIR] [--out FILE] [--keep]

It needs git. Every command and control runs with git's repository-location variables cleared,
and only git can list them (scripts/git_env.py); git also gives the report its commit. Where
git cannot give that list, as on a machine without git, the run stops with exit 2 before it
copies the tree or starts any command, after it has checked each selected fault for staleness.
--list needs no git. A run in which no fault is left to run, every one selected being stale or
for another system, needs git only with --out, for the report's commit; where git cannot give
the list then, that run too stops with exit 2 and writes no report.

--out writes the report, the page that results/fault_matrix.md holds. Every run that gets as far
as its faults' verdicts, by id or whole, with --out or without, composes that page and reads it
with scripts/results_table.py's own code, as that script reads the file (page_refusal()), before
it reports success. A page that reading would refuse fails the run with exit 3 and a message
that gives the refusal and names each line holding a verdict mark, a table row by its fault. No
page is written then, neither over an existing one nor anywhere else. Without --out the composed
page's commit line reads unasked, since git gives it only with --out.

In the page every text cell of a row (What it breaks, Check that must catch it, Injected in and
Signature seen), and each control failure line, is on one line: each run of white space is one
space, each | is written \\|, each * \\* (so that no ** of a verdict mark stands in it) and each
backtick '. Signature seen gives the text the signature matched, or the reason no match counts,
and shows at most SHOWN (400) characters of it: a longer text shows its first and its last
SHOWN // 2, with the number of characters left out marked between them. The signature is still
matched against the whole output; only the cell is cut.

Exit codes: 0 every selected fault this host's system can run detected and every control
passed, 1 otherwise, a run in which no fault ran included (every one selected stale or for
another system), 2 the definitions could not be used, or git could not give the list of its
repository-location variables, 3 results_table.py would refuse the page the run composed,
whatever else the run found; no page is written then.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import git_env  # noqa: E402
import results_table  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
# check.sh's ITCH_CHECK_JOBS, never more than 6, so that a run outside check.sh can use fewer.
MAX_JOBS = max(1, min(6, int(os.environ.get("ITCH_CHECK_JOBS", "6"))))
DEFAULT_TIMEOUT = 300
DEFAULT_TREE = ("CMakeLists.txt", "CMakePresets.json", ".clang-tidy", ".github", "cmake", "include",
                "src", "tests", "tools", "fuzz", "bench", "scripts", "BENCHMARKS.md")
GTEST_LIBRARY = "lib/libgtest.a"

DETECTED = "detected"
UNDETECTED = "undetected"
WRONG_SIGNATURE = "wrong-signature"
TIMEOUT = "timeout"
STALE = "stale"
BUILD_ERROR = "build-error"
NOT_RUN = "not-run"
OTHER_HOST = "other-host"
SYSTEMS = ("Linux", "Darwin")

# The page --out writes: the file results_table.py reads it as, and the most characters of a
# match, or of a detail, that a row's Signature seen cell shows. A longer one shows its first and
# last SHOWN // 2 with the number of characters left out between them. Only the cell is cut: the
# signature is matched against the whole output. The page states the bound in words, which
# gate_numbers.py does not read as a figure; a test holds the two together.
REPORT_NAME = "fault_matrix.md"
SHOWN = 400
SHOWN_WORDS = ("four hundred", "two hundred")
# The commit line of the page a run without --out checks: git is asked for it only with --out.
UNASKED = "unasked, as this run writes no page"

ID_FORMAT = re.compile(r"[a-z0-9][a-z0-9-]*")
REQUIRED_KEYS = {"id", "breaks", "check", "command", "expect"}
ALLOWED_KEYS = REQUIRED_KEYS | {"mutations", "inputs", "build", "timeout", "system"}


class DefinitionError(Exception):
    """A fault file cannot be used as written."""


@dataclass
class Fault:
    id: str
    area: str
    breaks: str
    check: str
    command: list
    signature: str
    exit_code: int | None
    mutations: list
    inputs: list
    build: dict | None
    timeout: int
    tree: tuple
    system: str | None = None
    status: str = ""
    detail: str = ""
    exit_seen: int | None = None
    matched: str = ""
    seconds: float = 0.0


@dataclass
class Control:
    command: list
    build: dict | None
    timeout: int
    tree: tuple
    faults: list = field(default_factory=list)


def require(condition, message):
    if not condition:
        raise DefinitionError(message)


def parse_fault(raw, area, tree, source):
    where = f"{source}: fault {raw.get('id', '<no id>')}"
    missing = REQUIRED_KEYS - raw.keys()
    require(not missing, f"{where}: missing {sorted(missing)}")
    unknown = raw.keys() - ALLOWED_KEYS
    require(not unknown, f"{where}: unknown keys {sorted(unknown)}")
    require(ID_FORMAT.fullmatch(raw["id"]), f"{where}: bad id")

    mutations = raw.get("mutations", [])
    inputs = raw.get("inputs", [])
    require(mutations or inputs, f"{where}: injects nothing")
    for mutation in mutations:
        require(mutation.keys() == {"file", "old", "new"}, f"{where}: bad mutation keys")
        require(mutation["old"] != mutation["new"], f"{where}: mutation changes nothing")
    for spec in inputs:
        require({"file", "op"} <= spec.keys(), f"{where}: bad input keys")
        require(spec["op"] in INPUT_OPS or spec["op"] == "remove_files",
                f"{where}: unknown input op {spec['op']}")

    expect = raw["expect"]
    require(isinstance(expect, dict) and expect.get("signature"), f"{where}: no signature")
    require(expect.keys() <= {"signature", "exit"}, f"{where}: bad expect keys")
    try:
        re.compile(expect["signature"])
    except re.error as error:
        raise DefinitionError(f"{where}: bad signature: {error}") from error

    build = raw.get("build")
    if build is not None:
        require(build.keys() <= {"preset", "targets", "gtest"} and "preset" in build,
                f"{where}: bad build keys")
    command = raw["command"]
    require(command and all(isinstance(word, str) for word in command), f"{where}: bad command")
    require(build is not None or not any("{build}" in word for word in command),
            f"{where}: {{build}} needs a build")
    system = raw.get("system")
    require(system is None or system in SYSTEMS, f"{where}: system must be one of {SYSTEMS}")

    return Fault(id=raw["id"], area=area, breaks=raw["breaks"], check=raw["check"],
                 command=command, signature=expect["signature"], exit_code=expect.get("exit"),
                 mutations=mutations, inputs=inputs, build=build,
                 timeout=raw.get("timeout", DEFAULT_TIMEOUT), tree=tree, system=system)


def load_faults(faults_dir):
    faults = []
    seen = set()
    for path in sorted(Path(faults_dir).glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as error:
            raise DefinitionError(f"{path.name}: {error}") from error
        require(document.get("area") == path.stem, f"{path.name}: area must be {path.stem}")
        unknown = document.keys() - {"area", "tree", "faults"}
        require(not unknown, f"{path.name}: unknown keys {sorted(unknown)}")
        tree = tuple(document.get("tree", DEFAULT_TREE))
        for raw in document.get("faults", []):
            fault = parse_fault(raw, path.stem, tree, path.name)
            require(fault.id not in seen, f"{path.name}: duplicate id {fault.id}")
            seen.add(fault.id)
            faults.append(fault)
    return faults


def flip_byte(data, spec):
    offset = spec["offset"]
    require(offset < len(data), f"flip_byte: offset {offset} beyond {len(data)} bytes")
    return data[:offset] + bytes([data[offset] ^ spec.get("mask", 0x01)]) + data[offset + 1:]


def truncate(data, spec):
    return data[:spec["size"]]


def delete_bytes(data, spec):
    return data[:spec["offset"]] + data[spec["offset"] + spec["length"]:]


def json_set(data, spec):
    document = json.loads(data)
    node = document
    for key in spec["path"][:-1]:
        node = node[key]
    require(spec["path"][-1] in node, f"json_set: no key {spec['path'][-1]}")
    node[spec["path"][-1]] = spec["value"]
    return json.dumps(document, indent=2).encode("utf-8") + b"\n"


def duplicate_bytes(data, spec):
    offset, length = spec["offset"], spec["length"]
    return data[:offset + length] + data[offset:offset + length] + data[offset + length:]


def replace_text(data, spec):
    old = spec["old"].encode("utf-8")
    require(data.count(old) == 1, f"replace_text: {spec['old']!r} is not there exactly once")
    return data.replace(old, spec["new"].encode("utf-8"))


INPUT_OPS = {
    "flip_byte": flip_byte,
    "truncate": truncate,
    "delete_bytes": delete_bytes,
    "duplicate_bytes": duplicate_bytes,
    "json_set": json_set,
    "replace_text": replace_text,
}


def find_stale(fault, root):
    """Why this fault no longer injects what it says, or None. Each mutation and input is
    tried on the text as the ones before it left it, the order inject() applies them in."""
    texts = {}

    def current(name):
        if name not in texts:
            texts[name] = (root / name).read_bytes()
        return texts[name]

    for mutation in fault.mutations:
        path = root / mutation["file"]
        if not path.is_file():
            return f"{mutation['file']} does not exist"
        text = current(mutation["file"]).decode("utf-8")
        count = text.count(mutation["old"])
        if count != 1:
            earlier = "" if text == path.read_text(encoding="utf-8") else ", after the edits before it"
            return f"{mutation['file']}: old text occurs {count} times, not once{earlier}"
        texts[mutation["file"]] = text.replace(mutation["old"], mutation["new"]).encode("utf-8")
    for spec in fault.inputs:
        path = root / spec["file"]
        if not path.exists():
            return f"{spec['file']} does not exist"
        if spec["op"] == "remove_files":
            if not path.is_dir() or not any(path.iterdir()):
                return f"{spec['file']} has nothing to remove"
            continue
        data = current(spec["file"])
        try:
            changed = INPUT_OPS[spec["op"]](data, spec)
        except (DefinitionError, KeyError, ValueError, IndexError, TypeError) as error:
            return f"{spec['file']}: {spec['op']} cannot apply: {error!r}"
        if changed == data:
            return f"{spec['file']}: {spec['op']} changes nothing"
        texts[spec["file"]] = changed
    return None


def copy_tree(root, destination, tree):
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    # docs/local/ is the demo's gitignored extract and engine, never part of a tree under test.
    page = shutil.ignore_patterns("__pycache__", "*.pyc", "local")
    for name in tree:
        source = root / name
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=page if name == "docs" else ignore,
                            symlinks=True)
        else:
            shutil.copy2(source, target)


def inject(fault, tree):
    for mutation in fault.mutations:
        path = tree / mutation["file"]
        path.write_text(path.read_text(encoding="utf-8").replace(mutation["old"], mutation["new"]),
                        encoding="utf-8")
    for spec in fault.inputs:
        path = tree / spec["file"]
        if spec["op"] == "remove_files":
            for entry in path.iterdir():
                entry.unlink()
        else:
            path.write_bytes(INPUT_OPS[spec["op"]](path.read_bytes(), spec))


SANITIZER_OPTIONS = ("ASAN_OPTIONS", "UBSAN_OPTIONS", "TSAN_OPTIONS")


def symbolizer_for(compiler):
    """The llvm-symbolizer in the compiler's directory, or "" when there is none there."""
    found = shutil.which(compiler) if compiler else None
    if not found:
        return ""
    candidate = Path(found).parent / "llvm-symbolizer"
    return str(candidate) if candidate.is_file() else ""


def command_environment(environ=None, system=None):
    """The environment every command runs in. On macOS each sanitizer's options name the
    llvm-symbolizer beside $CXX, after whatever they held, as cmake/ItchSanitizerTests.cmake
    does for ctest: the default there is the system symbolizer, which may wait on a system
    authorization dialog, so a fuzz target or sanitizer binary run directly would stall. An
    empty path, where there is no llvm-symbolizer, turns the external symbolizer off. git's
    repository-location variables are left out (scripts/git_env.py), so that no command, control
    or build acts on the repository of a git hook the matrix was started from."""
    env = git_env.environment(os.environ if environ is None else environ)
    if (system or platform.system()) != "Darwin":
        return env
    path = symbolizer_for(env.get("CXX", "c++"))
    for name in SANITIZER_OPTIONS:
        env[name] = env.get(name, "") + ":external_symbolizer_path=" + path
    return env


def run_logged(command, cwd, log, timeout):
    """Runs a command with its output going to log. Returns (exit, output), exit None on timeout."""
    with open(log, "a", encoding="utf-8", errors="replace") as out:
        out.write(f"$ {' '.join(command)}\n")
        out.flush()
        start = out.tell()
    with open(log, "ab") as out:
        process = subprocess.Popen(command, cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, start_new_session=True,
                                   env=command_environment())
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            code = None
    with open(log, "rb") as produced:
        produced.seek(start)
        output = produced.read().decode("utf-8", errors="replace")
    with open(log, "a", encoding="utf-8") as out:
        out.write(f"\n[exit {code}]\n")
    return code, output


def substitute(command, tree, build):
    replaced = []
    for word in command:
        word = word.replace("{tree}", str(tree)).replace("{python}", sys.executable)
        if build:
            word = word.replace("{build}", str(tree / "build" / build["preset"]))
        replaced.append(word)
    return replaced


def ensure_gtest(root, preset, log):
    """Builds the pinned GoogleTest once in build/<preset>, for every scratch build to link."""
    if (root / "build" / preset / GTEST_LIBRARY).is_file():
        return True
    for command in (["cmake", "--preset", preset],
                    ["cmake", "--build", "--preset", preset, "--target", "gtest", "gtest_main",
                     "--parallel", str(MAX_JOBS)]):
        code, _ = run_logged(command, root, log, DEFAULT_TIMEOUT)
        if code != 0:
            return False
    return True


def build_tree(root, tree, build, targets, log):
    """Configures and builds one tree. Returns an error text, or None."""
    if build is None:
        return None
    preset = build["preset"]
    configure = ["cmake", "--preset", preset]
    if build.get("gtest", True):
        if not ensure_gtest(root, preset, log):
            return f"could not build GoogleTest for preset {preset}"
        configure.append(f"-DITCH_PREBUILT_DEPS={root / 'build' / preset}")
    code, _ = run_logged(configure, tree, log, DEFAULT_TIMEOUT)
    if code != 0:
        return f"configure exited {code}"
    if targets:
        command = ["cmake", "--build", "--preset", preset, "--parallel", str(MAX_JOBS),
                   "--target", *targets]
        code, _ = run_logged(command, tree, log, DEFAULT_TIMEOUT)
        if code != 0:
            return f"build exited {code}"
    return None


def group_controls(faults):
    controls = {}
    for fault in faults:
        preset = fault.build["preset"] if fault.build else None
        key = (json.dumps(fault.command), preset, fault.tree)
        if key not in controls:
            controls[key] = Control(command=fault.command, build=fault.build, timeout=fault.timeout,
                                    tree=fault.tree)
        controls[key].faults.append(fault)
    return list(controls.values())


def run_tree_controls(root, tree, controls, log):
    """Builds one clean tree and runs the controls that use it. Returns the failures as text."""
    copy_tree(root, tree, controls[0].tree)
    wanted = {}
    for control in controls:
        if control.build:
            preset = control.build["preset"]
            wanted.setdefault(preset, {"build": control.build, "targets": set()})
            wanted[preset]["targets"].update(
                target for fault in control.faults for target in fault.build.get("targets", []))
    failures = []
    for preset, spec in wanted.items():
        error = build_tree(root, tree, spec["build"], sorted(spec["targets"]), log)
        if error:
            failures.append(f"preset {preset}: {error}")
    if failures:
        return failures

    for control in controls:
        command = substitute(control.command, tree, control.build)
        code, output = run_logged(command, tree, log, control.timeout)
        shown = " ".join(control.command)
        if code != 0:
            failures.append(f"{shown}: exited {code} on the clean tree")
        for fault in control.faults:
            if re.search(fault.signature, output, re.MULTILINE):
                failures.append(f"{fault.id}: signature appears on the clean tree")
    return failures


def run_controls(root, build_root, faults, log_dir):
    """Runs each distinct command on a clean copy of its own tree, the one its mutants get.
    A union of the trees would let a fault pass on a tree that fails before it is broken.
    Returns the number of controls and the failures as text."""
    controls = group_controls(faults)
    log = log_dir / "_control.log"
    log.write_text("", encoding="utf-8")
    failures = []
    for index, tree in enumerate(sorted({control.tree for control in controls})):
        failures += run_tree_controls(root, build_root / "_control" / str(index),
                                      [control for control in controls if control.tree == tree],
                                      log)
    print(f"control: {len(controls)} commands, {len(failures)} failures", flush=True)
    return len(controls), failures


def judge(fault, code, output):
    if code is None:
        return TIMEOUT, f"no result in {fault.timeout} s"
    if code == 0:
        return UNDETECTED, "the check passed on the broken tree"
    match = re.search(fault.signature, output, re.MULTILINE)
    if match is None:
        return WRONG_SIGNATURE, f"exited {code} without the signature"
    if fault.exit_code is not None and code != fault.exit_code:
        return WRONG_SIGNATURE, f"exited {code}, wanted {fault.exit_code}"
    fault.matched = match.group(0)
    return DETECTED, ""


def run_fault(fault, root, build_root, log_dir, keep):
    started = time.monotonic()
    tree = build_root / fault.id
    log = log_dir / f"{fault.id}.log"
    log.write_text(f"fault {fault.id}: {fault.breaks}\ncheck: {fault.check}\n", encoding="utf-8")
    copy_tree(root, tree, fault.tree)
    inject(fault, tree)
    targets = fault.build.get("targets", []) if fault.build else []
    error = build_tree(root, tree, fault.build, targets, log)
    if error:
        fault.status, fault.detail = BUILD_ERROR, error
    else:
        command = substitute(fault.command, tree, fault.build)
        code, output = run_logged(command, tree, log, fault.timeout)
        fault.exit_seen = code
        fault.status, fault.detail = judge(fault, code, output)
    fault.matched = fault.matched.replace(str(tree), "<tree>")
    fault.seconds = time.monotonic() - started
    if not keep:
        shutil.rmtree(tree, ignore_errors=True)


def table_text(text):
    """Text as one line of a table cell: each run of white space, newlines included, as one
    space, each | as \\|, each * as \\*, so that no two stand together as a verdict mark's **,
    and each backtick as '."""
    return (" ".join(text.split()).replace("|", "\\|").replace("*", "\\*")
            .replace("`", "'"))


def excerpt(text):
    """A Signature seen cell: the text through table_text(), whole when it has at most SHOWN
    characters; else its first and last SHOWN // 2, each through table_text(), with the number
    of characters left out marked between them ("1 character", "2 characters")."""
    if len(text) <= SHOWN:
        return table_text(text)
    half = SHOWN // 2
    left_out = len(text) - 2 * half
    unit = "character" if left_out == 1 else "characters"
    return (f"{table_text(text[:half])} [... {left_out} {unit} left out ...] "
            f"{table_text(text[-half:])}")


def describe_injection(fault):
    places = [mutation["file"] for mutation in fault.mutations]
    places += [f"{spec['file']} ({spec['op']})" for spec in fault.inputs]
    return ", ".join(sorted(set(places)))


def git_description(root):
    try:
        commit = git_env.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, check=True,
                             capture_output=True, text=True).stdout.strip()
        status = git_env.run(["git", "status", "--porcelain", "--", *DEFAULT_TREE], cwd=root,
                             check=True, capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"
    return f"{commit}, with uncommitted changes" if status else commit


def compiler_description():
    compiler = os.environ.get("CXX", "c++")
    try:
        text = subprocess.run([compiler, "--version"], check=True, capture_output=True,
                              text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"
    return text.splitlines()[0].split(" (")[0]


def report_text(commit, faults, selection, control_count, control_failures):
    """The page, as --out writes it."""
    passed = sum(fault.status == DETECTED for fault in faults)
    elsewhere = [fault for fault in faults if fault.status == OTHER_HOST]
    run_here = len(faults) - len(elsewhere)
    whole, half = SHOWN_WORDS
    lines = [
        "# Fault matrix",
        "",
        "Generated by `scripts/fault_matrix.py`. Do not edit by hand. Raw logs are not committed.",
        "",
        "Each row breaks one thing on purpose in a scratch copy of the tree. A row passes only",
        "if the named check fails with the expected signature. Before any mutant runs, every",
        "command must pass on a clean copy without printing its signature.",
        "",
        "Every text cell of a row (What it breaks, Check that must catch it, Injected in and",
        "Signature seen), and each control failure line, is written on one line, with each run of",
        "white space as one space, each `|` as `\\|`, each `*` as `\\*` and each backtick as `'`;",
        "inside a code-formatted cell, `\\*` shows as written. Signature seen gives the text the",
        f"signature matched, or the reason no match counts. Where that text is over {whole}",
        f"characters long, the cell gives its first {half} and its last {half}, with the",
        "number of characters left out marked between them. The signature is matched against the",
        "whole output; only the cell is cut.",
        "",
        f"- Commit: {commit}",
        f"- Compiler: {compiler_description()}",
        f"- Host: {platform.system()} {platform.machine()}",
        f"- Selection: {selection}",
        f"- Controls: {control_count} commands, {len(control_failures)} failed",
        f"- Result: {passed} of {run_here} detected",
    ]
    if elsewhere:
        systems = ", ".join(sorted({fault.system for fault in elsewhere}))
        lines.append(f"- Not run on this host: {len(elsewhere)}, for {systems} only, each run "
                     "on a host of its own system")
    lines += [
        "",
    ]
    for failure in control_failures:
        lines.append(f"- Control failure: {table_text(failure)}")
    if control_failures:
        lines.append("")
    lines += [
        "| Fault | Area | What it breaks | Check that must catch it | Injected in | Result | Exit "
        "| Signature seen |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for fault in faults:
        seen = excerpt(fault.matched or fault.detail)
        code = "" if fault.exit_seen is None else str(fault.exit_seen)
        lines.append(
            f"| `{fault.id}` | {fault.area} | {table_text(fault.breaks)} "
            f"| {table_text(fault.check)} | `{table_text(describe_injection(fault))}` "
            f"| {fault.status} | {code} | `{seen}` |")
    return "\n".join(lines) + "\n"


def page_refusal(page):
    """Why scripts/results_table.py would refuse the page as results/fault_matrix.md, in that
    script's own words, or None. The page is read by that script's own code, in the order its
    generate() reads the file: fault_row(), then its count of verdict marks (VERDICT_MARK)
    against the file's rows, of which fault_matrix.md gives none, then targets_table(), each row
    by verdict_word(), against the verdicts those rows take up, also none."""
    rows, taken = [], []
    try:
        results_table.fault_row(REPORT_NAME, page)
        marked = len(results_table.VERDICT_MARK.findall(page))
        if marked != len(rows):
            return f"results/{REPORT_NAME}: {marked} verdicts in the file, {len(rows)} rows"
        tabled = sorted((cells["Target"],
                         results_table.verdict_word(cells.get("Verdict", "no verdict")))
                        for cells in results_table.targets_table(REPORT_NAME, page))
        if tabled != sorted(taken):
            return (f"results/{REPORT_NAME}: its targets table gives {len(tabled)} verdicts, and "
                    f"the rows here take up {len(taken)}: "
                    f"{sorted(set(tabled) ^ set(taken))[:4]}")
    except results_table.TableError as error:
        return str(error)
    return None


def mark_holders(page):
    """Each line of the page that holds a verdict mark, a table row by its fault, with how many."""
    holders = []
    for line in page.splitlines():
        count = len(results_table.VERDICT_MARK.findall(line))
        row = re.match(r"\| `([^`]*)` \|", line)
        if count:
            holders.append(f"{count} in the row of {row[1]}" if row
                           else f"{count} in the line {line[:60]!r}")
    return holders


def select(faults, only, areas):
    known_ids = {fault.id for fault in faults}
    known_areas = {fault.area for fault in faults}
    require(not set(only) - known_ids, f"no fault {sorted(set(only) - known_ids)}")
    require(not set(areas) - known_areas, f"no area {sorted(set(areas) - known_areas)}")
    chosen = [fault for fault in faults
              if (not only or fault.id in only) and (not areas or fault.area in areas)]
    require(chosen, "no faults selected")
    return chosen


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="list the faults and stop")
    parser.add_argument("--only", action="append", default=[], metavar="ID")
    parser.add_argument("--area", action="append", default=[], metavar="NAME")
    parser.add_argument("--log-dir", type=Path, help="default <build root>/_logs")
    parser.add_argument("--out", type=Path,
                        help="write the page here; every run checks it, written or not")
    parser.add_argument("--keep", action="store_true", help="keep each fault's scratch tree")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    parser.add_argument("--faults-dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--build-root", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--system", default=platform.system(), help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    root = args.root.resolve()
    faults_dir = args.faults_dir or root / "scripts" / "faults"
    build_root = (args.build_root or root / "build" / "faults").resolve()
    try:
        faults = select(load_faults(faults_dir), args.only, args.area)
    except DefinitionError as error:
        print(f"fault matrix: {error}", file=sys.stderr)
        return 2

    if args.list:
        for fault in faults:
            print(f"{fault.id}\t{fault.area}\t{fault.check}\t{fault.breaks}")
        return 0
    try:
        return run_selected(args, root, faults, build_root)
    except git_env.GitEnvError as error:
        print(f"fault matrix: {error}", file=sys.stderr)
        return 2


def run_selected(args, root, faults, build_root):
    live = []
    for fault in faults:
        reason = find_stale(fault, root)
        if reason:
            fault.status, fault.detail = STALE, reason
            print(f"{fault.id}: {STALE}: {reason}", flush=True)
        elif fault.system is not None and fault.system != args.system:
            fault.status = OTHER_HOST
            fault.detail = f"{fault.system} only, not run on {args.system}"
            print(f"{fault.id}: {OTHER_HOST}: {fault.detail}", flush=True)
        else:
            live.append(fault)

    if live:
        # git's list, asked for once before any folder is made, tree copied or command started:
        # where git cannot give it, main() stops the run here.
        git_env.local_env_vars()
    log_dir = (args.log_dir or build_root / "_logs").resolve()
    log_dir.mkdir(parents=True, exist_ok=True)
    build_root.mkdir(parents=True, exist_ok=True)

    control_count, control_failures = (run_controls(root, build_root, live, log_dir)
                                       if live else (0, []))
    for failure in control_failures:
        print(f"control FAILED: {failure}", flush=True)
    for position, fault in enumerate(live, start=1):
        if control_failures:
            fault.status, fault.detail = NOT_RUN, "a control failed"
            continue
        run_fault(fault, root, build_root, log_dir, args.keep)
        print(f"[{position}/{len(live)}] {fault.id}: {fault.status} {fault.detail} "
              f"({fault.seconds:.1f} s)", flush=True)

    passed = sum(fault.status == DETECTED for fault in faults)
    run_here = sum(fault.status != OTHER_HOST for fault in faults)
    selection = "all areas"
    if args.only or args.area:
        selection = "subset: " + ", ".join(args.area + args.only)
    # Every run composes its page and reads it as results_table.py would, --out or not; a page
    # that reading refuses is written nowhere, over an existing one least of all.
    page = report_text(git_description(root) if args.out else UNASKED, faults, selection,
                       control_count, control_failures)
    refusal = page_refusal(page)
    if args.out and refusal is None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(page, encoding="utf-8")
    if not args.keep:
        shutil.rmtree(build_root / "_control", ignore_errors=True)
    print(f"fault matrix: {passed} of {run_here} detected, "
          f"{len(control_failures)} control failures"
          + (f", {len(faults) - run_here} for another system not run" if run_here < len(faults)
             else ""), flush=True)
    if refusal:
        holders = ", ".join(mark_holders(page))
        print("fault matrix: FAIL scripts/results_table.py would refuse this run's page: "
              f"{refusal}" + (f"; {holders}" if holders else "")
              + (f"; {args.out} was not written" if args.out else ""), flush=True)
        return 3
    if not live:
        print("fault matrix: FAIL no fault ran: every one selected is stale or for another "
              "system", flush=True)
        return 1
    return 0 if passed == run_here and not control_failures else 1


if __name__ == "__main__":
    sys.exit(main())
