#!/usr/bin/env python3
"""Rules no compiler or test enforces, checked by scanning the tree.

    gates.py [--root DIR] [--only NAME] [--list]

Each gate prints every violation as path:line, the passing gates' lines first and the
failures after them, so the last lines of the output, all that check.sh shows of a failed
stage (its last 20), hold as many of the failures as fit there; the stage's full log,
build/check-logs/gates.log, holds every line. A gate that raises, or that calls sys.exit()
with any code, fails, with a line saying what it raised, and the gates after it still run; an
interrupt still stops the run. A gate that scanned no files fails, because a gate looking at
nothing would pass forever. scripts/test_gates.py and the gates area of
scripts/fault_matrix.py show each one failing on a planted violation.

Adding a gate: write a function taking (root, files) and returning violations, and
add it to GATES with the paths it applies to.

Exit codes: 0 every gate passed, 1 at least one failed, 2 bad usage.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import io
import json
import os
import re
import socket
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# data/ holds the days and docs/local/ the demo's built engine and extract: both gitignored.
SKIPPED_DIRS = {".git", ".venv", ".claude", "__pycache__", "data", "local"}
CXX_SUFFIXES = {".hpp", ".cpp", ".h", ".cc"}
WIRE_CODE = ("include", "src", "tools")
PRODUCTION_CODE = ("include", "src")
# Fed untrusted reference files, so they are held to the parser's rule on aborting.
REFERENCE_PARSERS = ("tests/trades/reference_text.hpp", "tests/trades/cross_stats.hpp",
                     "tests/trades/midas.hpp")
ALL_CODE = ("include", "src", "tools", "tests", "fuzz", "bench")
# Prose may discuss what the project holds back and cite where it came from. Code,
# scripts, configuration and results may not touch it.
PROSE = {".md"}

BYTE_TYPES = {"char", "unsigned char", "signed char", "std::byte", "byte", "std::uint8_t",
              "uint8_t", "std::int8_t", "int8_t", "void"}

COMMENT_OR_LITERAL = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.DOTALL)
NAMED_POINTER_CAST = re.compile(
    r"\b(reinterpret_cast|static_cast|const_cast)\s*<\s*((?:const\s+|volatile\s+)*)"
    r"([\w:]+(?:\s+[\w:]+)*)\s*(?:const\s*)?[*&]")
# A C-style cast to a pointer to any type, followed by what it casts: `(const Header*)src`.
# A declaration's unnamed parameter, `f(Header*) const`, is not followed by an operand.
C_STYLE_POINTER_CAST = re.compile(
    r"\(\s*((?:[A-Za-z_][\w:]*(?:\s*<[^<>()]*>)?\s+)*[A-Za-z_][\w:]*(?:\s*<[^<>()]*>)?)"
    r"\s*(?:const\s*)?\*+\s*(?:const\s*)?\)"
    r"(?=\s*[\w(&*])(?!\s*(?:const|volatile|override|final|noexcept|throw)\b)")
# A reinterpret_cast whose target names no * or &: a pointer through an alias, `WordPtr`,
# unless it is the integer a pointer is cast to.
ALIAS_CAST = re.compile(r"\breinterpret_cast\s*<\s*((?:const\s+|volatile\s+)*[\w:]+"
                        r"(?:\s*<[^<>]*>)?)\s*>")
POINTER_INTEGERS = {"std::uintptr_t", "uintptr_t", "std::intptr_t", "intptr_t"}
LIFETIME_START = re.compile(r"\bstart_lifetime_as(?:_array)?\b")
BRANCH_HINT = re.compile(
    r"\[\[\s*(?:likely|unlikely)\s*\]\]|__builtin_expect\w*|__builtin_prefetch|_mm_prefetch"
    r"|\b(?:LIKELY|UNLIKELY)\s*\(|\bprefetch[rw]?\s*\(")
MEASURED = re.compile(r"//.*\bmeasured:\s*\S")
WORKFLOW_USES = re.compile(r"""^[\s-]*["']?uses["']?\s*:\s*(.*)$""")
PINNED_ACTION = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}\s+#\s*\S+")
HOME_PATH = re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+/|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+")
PRIVATE_ADDRESS = re.compile(
    r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"
    r"|\b192\.168\.\d{1,3}\.\d{1,3}\b|\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
HELD_VENDOR = re.compile(r"c[b]oe", re.IGNORECASE)
PREPROCESSOR_CONDITION = re.compile(r"^\s*#\s*(?:if|ifdef|ifndef|elif|elifdef|elifndef)\b")
ABORTING_CALL = re.compile(
    r"\bassert\s*\(|\bthrow\b|\babort\s*\(|\b__builtin_trap\b|\bstd::terminate\b"
    r"|\bstd::get\s*<|\.value\s*\(\s*\)|\bstd::unreachable\b")

# Names that may appear in results: the host labels, and CI's login. Anything else that names
# this machine or its user is private, and so is every name in ITCH_PRIVATE_NAMES.
PUBLIC_NAMES = {"debian", "runner", "localhost", "root", "user"}
PRIVATE_NAMES_ENV = "ITCH_PRIVATE_NAMES"

# T-MM-1: the attribution is computed from fills and marks alone. Neither it nor any header
# it includes may include the ledger or name it in code.
LEDGER_FREE = ("include/itch/mm/attribution.hpp",)
QUOTED_INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.MULTILINE)
LEDGER_NAME = re.compile(r"\bLedger\b|\bledger\w*")

# The demo page's own files, held to the styling rules the brief sets for it.
DEMO_PAGE = "docs"
DEMO_SUFFIXES = {".html", ".css", ".js", ".mjs"}
CSS_DECLARATION = re.compile(r"([\w-]+)\s*:\s*([^;{}\n]+)")
CSS_VARIABLE = re.compile(r"(--[\w-]+)\s*:\s*([^;{}\n]+)")
JS_COLOUR_SETTING = re.compile(
    r"\b(?:background(?:Color)?|fillStyle)\s*[:=]\s*[\"'`]([^\"'`]+)[\"'`]")
HTML_BGCOLOR = re.compile(r"\bbgcolor\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)
HEX_COLOUR = re.compile(r"#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b")
RGB_COLOUR = re.compile(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)")
VAR_USE = re.compile(r"var\(\s*(--[\w-]+)")
# Named colours that are cream or off-white.
CREAM_NAMES = {"ivory", "beige", "linen", "oldlace", "floralwhite", "cornsilk", "seashell",
               "antiquewhite", "snow", "whitesmoke", "ghostwhite", "honeydew", "mintcream",
               "azure", "aliceblue", "lavenderblush", "papayawhip", "blanchedalmond", "bisque",
               "lemonchiffon", "lightyellow", "wheat", "navajowhite", "moccasin", "gainsboro"}
ITALIC = re.compile(r"font-style\s*:\s*(?:italic|oblique)|\bfontStyle\s*=\s*[\"'`](?:italic|oblique)"
                    r"|\bfont\s*[:=]\s*[\"'`]?[^;\"'`\n]*\b(?:italic|oblique)\b", re.IGNORECASE)
HEADING = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", re.IGNORECASE | re.DOTALL)
ITALIC_TAG = re.compile(r"<(em|i|cite|var|dfn)\b", re.IGNORECASE)
NUMBERED_LABEL = re.compile(r"(?<![\w.,:#-])0[1-9](?![\w.,:%-])")
LEADING_ZERO_COUNTER = re.compile(r"decimal-leading-zero", re.IGNORECASE)
BORDER_RADIUS = re.compile(r"(?:border(?:-[a-z]+)*-radius|borderRadius)\s*[:=]\s*[\"'`]?([^;\"'`}\n]+)",
                           re.IGNORECASE)
RADIUS_VALUE = re.compile(r"(\d*\.?\d+)\s*(px|rem|em|%|vh|vw)?")
MOST_RADIUS_PX = 6.0
GRADIENT = re.compile(r"(?:repeating-)?(?:linear|radial|conic)-gradient\s*\(|"
                      r"create(?:Linear|Radial|Conic)Gradient\s*\(", re.IGNORECASE)
SCRIPT_OR_STYLE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
CODE_BLOCK = re.compile(r"<(pre|code)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
STYLE_BLOCK = re.compile(r"<style\b[^>]*>(.*?)</style\s*>", re.IGNORECASE | re.DOTALL)
STYLE_ATTRIBUTE = re.compile(r"\bstyle\s*=\s*\"([^\"]*)\"", re.IGNORECASE)
TAG = re.compile(r"<[^>]*>")
JS_STRING = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`", re.DOTALL)
JS_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)

# scripts/test_fetch_data.py asserts that the data scripts do not name the vendor kept out,
# so it has to name it.
HELD_VENDOR_EXEMPT = {"scripts/test_fetch_data.py"}


def code_only(text):
    """Blanks comments and literals, keeping every newline so that line numbers hold."""
    return COMMENT_OR_LITERAL.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def read_text(path):
    """The text of a file, or None for a binary one."""
    data = path.read_bytes()
    if b"\0" in data:
        return None
    return data.decode("utf-8", errors="replace")


def walk(root, top=None):
    """Every file under root, skipping build output and everything else not in the repo."""
    base = root / top if top else root
    if base.is_file():
        yield base
        return
    if not base.is_dir():
        return
    for path in sorted(base.iterdir()):
        # By name, file or not: in a git worktree .git is a file naming the main repository.
        if path.name in SKIPPED_DIRS or (path.parent == root and path.name.startswith("build")):
            continue
        if path.is_dir():
            yield from walk(root, path.relative_to(root))
        else:
            yield path


def cxx_files(root, tops):
    return [path for top in tops for path in walk(root, top) if path.suffix in CXX_SUFFIXES]


def relative(root, path):
    return path.relative_to(root).as_posix()


def line_of(text, position):
    return text.count("\n", 0, position) + 1


def wire_pointer_cast(root, files):
    violations = []
    for path in files:
        code = code_only(read_text(path) or "")
        for match in NAMED_POINTER_CAST.finditer(code):
            pointee = " ".join(match[3].split())
            if pointee not in BYTE_TYPES:
                violations.append((path, line_of(code, match.start()),
                                   f"{match[1]} to {pointee}"))
        for match in C_STYLE_POINTER_CAST.finditer(code):
            pointee = " ".join(word for word in match[1].split()
                               if word not in ("const", "volatile"))
            if pointee not in BYTE_TYPES:
                violations.append((path, line_of(code, match.start()),
                                   f"C-style cast to a pointer to {pointee}"))
        for match in ALIAS_CAST.finditer(code):
            target = " ".join(word for word in match[1].split()
                              if word not in ("const", "volatile"))
            if target not in POINTER_INTEGERS:
                violations.append((path, line_of(code, match.start()),
                                   f"reinterpret_cast to {target}, a pointer through an alias"))
        for match in LIFETIME_START.finditer(code):
            violations.append((path, line_of(code, match.start()), "start_lifetime_as"))
    return violations


def bare_branch_hint(root, files):
    violations = []
    for path in files:
        raw = (read_text(path) or "").splitlines()
        code = code_only("\n".join(raw)).splitlines()
        for number, line in enumerate(code, start=1):
            match = BRANCH_HINT.search(line)
            if match is None:
                continue
            context = raw[number - 1] + "\n" + (raw[number - 2] if number > 1 else "")
            if not MEASURED.search(context):
                violations.append((path, number, f"{match[0]} with no // measured: reason"))
    return violations


def scan_lines(pattern, what):
    def scan(root, files):
        violations = []
        for path in files:
            for number, line in enumerate((read_text(path) or "").splitlines(), start=1):
                match = pattern.search(line)
                if match is not None:
                    violations.append((path, number, what.format(match[0])))
        return violations
    return scan


def held_vendor(root, files):
    kept = [path for path in files
            if path.suffix not in PROSE and relative(root, path) not in HELD_VENDOR_EXEMPT]
    return scan_lines(HELD_VENDOR, "held vendor named: {}")(root, kept)


def private_names():
    """The login and host names of the machine running the gates, and any listed in the
    environment, each at least four characters and not a public label."""
    names = {getpass.getuser()}
    host = socket.gethostname()
    names |= {host, host.split(".")[0]}
    names |= {name.strip() for name in os.environ.get(PRIVATE_NAMES_ENV, "").split(",")}
    return sorted(name for name in names
                  if len(name) >= 4 and name.lower() not in PUBLIC_NAMES)


def private_name(root, files):
    """A results file, flamegraphs included, that names this machine or its user."""
    names = private_names()
    if not names:
        return []
    pattern = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(name) for name in names)
                         + r")(?![\w-])", re.IGNORECASE)
    return scan_lines(pattern, "private name: {}")(root, files)


def results_files(root):
    """Every results file, and every file that is not prose elsewhere: a name in code or a
    script would reach a result. Prose outside results/ may name the project's public
    GitHub account, which shares the login name."""
    kept = set(walk(root, "results"))
    kept |= {path for path in walk(root) if path.suffix not in PROSE}
    return sorted(kept)


def preprocessor_condition(root, files):
    return scan_lines(PREPROCESSOR_CONDITION, "conditional compilation: {}")(root, files)


def aborting_call(root, files):
    violations = []
    for path in files:
        code = code_only(read_text(path) or "")
        for number, line in enumerate(code.splitlines(), start=1):
            match = ABORTING_CALL.search(line)
            if match is not None:
                violations.append((path, number, f"can abort on wire content: {match[0]}"))
    return violations


def toolchain_path(root, files):
    build_files = [path for path in files if path.suffix in {".cmake", ".sh", ".py", ".yml", ".yaml"}
                   or path.name in {"CMakeLists.txt", "CMakePresets.json"}]
    return scan_lines(re.compile(r"\.tool" r"chain/"), "hardcoded toolchain path: {}")(
        root, build_files)


# A comment in the code cites only what a reader of the repository can open: no file that is not
# in it, and no id from the research notes kept outside it (BT-2, DS-72, LC-24, IU-43, MK-75 and
# the rest of those families), from the experiments (E8), the predictions (P-0021) or the reviews
# (r8-1). The string literals of the C++ code are read too, since a literal is what a binary
# prints: an id in one fails unless PRINTED_IDS lists it for its file, with the reason it stays,
# and a listed id its file no longer prints fails as well. A comment may name an experiment id its
# own file prints, as bench_kernels.cpp's do. Python literals are not read: there they are data.
PRINTED_IDS = {
    "bench/bench_kernels.cpp": dict.fromkeys(
        ("E1", "E2", "E3", "E4", "E5", "E6", "E9", "E13"),
        "the experiment label of each record; scripts/simd_report.py checks it against its own "
        "table, and the published results/simd_*.md name the experiments by it"),
    "bench/bench_udp.cpp": {
        "IU-47": "the comparability field of every record (loopback runs the receive softirq on "
                 "the sender's CPU, so it measures syscalls and copies, not a network), printed "
                 "as it was by the binary that made the published results/udp_*.md",
        "IU-46": "the latency record's from field (latency runs from each packet's scheduled send, "
                 "so a sender that falls behind is charged), printed as it was by the binary that "
                 "made results/udp_latency_debian_12302019.md",
    },
    "tools/itch_select.cpp": {
        "MK-75": "the selection rule its header line names (docs/NOTES.md, \"The symbols\"), "
                 "printed as it was when it chose the published market maker's symbols",
    },
}
CITED_FILE = re.compile(r"(?<![\w./{},-])([\w./{},-]*\w\.md)\b")
CITED_ID = re.compile(r"(?<![\w-])(?:(?:BT|DS|FR|FT|GS|IU|LC|MK|MM|OSS|SIMD|TV)-\d+|P-\d{4}"
                      r"|r\d{1,2}-\d{1,3}|E\d{1,2})(?![\w-])")
UNOPENED_RESEARCH = re.compile(r"\bresearch evidence\b|\bthe (?:research|evidence)\b|\bevidence's"
                               r"|\bcomparison plan\b", re.IGNORECASE)
EXPERIMENT_ID = re.compile(r"E\d{1,2}")
CITING_CODE = ("include", "src", "bench", "tools", "tests", "fuzz", "cmake")
CITING_SUFFIXES = CXX_SUFFIXES | {".py", ".cmake"}
CXX_LITERAL = re.compile(r"\"((?:\\.|[^\"\\\n])*)\"")
HASH_COMMENT = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|(#[^\n]*)")


def citing_files(root):
    return [path for top in CITING_CODE for path in walk(root, top)
            if (path.suffix in CITING_SUFFIXES or path.name == "CMakeLists.txt")
            and "fixtures" not in path.relative_to(root).parts]


def comments_of(path, text):
    """(line, comment) for every comment, a Python docstring counted as one."""
    if path.suffix in CXX_SUFFIXES:
        return [(line_of(text, m.start()), m[0]) for m in COMMENT_OR_LITERAL.finditer(text)
                if m[0].startswith("/")]
    if path.suffix != ".py":
        return [(line_of(text, m.start(1)), m[1]) for m in HASH_COMMENT.finditer(text) if m[1]]
    import ast  # noqa: PLC0415
    import io  # noqa: PLC0415
    import tokenize  # noqa: PLC0415

    found = [(token.start[0], token.string)
             for token in tokenize.generate_tokens(io.StringIO(text).readline)
             if token.type == tokenize.COMMENT]
    for node in ast.walk(ast.parse(text)):
        body = getattr(node, "body", None)
        if (isinstance(body, list) and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
            found.append((body[0].lineno, body[0].value.value))
    return found


def cited_file_exists(name, present):
    import fnmatch  # noqa: PLC0415  Here, so that the block needs nothing beside it.

    alternatives = [name]
    while any("{" in item for item in alternatives):
        item = next(item for item in alternatives if "{" in item)
        alternatives.remove(item)
        head, _, rest = item.partition("{")
        inner, _, tail = rest.partition("}")
        words = inner.split(",") if "," in inner else ["*"]
        alternatives += [head + word + tail for word in words]
    return all(any(fnmatch.fnmatchcase(path, item) or fnmatch.fnmatchcase(path, "*/" + item)
                   for path in present) for item in alternatives)


def unopened_citation(root, files):
    present = [relative(root, path) for path in walk(root)]
    violations = []
    for path in files:
        text = read_text(path) or ""
        listed = PRINTED_IDS.get(relative(root, path), {})
        printed = set()
        if path.suffix in CXX_SUFFIXES:
            literals = code_only_literals(text)
            for literal in CXX_LITERAL.finditer(literals):
                for match in CITED_ID.finditer(literal[1]):
                    printed.add(match[0])
                    if match[0] not in listed:
                        violations.append((path, line_of(literals, literal.start()),
                                           f"prints a private id PRINTED_IDS does not list: "
                                           f"{match[0]}"))
        for name in sorted(set(listed) - printed):
            violations.append((path, 1, f"PRINTED_IDS lists {name}, which it no longer prints"))
        printed = {name for name in printed & set(listed) if EXPERIMENT_ID.fullmatch(name)}
        for start, comment in comments_of(path, text):
            for offset, line in enumerate(comment.splitlines()):
                for match in CITED_FILE.finditer(line):
                    if not cited_file_exists(match[1], present):
                        violations.append((path, start + offset,
                                           f"cites a file not in the repository: {match[1]}"))
                for match in CITED_ID.finditer(line):
                    if match[0] not in printed:
                        violations.append((path, start + offset, f"cites a private id: {match[0]}"))
                for match in UNOPENED_RESEARCH.finditer(line):
                    violations.append((path, start + offset,
                                       f"cites research not in the repository: {match[0]}"))
    return violations


def code_only_literals(text):
    """The text with comments blanked and literals kept, newlines kept."""
    return COMMENT_OR_LITERAL.sub(lambda m: blank(m) if m[0].startswith("/") else m[0], text)


def ledger_free_files(root):
    """The attribution header and every repository header it includes, transitively."""
    found = []
    pending = [root / name for name in LEDGER_FREE]
    while pending:
        path = pending.pop()
        if path in found or not path.is_file():
            continue
        found.append(path)
        for name in QUOTED_INCLUDE.findall(read_text(path) or ""):
            pending.append(root / "include" / name)
    return found


def reads_ledger(root, files):
    violations = []
    for path in files:
        text = read_text(path) or ""
        for match in QUOTED_INCLUDE.finditer(text):
            if "ledger" in match[1].lower():
                violations.append((path, line_of(text, match.start()),
                                   f"includes {match[1]}"))
        code = code_only(text)
        for match in LEDGER_NAME.finditer(code):
            violations.append((path, line_of(code, match.start()), f"names {match[0]}"))
    return violations


def demo_files(root):
    return [path for path in walk(root, DEMO_PAGE) if path.suffix in DEMO_SUFFIXES]


def blank(match):
    """The match with everything but its newlines blanked, so that line numbers hold."""
    return re.sub(r"[^\n]", " ", match.group(0))


def keep_only(text, spans):
    """The text with everything outside the spans blanked, newlines kept."""
    kept = list(re.sub(r"[^\n]", " ", text))
    for start, end in spans:
        kept[start:end] = text[start:end]
    return "".join(kept)


def is_script(path):
    return path.suffix in (".js", ".mjs")


def css_of(path, text):
    """The CSS a file carries, at its own positions: a stylesheet whole, less its comments; a
    page's style blocks and style attributes; nothing of a script."""
    if path.suffix == ".css":
        return re.sub(r"/\*.*?\*/", blank, text, flags=re.DOTALL)
    if path.suffix == ".html":
        spans = [match.span(1) for pattern in (STYLE_BLOCK, STYLE_ATTRIBUTE)
                 for match in pattern.finditer(text)]
        return re.sub(r"/\*.*?\*/", blank, keep_only(text, spans), flags=re.DOTALL)
    return ""


def script_code(path, text):
    """A script less its comments, or a page's inline scripts less theirs."""
    if is_script(path):
        return JS_COMMENT.sub(blank, text)
    if path.suffix == ".html":
        spans = [match.span(0) for match in re.finditer(
            r"(?<=>)[^<]*(?=</script\s*>)", text, re.IGNORECASE)]
        return JS_COMMENT.sub(blank, keep_only(text, spans))
    return ""


def js_strings(code):
    """A script's string literals, at their own positions, and nothing else of it."""
    return keep_only(code, [match.span() for match in JS_STRING.finditer(code)])


def page_text(text):
    """Markup's visible prose: no scripts, styles, code, comments or tags."""
    text = SCRIPT_OR_STYLE.sub(blank, text)
    text = CODE_BLOCK.sub(blank, text)
    text = re.sub(r"<!--.*?-->", blank, text, flags=re.DOTALL)
    return TAG.sub(blank, text)


def markup_of(path, text):
    """The HTML a file holds: a page less its scripts and styles, or a script's strings."""
    if path.suffix == ".html":
        return SCRIPT_OR_STYLE.sub(blank, text)
    return js_strings(script_code(path, text)) if is_script(path) else ""


def colours_of(value, variables, depth=0):
    """The (r, g, b) of each colour a CSS value names, through custom properties, and the
    names of any named colours in it."""
    found, names = [], set()
    for match in VAR_USE.finditer(value):
        if depth < 8 and match[1] in variables:
            more, more_names = colours_of(variables[match[1]], variables, depth + 1)
            found += more
            names |= more_names
    plain = VAR_USE.sub(" ", value)
    for match in HEX_COLOUR.finditer(plain):
        digits = match[1]
        if len(digits) in (3, 4):
            digits = "".join(char * 2 for char in digits[:3])
        found.append(tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4)))
    for match in RGB_COLOUR.finditer(plain):
        found.append(tuple(int(match[i]) for i in (1, 2, 3)))
    names |= {word.lower() for word in re.findall(r"[A-Za-z]+", plain)} & CREAM_NAMES
    return found, names


def cream_or_off_white(rgb):
    """Light enough to read as paper and not pure white: every channel at least 0xE6, or a
    warm light tint, red and green high and blue lower."""
    r, g, b = rgb
    if (r, g, b) == (255, 255, 255):
        return False
    return min(r, g, b) >= 0xE6 or (r >= 0xF0 and g >= 0xE0 and b >= 0xB0 and r >= b + 0x10)


def demo_background(root, files):
    """Every background a page sets, in CSS, a bgcolor attribute or a script, colours resolved
    through the custom properties of every file."""
    variables = {}
    for path in files:
        for match in CSS_VARIABLE.finditer(css_of(path, read_text(path) or "")):
            variables[match[1]] = match[2]
    violations = []
    for path in files:
        text = read_text(path) or ""
        css = css_of(path, text)
        settings = [(css, match.start(2), match[2]) for match in CSS_DECLARATION.finditer(css)
                    if match[1].lower() in ("background", "background-color")]
        code = script_code(path, text)
        settings += [(code, match.start(1), match[1]) for match in JS_COLOUR_SETTING.finditer(code)]
        if path.suffix == ".html":
            settings += [(text, match.start(1), match[1]) for match in HTML_BGCOLOR.finditer(text)]
        for source, at, value in settings:
            colours, names = colours_of(value, variables)
            light = [rgb for rgb in colours if cream_or_off_white(rgb)]
            if names or light:
                shown = sorted(names)[0] if names else "#%02x%02x%02x" % light[0]
                violations.append((path, line_of(source, at),
                                   f"cream or off-white background: {shown}"))
    return violations


def demo_italic_heading(root, files):
    """No italic anywhere a style can reach, and no tag that is italic by default inside a
    heading, in a page or in markup a script writes."""
    violations = []
    for path in files:
        text = read_text(path) or ""
        for scanned in (css_of(path, text), script_code(path, text)):
            for match in ITALIC.finditer(scanned):
                violations.append((path, line_of(scanned, match.start()),
                                   f"italic text: {match[0]}"))
        markup = markup_of(path, text)
        for heading in HEADING.finditer(markup):
            for tag in ITALIC_TAG.finditer(heading.group(2)):
                violations.append((path, line_of(markup, heading.start(2) + tag.start()),
                                   f"italic word in a heading: <{tag[1]}>"))
    return violations


def demo_numbered_label(root, files):
    """No leading-zero number standing alone as a label in a page's prose, in what a script
    writes, or in generated CSS content, and no leading-zero counter."""
    violations = []
    for path in files:
        text = read_text(path) or ""
        css = css_of(path, text)
        content = keep_only(css, [match.span(2) for match in CSS_DECLARATION.finditer(css)
                                  if match[1].lower() == "content"])
        for source in (css, script_code(path, text)):
            for match in LEADING_ZERO_COUNTER.finditer(source):
                violations.append((path, line_of(source, match.start()),
                                   "numbered label: decimal-leading-zero"))
        for source in (content, page_text(markup_of(path, text))):
            for match in NUMBERED_LABEL.finditer(source):
                violations.append((path, line_of(source, match.start()),
                                   f"numbered label: {match[0]}"))
    return violations


def demo_pill_button(root, files):
    """No corner rounded past MOST_RADIUS_PX, or by a share of the box, in CSS or a script."""
    violations = []
    for path in files:
        text = read_text(path) or ""
        for scanned in (css_of(path, text), script_code(path, text)):
            for match in BORDER_RADIUS.finditer(scanned):
                for value, unit in RADIUS_VALUE.findall(match[1]):
                    pixels = float(value) * {"rem": 16.0, "em": 16.0}.get(unit, 1.0)
                    if unit in ("%", "vh", "vw") or pixels > MOST_RADIUS_PX:
                        violations.append((path, line_of(scanned, match.start()),
                                           f"rounded enough to make a pill: {match[0].strip()}"))
                        break
    return violations


def demo_gradient(root, files):
    """No CSS gradient and no canvas gradient anywhere on the page."""
    violations = []
    for path in files:
        text = read_text(path) or ""
        scanned = JS_COMMENT.sub(blank, text) if is_script(path) else \
            re.sub(r"<!--.*?-->|/\*.*?\*/", blank, text, flags=re.DOTALL)
        for match in GRADIENT.finditer(scanned):
            violations.append((path, line_of(scanned, match.start()), f"gradient: {match[0]}"))
    return violations


def workflow_files(root):
    workflows = root / ".github" / "workflows"
    return sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")])


def unpinned_action(root, files):
    violations = []
    for path in files:
        for number, line in enumerate((read_text(path) or "").splitlines(), start=1):
            match = WORKFLOW_USES.match(line)
            if match is not None and PINNED_ACTION.fullmatch(match[1].strip()) is None:
                violations.append((path, number, f"not a 40-hex SHA with its tag: {match[1]}"))
    return violations


def results_pages(root):
    return [path for path in walk(root, "results") if path.suffix in PROSE]


def linux_sampler_rule(root, files):
    """Every results file of every kind held to the Linux sampler rule, by check_results.py's
    own line and parser (check_linux_rule_any)."""
    # Here, so that the other gates need nothing beside them.
    import check_results  # noqa: PLC0415

    violations = []
    for path in files:
        text = read_text(path) or ""
        for code, detail in check_results.check_linux_rule_any(path.name, text):
            violations.append((path, 1, f"{code}: {detail}"))
    return violations


RUN_LOG = "results/run_log.md"


def run_log_file(root):
    path = root / RUN_LOG
    return [path] if path.is_file() else []


def run_log_kinds(root, files):
    """The run log's grammar (process_kinds.cause_breaks): each share a row's outcome gives, as
    N% or N percent, sits in a form the tools write, a process form whose subject is one of
    process_kinds.KINDS (with its time where a tool wrote it) or a fixed figure form; a share in
    no form fails, and so does a kind the sampler saw with no share. It holds the forms the tools
    write. It does not see a name with no share beside it, a share written another way, a name
    joined to a kind that has the share, or words before a figure form: process_kinds' docstring
    gives these limits."""
    import process_kinds  # noqa: PLC0415  Here, so that the other gates need nothing beside them.

    violations = []
    for path in files:
        for number, cause in process_kinds.run_log_rows(read_text(path) or ""):
            for why in process_kinds.cause_breaks(cause):
                violations.append((path, number, f"the outcome breaks the run log's grammar: "
                                                 f"{why}"))
    return violations


# r4-2: the SPSC paced and burst latencies are measured from the push, and none from the time
# each message was due. Each public page that gives or discusses them says so in a paragraph
# that also gives the reason: the due time is not carried in the item, so measuring from it
# is a change to measured code.
DUE_TIME_PAGES = ("BENCHMARKS.md", "RESULTS.md", "WRITEUP.md")
DUE_TIME_UNMEASURED = re.compile(r"\bno (?:latency|figure) from the due time (?:is|was) measured\b",
                                 re.IGNORECASE)


def due_time_pages(root):
    return [root / name for name in DUE_TIME_PAGES if (root / name).is_file()]


def spsc_due_time_unmeasured(root, files):
    violations = []
    for path in files:
        paragraphs = re.split(r"\n\s*\n", read_text(path) or "")
        if not any(DUE_TIME_UNMEASURED.search(p) and "measured code" in p for p in paragraphs):
            violations.append((path, 1, "no paragraph says that no SPSC latency from the due "
                                        "time is measured and that it needs a change to "
                                        "measured code (r4-2)"))
    return violations


# The public pages' words (the acceptance gate of 2026-11-14): a decision of the owner's reads "I
# chose", so no page says "the user" or "the owner" (nor "the repository's owner" or "the owner
# of the project"); WRITEUP.md also names no session and no plan, review or experiment id
# (P-0106, r16-1, R16, E7, LC-17, DS-72, MK-75, IU-47, FT-22, TV-16, OSS-23), which a reader
# cannot look up, an id followed by `.` or `:` and a space included. Not ids: a PMU event
# (r0843:u), hex (0xE7), a run id's time, or a target (T-BOOK-1). Each page is read three ways,
# so a phrase split by markup is read whole: as written, with any run of whitespace (a line
# break, two spaces, a non-breaking one) as one space; with HTML comments, tags, emphasis and
# code marks taken out and each link as its text; and the same with each tag as a space.
#
# What the word gates leave unheld, since a pattern for it would refuse honest text: a
# possessive or a compound of user or session ("the user's buffer", "the user space", "the
# session's close" in the trading sense), "its owner" (an order's), a lower-case "e" and digits ("the e2 term"), and an
# id written in other words ("the sixteenth review") or split inside itself by markup and a
# space.
#
# WRITEUP.md runs 2,500 to 4,060 words, and the README's pitch above its headline table at
# most README_PITCH_WORDS, both counted as `wc -w` counts them, the pitch without its HTML
# comments; and that pitch, the README's first screen, links each of README_PITCH_LINKS in the
# one form the gate reads, [text](PAGE) or [text](PAGE#anchor), with text, not an image, not
# escaped, and outside code spans, HTML tags and comments: another form of link (./PAGE, a
# title, by reference, an <a> tag) is refused, and the refusal says which form to write. The
# link hold, like readme-build-names below, reads Markdown by patterns, not with a parser: it
# holds against a rewrite that drops a link, not against text arranged to get round it. Each
# bullet of the README's "What is built" list is one line: at most
# README_BULLET_CHARS characters as rendered (its markup, HTML comments and link targets not
# counted, a link's text and an autolink's address counted) and at most one link, so it says
# what the part is and at most one fact about it; the list's misses stand counted in the
# generated line below it. A bullet is an item marked `-`, `*`, `+` or a number and `.` or `)`,
# with every line after it up to a blank line or the next item, indented or not, and any
# indented line after a blank one; a link is a Markdown link, a reference link (`[text][ref]`),
# an autolink (`<https://...>`), an `<a` tag in any case, or a bare address.
OWNER_PAGES = ("README.md", "WRITEUP.md", "RESULTS.md", "BENCHMARKS.md", "docs/DETAILS.md")
OWNER_WORDS = re.compile(
    r"\bthe\s+(?:user(?!['’]s\b|\s+(?:space|mode|level)\b)|owner)(?![\w-])"
    r"|\b(?:repository|repo|project)['’]s\s+owner(?![\w-])"
    r"|\bowner\s+of\s+(?:the|this)\s+(?:repository|repo|project)\b", re.IGNORECASE)
WRITEUP_PAGE = "WRITEUP.md"
WRITEUP_WORDS = re.compile(
    r"(?i:\bthe\s+session\b(?!['’]s\b))|(?<![\w-])(?:[Pp]-\d{3,4}(?!\w|[:.]\w)"
    r"|(?:[rR]\d{1,3}(?:-\d+)?|E\d{1,2}|(?:LC|DS|MK|IU|FT|TV|OSS)-\d+)(?![\w-]|[:.]\w))")
WRITEUP_LENGTH = (2500, 4060)
README_PAGE = "README.md"
README_PITCH_WORDS = 110
README_PITCH_LINKS = ("WRITEUP.md", "RESULTS.md")
HEADLINE_BEGIN = "<!-- headline: begin, generated by scripts/results_table.py, do not edit -->"
README_BUILT = "## What is built"
README_BULLET_CHARS = 125
README_BULLET_LINKS = 1
MARKDOWN_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
REFERENCE_LINK = re.compile(r"!?\[([^\]]*)\]\[[^\]]*\]")
AUTOLINK = re.compile(r"<((?:https?|ftp)://[^>\s]*|mailto:[^>\s]*|[^>\s@<]+@[^>\s@]+\.[^>\s]+)>",
                      re.IGNORECASE)
HTML_LINK = re.compile(r"<a\b", re.IGNORECASE)
BARE_URL = re.compile(r"(?<![\w/@.-])(?:https?://|www\.)[^\s<>()]+", re.IGNORECASE)
LIST_ITEM = re.compile(r"(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|$)")
PROSE_MARKUP = re.compile(r"<!--.*?-->|<[^>]*>|!?\[([^\]]*)\]\([^)]*\)|&nbsp;|&#160;|&#xa0;"
                          r"|[`*]|(?<!\w)_+|_+(?!\w)", re.IGNORECASE | re.DOTALL)


def owner_pages(root):
    return [root / name for name in OWNER_PAGES if (root / name).is_file()]


def one_page(name):
    return lambda root: [root / name] if (root / name).is_file() else []


def prose_view(text, tag):
    """The text with its markup taken out, each link as its text, an entity space as a space
    and each tag as `tag`, and the offset in the text of each character kept."""
    kept, where, last = [], [], 0
    for match in PROSE_MARKUP.finditer(text):
        kept.append(text[last:match.start()])
        where.extend(range(last, match.start()))
        if match.group(1) is not None:
            put, at = match.group(1), match.start(1)
        elif match[0].startswith("&"):
            put, at = " ", match.start()
        elif match[0].startswith("<") and not match[0].startswith("<!--"):
            put, at = tag, match.start()
        else:
            put, at = "", match.start()
        kept.append(put)
        where.extend([at] * len(put) if match.group(1) is None else range(at, at + len(put)))
        last = match.end()
    kept.append(text[last:])
    where.extend(range(last, len(text)))
    return "".join(kept), where


def phrase_hits(text, pattern):
    """(line, phrase) of each match of pattern in the text as written and in its two prose
    views, a phrase once a line, its whitespace as one space."""
    found = {}
    views = [(text, list(range(len(text))))] + [prose_view(text, tag) for tag in ("", " ")]
    for view, where in views:
        for match in pattern.finditer(view):
            line = text.count("\n", 0, where[match.start()]) + 1
            found.setdefault((line, " ".join(match[0].split()).lower()), " ".join(match[0].split()))
    return sorted((line, said) for (line, _), said in found.items())


def owner_words(root, files):
    return [(path, line, f"{said!r}: a decision of the owner's reads \"I chose\", and the rest "
             "needs no subject")
            for path in files for line, said in phrase_hits(read_text(path) or "", OWNER_WORDS)]


def writeup_words(root, files):
    return [(path, line, f"{said!r}: no session, and no plan, review or experiment id a reader "
             "cannot look up")
            for path in files for line, said in phrase_hits(read_text(path) or "", WRITEUP_WORDS)]


def writeup_length(root, files):
    low, high = WRITEUP_LENGTH
    violations = []
    for path in files:
        words = len((read_text(path) or "").split())
        if not low <= words <= high:
            violations.append((path, 1, f"{words:,} words, not {low:,} to {high:,}"))
    return violations


def readme_pitch_length(root, files):
    violations = []
    for path in files:
        text = read_text(path) or ""
        if HEADLINE_BEGIN not in text.splitlines():
            violations.append((path, 1, "no headline table's begin marker"))
            continue
        pitch = re.sub(r"<!--.*?-->", " ", text.split(HEADLINE_BEGIN, 1)[0], flags=re.DOTALL)
        words = len(pitch.split())
        if words > README_PITCH_WORDS:
            violations.append((path, 1, f"{words} words before the headline table, more than "
                                        f"{README_PITCH_WORDS}"))
        # A link is read by its target, which says where it points, and needs text to show; one
        # inside a code span or a tag's attribute is not a link a reader can follow, and an
        # image or escaped brackets are not a link.
        linked = re.sub(r"</?[A-Za-z][^<>]*>", " ", CODE_SPAN.sub(" ", pitch))
        for page in README_PITCH_LINKS:
            form = rf"(?<![!\\])\[[^\]\s][^\]]*\]\({re.escape(page)}(?:#[^)\s]*)?\)"
            if not re.search(form, linked):
                violations.append((path, 1, f"no link to {page} before the headline table: write "
                                            f"it as [text]({page}) or [text]({page}#anchor), "
                                            "the one form this gate reads"))
    return violations


def rendered(markdown):
    """A line's text as a reader sees it: HTML comments and tags dropped, an autolink as its
    address, a link as its text, no emphasis or code marks."""
    text = re.sub(r"<!--.*?-->", "", markdown, flags=re.DOTALL)
    text = re.sub(r"<[^>]*>", "", AUTOLINK.sub(r"\1", text))
    text = REFERENCE_LINK.sub(r"\1", MARKDOWN_LINK.sub(r"\1", text))
    return re.sub(r"[`*]", "", text).strip()


def links_in(markdown):
    """How many links a reader sees in a line: Markdown, reference and autolinks, `<a` tags in
    any case, and bare addresses, each once."""
    text, count = re.sub(r"<!--.*?-->", "", markdown, flags=re.DOTALL), 0
    for pattern in (MARKDOWN_LINK, REFERENCE_LINK, AUTOLINK):
        count += len(pattern.findall(text))
        text = pattern.sub(" ", text)
    count += len(HTML_LINK.findall(text))
    return count + len(BARE_URL.findall(re.sub(r"<[^>]*>", " ", text)))


def built_bullets(text):
    """(line number, bullet) of each bullet under the README's "What is built" heading, a bullet
    with the lines Markdown renders as part of it joined, or None when the heading is not
    there."""
    lines = text.splitlines()
    if README_BUILT not in lines:
        return None
    bullets, inside, after_blank = [], False, False
    for number, line in enumerate(lines[lines.index(README_BUILT) + 1:],
                                  start=lines.index(README_BUILT) + 2):
        if line.startswith("#"):
            break
        item = LIST_ITEM.match(line)
        if item:
            bullets.append((number, line[item.end():]))
            inside, after_blank = True, False
        elif not line.strip():
            after_blank = True
        elif inside and (not after_blank or line[:1] in " \t"):
            bullets[-1] = (bullets[-1][0], bullets[-1][1] + " " + line.strip())
            after_blank = False
        else:
            inside = after_blank = False
    return bullets


def readme_built_bullets(root, files):
    violations = []
    for path in files:
        bullets = built_bullets(read_text(path) or "")
        if not bullets:
            violations.append((path, 1, f"no list under a {README_BUILT!r} heading"))
            continue
        for number, bullet in bullets:
            links = links_in(bullet)
            shown = rendered(bullet)
            if len(shown) > README_BULLET_CHARS:
                violations.append((path, number, f"{len(shown)} characters as rendered, more "
                                                 f"than {README_BULLET_CHARS}"))
            if links > README_BULLET_LINKS:
                violations.append((path, number, f"{links} links, more than "
                                                 f"{README_BULLET_LINKS}"))
    return violations


# The README's build section and its check section name what a reader needs to build and to
# check (the acceptance gate's message, part 3), each in a form a script reads: the CMake
# minimum, which CMakeLists.txt's cmake_minimum_required and CMakePresets.json's
# cmakeMinimumRequired must agree on (3.28 is 3.28.0), the macOS libc++ setting, and what
# scripts/check.sh's demo stage needs, ITCH_BROWSER or --without-browser. A section is read as a
# reader sees it: its heading found only outside code fences, closing hashes dropped and spaces
# squeezed, and outside fences the HTML comments, link targets and tags taken out, a link's
# text and a fence's text kept. Each name is matched whole, and must also be read by a line of
# its source that is not a comment, so a renamed setting is caught on both sides. Not held here:
# the compilers and versions tested, the data and memory sizes and the headline's command,
# which no script reads reliably from the tree, nor what the words around each name say. It
# reads Markdown by patterns, not with a parser: it holds against a rewrite that drops a name,
# not against text arranged to get round it.
README_BUILD_SECTION = "## Build and test"
README_CHECK_SECTION = "## Check everything"
README_BUILD_NAMES = (
    ("ITCH_LIBCXX_DIR", "cmake/ItchOptions.cmake", README_BUILD_SECTION),
    ("ITCH_BROWSER", "scripts/check.sh", README_CHECK_SECTION),
    ("--without-browser", "scripts/check.sh", README_CHECK_SECTION),
)
README_BUILD_READS = ("CMakeLists.txt", "CMakePresets.json", "cmake/ItchOptions.cmake",
                      "scripts/check.sh")
CMAKE_MINIMUM = re.compile(r"^cmake_minimum_required\(VERSION (\d+(?:\.\d+)*)", re.MULTILINE)
README_CMAKE = re.compile(r"(?<![\w-])CMake (\d+(?:\.\d+)*)(?![\w-]|\.\d)")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def whole_name(name):
    return re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")


def version_key(version):
    """A version as CMake compares it: 3.28 and 3.28.0 are the same."""
    parts = [int(part) for part in version.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def uncommented(line, inside):
    """A line with its HTML comments taken out, and whether a comment is still open after it."""
    shown, at = "", 0
    while True:
        if inside:
            end = line.find("-->", at)
            if end < 0:
                return shown, True
            at, inside = end + 3, False
        else:
            start = line.find("<!--", at)
            if start < 0:
                return shown + line[at:], False
            shown, at, inside = shown + line[at:start] + " ", start + 4, True


ATX_HEADING = re.compile(r"^ {0,3}(#{1,2})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
CODE_SPAN = re.compile(r"(``.*?``|`[^`]*`)")
UNSEEN = (
    (re.compile(r"^ {0,3}\[[^\]]+\]:\s*\S.*$", re.MULTILINE), ""),  # a reference definition
    (re.compile(r"<((?:https?|mailto):[^<>\s]+)>"), r"\1"),         # an autolink: its address
    (re.compile(r"!\[[^\]]*\](?:\([^)]*\)|\[[^\]]*\])"), " "),       # an image: alt and target
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),                  # a link: its text
    (re.compile(r"\[([^\]]*)\]\[[^\]]*\]"), r"\1"),                # by reference: its text
    (re.compile(r"</?[A-Za-z][^<>]*>"), " "),                       # a tag and its attributes
)


def visible(text):
    """Text outside code fences as a reader sees it: a link's target, an image with its alt
    text, a reference definition and an HTML tag with its attributes taken out, a link's text
    kept; code spans are shown as written. Given a whole paragraph, it reads a target or a tag
    that wraps over lines."""
    parts = CODE_SPAN.split(text)
    for index in range(0, len(parts), 2):
        for pattern, shown in UNSEEN:
            parts[index] = pattern.sub(shown, parts[index])
    return "".join(parts)


def heading_key(line):
    """A level-1 or level-2 heading as it shows, its closing hashes dropped and its spaces
    squeezed ("##  Check everything ##" is "## Check everything"), else None."""
    found = ATX_HEADING.match(line)
    return None if found is None else f"{found[1]} {' '.join((found[2] or '').split())}"


def shown_lines(lines):
    """A section's lines, (text, in a fence), as a reader sees them: each paragraph outside
    fences joined and read by visible(), a fence's lines as written."""
    blocks, prose = [], []
    for line, fenced in lines + [("", True)]:
        if fenced or not line.strip():
            if prose:
                blocks.append(visible("\n".join(prose)))
                prose = []
            blocks.append(line)
        else:
            prose.append(line)
    return "\n".join(blocks[:-1])


def readme_sections(text):
    """Each level-1 or level-2 section of a page as a reader sees it, {heading: (line, text)}:
    a heading is found only outside code fences and HTML comments, and outside fences the
    comments, link targets, images and HTML tags are taken out, a paragraph at a time
    (shown_lines()); a fence's text is kept, since a reader sees it."""
    sections, current, fence, inside = {}, None, None, False
    for number, line in enumerate(text.splitlines(), start=1):
        if fence is not None:
            closing = FENCE.match(line)
            if closing and closing[1][0] == fence[0] and len(closing[1]) >= len(fence) \
                    and not line.strip().strip(fence[0]):
                fence = None
            shown, fenced = line, True
        else:
            began_inside = inside
            shown, inside = uncommented(line, inside)
            opened = None if began_inside else FENCE.match(shown)
            fenced = opened is not None
            if opened:
                fence = opened[1]
            elif not began_inside and heading_key(visible(shown)):
                current = heading_key(visible(shown))
                sections.setdefault(current, (number, []))
                continue
        if current is not None:
            sections[current][1].append((shown, fenced))
    return {heading: (number, shown_lines(lines))
            for heading, (number, lines) in sections.items()}


def source_code(text):
    """A shell or CMake file's lines with their comments taken out: from a # at a line's start
    or after a space."""
    return "\n".join(re.sub(r"(?:^|\s)#.*", "", line) for line in text.splitlines())


def cmake_minimum(root):
    """The CMake minimum CMakeLists.txt and CMakePresets.json agree on, and their violations."""
    lists, presets = root / "CMakeLists.txt", root / "CMakePresets.json"
    found = CMAKE_MINIMUM.search(read_text(lists) or "") if lists.is_file() else None
    if found is None:
        return None, [(lists, 1, "no cmake_minimum_required(VERSION ...) to hold the README's "
                                 "CMake minimum to")]
    try:
        wanted = json.loads(read_text(presets) or "")["cmakeMinimumRequired"]
        preset = ".".join(str(int(wanted[part])) for part in ("major", "minor", "patch")
                          if part in wanted)
    except (OSError, ValueError, KeyError, TypeError):
        return None, [(presets, 1, "no cmakeMinimumRequired to hold the README's CMake minimum "
                                   "to")]
    if version_key(preset) != version_key(found[1]):
        return None, [(presets, 1, f"cmakeMinimumRequired is {preset}, and CMakeLists.txt's "
                                   f"cmake_minimum_required is {found[1]}: the README names one")]
    return found[1], []


def readme_build_names(root, files):
    violations = []
    for path in files:
        sections = readme_sections(read_text(path) or "")
        minimum, wrong = cmake_minimum(root)
        violations += wrong
        wanted = [(whole_name(name), name, source, heading)
                  for name, source, heading in README_BUILD_NAMES]
        for pattern, name, source, heading in wanted:
            code = source_code(read_text(root / source) or "") if (root / source).is_file() else ""
            if not pattern.search(code):
                violations.append((root / source, 1, f"no line here that is not a comment reads "
                                                     f"{name}, and README.md is held to name it: "
                                                     "update README_BUILD_NAMES"))
        if minimum is not None:
            wanted.append((None, f"CMake {minimum}", "CMakeLists.txt", README_BUILD_SECTION))
        for pattern, name, source, heading in wanted:
            if heading not in sections:
                violations.append((path, 1, f"no {heading!r} section outside a code fence, "
                                            f"which must name {name}"))
                continue
            line, shown = sections[heading]
            named = (pattern.search(shown) if pattern else
                     any(version_key(found) == version_key(minimum)
                         for found in README_CMAKE.findall(shown)))
            if not named:
                violations.append((path, line, f"its {heading!r} section does not name {name} "
                                               f"where a reader sees it, and {source} reads it"))
    return violations


# T-PARSE-3 on its bar's own day (r18-16): once results/parse_rate_debian_10302019.md exists,
# no public page says, in a sentence or table row that names T-PARSE-3, the strict decode or
# that day, that the day is not measured yet, that its run is registered or its prediction
# committed, or that T-PARSE-3 has no verdict, whether the words are written by hand or
# generated. With no such file, the words are true, and pass.
PARSE_BAR_DAY_FILE = "results/parse_rate_debian_10302019.md"
PARSE3_NAMED = re.compile(r"T-PARSE-3|strict decode|10302019|30\s+October\s+2019", re.IGNORECASE)
PARSE3_UNRUN = re.compile(
    r"\bnot\s+(?:yet\s+)?(?:been\s+)?measured\b|\ba\s+run\s+is\s+registered\b"
    r"|\bprediction\s+for\s+(?:that|its|the)\s+run\s+is\s+committed\b|\bno\s+verdict\b"
    r"|\bno\s+run\s+has\s+used\s+it\b", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z\[(*`])")


def parse3_day_pages(root):
    return owner_pages(root) + [root / "docs/index.html"] * (root / "docs/index.html").is_file()


def units_of(text):
    """(line, text) of each sentence of prose and each table row, a paragraph's lines joined."""
    units, paragraph = [], []

    def close():
        if paragraph:
            joined = " ".join(line.strip() for _, line in paragraph)
            units.extend((paragraph[0][0], sentence) for sentence in SENTENCE_BREAK.split(joined))
            paragraph.clear()
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip().startswith("|"):
            close()
            units.append((number, line))
        elif not line.strip() or LIST_ITEM.match(line.strip()) or line.startswith("#"):
            close()
            if line.strip():
                paragraph.append((number, line))
        else:
            paragraph.append((number, line))
    close()
    return units


def parse3_bar_day(root, files):
    if not (root / PARSE_BAR_DAY_FILE).is_file():
        return []
    violations = []
    for path in files:
        for number, unit in units_of(read_text(path) or ""):
            view = prose_view(unit, " ")[0]
            said = PARSE3_UNRUN.search(view)
            if said and PARSE3_NAMED.search(view):
                violations.append((path, number, f"{' '.join(said[0].split())!r} of T-PARSE-3, "
                                   f"but {PARSE_BAR_DAY_FILE} exists: say its verdict on "
                                   "10302019 instead"))
    return violations


# WRITEUP.md's generated list of every target missed or not measured, which a stranger reads
# alone (the cold read of 2026-11-14): at most MISSED_LIST_WORDS words as `wc -w` counts the
# lines between its markers, comments included; no ellipsis, no cut cell's "UNCONFIRMED", no
# PMU event code (r0843:u) and no "raw"; that the host's share of a gap is not measured said
# once, above the lines, and "not established" at most once a line.
MISSED_LIST_BEGIN = "<!-- missed targets: begin, generated by scripts/results_table.py"
MISSED_LIST_END = "<!-- missed targets: end -->"
MISSED_LIST_WORDS = 800
MISSED_LIST_REFUSED = re.compile(r"\u2026|\.\.\.|UNCONFIRMED|(?<![\w-])r[0-9a-f]{4}:[a-z]+\b"
                                 r"|\braw\b", re.IGNORECASE)


def writeup_missed_list(root, files):
    violations = []
    for path in files:
        lines = (read_text(path) or "").splitlines()
        begin = next((i for i, line in enumerate(lines) if line.startswith(MISSED_LIST_BEGIN)),
                     None)
        if begin is None or MISSED_LIST_END not in lines[begin:]:
            violations.append((path, 1, "no generated list of every target missed"))
            continue
        end = lines.index(MISSED_LIST_END, begin)
        block = lines[begin + 1:end]
        words = sum(len(line.split()) for line in block)
        if words > MISSED_LIST_WORDS:
            violations.append((path, begin + 1, f"the list runs {words} words, more than "
                                                f"{MISSED_LIST_WORDS}"))
        shares = sum(len(re.findall(r"host's share", line)) for line in block)
        if shares > 1:
            violations.append((path, begin + 1, f"\"host's share\" said {shares} times, not "
                                                "once above the lines"))
        for number, line in enumerate(block, start=begin + 2):
            for match in MISSED_LIST_REFUSED.finditer(line):
                violations.append((path, number, f"{match[0]!r} in the list a stranger reads"))
            if len(re.findall(r"not established", line)) > 1:
                violations.append((path, number, "\"not established\" more than once a line"))
    return violations


@dataclass(frozen=True)
class Gate:
    name: str
    rule: str
    scan: object
    files: object
    # Files the gate reads besides those it scans, each relative to the root, so that the
    # fault areas' trees can be held to hold them too.
    reads: tuple = ()


def gates():
    return (
        Gate("wire-pointer-cast", "no pointer cast to a multi-byte type over wire bytes, named, "
             "C-style or through an alias; it reads casts as written in include/, src/ and "
             "tools/, so one a called function makes elsewhere is not seen",
             wire_pointer_cast, lambda root: cxx_files(root, WIRE_CODE)),
        Gate("bare-branch-hint", "every branch hint or prefetch states a // measured: reason",
             bare_branch_hint, lambda root: cxx_files(root, ALL_CODE)),
        Gate("home-path", "no absolute path that names a user",
             scan_lines(HOME_PATH, "home path: {}"), lambda root: list(walk(root))),
        Gate("private-address", "no private or tailnet IP address",
             scan_lines(PRIVATE_ADDRESS, "private address: {}"), lambda root: list(walk(root))),
        Gate("private-name", "no result, flamegraph, code or script names this machine or its user",
             private_name, results_files),
        Gate("held-vendor", "the vendor whose terms rule out T-TRADE-4 appears in no code, script "
             "or result", held_vendor, lambda root: list(walk(root))),
        Gate("no-conditional-compilation", "no hooks or test-only #if in parser code",
             preprocessor_condition, lambda root: cxx_files(root, PRODUCTION_CODE)),
        Gate("no-abort-on-wire", "no assert, throw or abort in parser code; it reads the calls "
             "it names, not types, so a standard container's .at(), which throws, is not seen",
             aborting_call, lambda root: cxx_files(root, PRODUCTION_CODE + REFERENCE_PARSERS)),
        Gate("toolchain-path", "no hardcoded toolchain path in build files or scripts",
             toolchain_path, lambda root: list(walk(root))),
        Gate("unopened-citation", "no comment in the code cites a file that is not in the "
             "repository, research kept outside it, or a research, experiment, prediction or "
             "review id, and no string a binary prints cites such an id unless "
             "PRINTED_IDS lists it with its reason",
             unopened_citation, citing_files),
        Gate("attribution-without-ledger",
             "the attribution and the headers it includes never include or name the ledger",
             reads_ledger, ledger_free_files),
        Gate("pinned-actions", "every action is pinned to a 40-hex SHA, with its tag in a comment",
             unpinned_action, workflow_files),
        Gate("demo-background", "the demo page has no cream or off-white background",
             demo_background, demo_files),
        Gate("demo-italic-heading", "the demo page has no italic text, and no italic word in a heading",
             demo_italic_heading, demo_files),
        Gate("demo-numbered-label", "the demo page has no numbered 01 / 02 / 03 labels",
             demo_numbered_label, demo_files),
        Gate("demo-pill-button", f"the demo page rounds no corner past {MOST_RADIUS_PX:g}px, so no "
             "button is a pill", demo_pill_button, demo_files),
        Gate("demo-gradient", "the demo page has no gradient, so no gradient hero",
             demo_gradient, demo_files),
        Gate("linux-sampler-rule", "every debian results file of any kind from the Linux "
             "sampler rule's moment on carries the rule's line, passing",
             linux_sampler_rule, results_pages),
        Gate("run-log-kinds", "every process a run-log row gives with its CPU share is given "
             "by one of process_kinds.KINDS, never by its program's name",
             run_log_kinds, run_log_file),
        Gate("spsc-due-time-unmeasured", "BENCHMARKS.md, RESULTS.md and WRITEUP.md each say "
             "that no SPSC latency from the due time is measured, and why",
             spsc_due_time_unmeasured, due_time_pages),
        Gate("owner-words", "no public page says \"the user\" or \"the owner\"",
             owner_words, owner_pages),
        Gate("writeup-words", "WRITEUP.md names no session and no plan, review or experiment id",
             writeup_words, one_page(WRITEUP_PAGE)),
        Gate("writeup-length", f"WRITEUP.md runs {WRITEUP_LENGTH[0]:,} to {WRITEUP_LENGTH[1]:,} "
             "words", writeup_length, one_page(WRITEUP_PAGE)),
        Gate("readme-pitch-length", f"the README has at most {README_PITCH_WORDS} words before "
             f"its headline table, and links {' and '.join(README_PITCH_LINKS)} there",
             readme_pitch_length, one_page(README_PAGE)),
        Gate("parse3-bar-day", "once T-PARSE-3's bar's day has a results file, no public "
             "page says that day is not measured or that T-PARSE-3 has no verdict",
             parse3_bar_day, parse3_day_pages),
        Gate("writeup-missed-list", f"WRITEUP.md's list of every target missed runs at most "
             f"{MISSED_LIST_WORDS} words, with no ellipsis, cut cell or event code",
             writeup_missed_list, one_page(WRITEUP_PAGE)),
        Gate("readme-built-bullets", f"each bullet of the README's {README_BUILT!r} list has at "
             f"most {README_BULLET_CHARS} characters as rendered and at most "
             f"{README_BULLET_LINKS} link", readme_built_bullets, one_page(README_PAGE)),
        Gate("readme-build-names", "the README's build and check sections name, where a "
             "reader sees them, the CMake minimum CMakeLists.txt and CMakePresets.json agree "
             "on, the macOS libc++ setting, ITCH_BROWSER and --without-browser, each read by "
             "its source", readme_build_names, one_page(README_PAGE),
             README_BUILD_READS),
    )


def run_gate(gate, root):
    """Prints a gate's verdict and returns True if it passed."""
    files = gate.files(root)
    if not files:
        print(f"gates: FAIL {gate.name}: scanned no files")
        return False
    violations = gate.scan(root, files)
    for path, line, what in violations:
        print(f"gates: FAIL {gate.name} {relative(root, path)}:{line}: {what}")
    if violations:
        return False
    print(f"gates: ok {gate.name}: {len(files)} files, rule: {gate.rule}")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--only", action="append", default=[], metavar="NAME")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    chosen = [gate for gate in gates() if not args.only or gate.name in args.only]
    if not chosen:
        print(f"gates: no gate named {args.only}", file=sys.stderr)
        return 2
    if args.list:
        for gate in chosen:
            print(f"{gate.name}\t{gate.rule}")
        return 0
    root = args.root.resolve()
    # Every passing gate's line first and every failure after, so that the end of the output,
    # the last 20 lines check.sh shows of a failed stage, holds as many failures as fit there;
    # the stage's log holds them all. A gate that raises, or exits with any code, is a failure
    # with a line of its own, its traceback on stderr, and what the gates before it said is
    # still printed; a KeyboardInterrupt is not caught.
    passed, failed = [], []
    for gate in chosen:
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                ok = run_gate(gate, root)
        except (Exception, SystemExit) as error:
            traceback.print_exc()
            out.write(f"gates: FAIL {gate.name}: raised {type(error).__name__}: {error}\n")
            ok = False
        (passed if ok else failed).append((gate.name, out.getvalue()))
    for _, said in passed + failed:
        print(said, end="")
    print(f"gates: {len(passed)} of {len(chosen)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
