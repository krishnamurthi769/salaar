#!/usr/bin/env python3
"""Stop secrets from entering Git. Standard library only, so CI needs no install.

    python deploy/scripts/scan_secrets.py --tracked            every tracked file
    python deploy/scripts/scan_secrets.py --staged             what is about to be committed
    python deploy/scripts/scan_secrets.py --diff BASE HEAD     lines added between two commits
    python deploy/scripts/scan_secrets.py --tracked --env-file .env

`--env-file` also looks for the exact secret values in that file. Findings report the
path, the line and the rule. They never contain the matched value.

This is a pattern scanner of the current tree, not of Git history. It can miss a secret in
an unusual format, so it is a safeguard and not proof that a repository is clean.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

#: Kept in step with config/settings/signing_key.py by a test.
PLACEHOLDER_PREFIXES = (
    "insecure-", "django-insecure-", "replace", "change-", "change_", "change ", "changeme",
    "changethis", "your-", "your_", "your ", "yoursecret", "example", "<",
)

FORBIDDEN_PATHS = (
    ("environment file", re.compile(r"(^|/)\.env(\.(?!example$)[^/]+)?$")),
    ("database file", re.compile(r"\.sqlite3(-\w+)?$")),
    ("user uploads", re.compile(r"^media/")),
    ("private key file", re.compile(r"(\.(pem|p12|pfx|key)|(^|/)id_(rsa|ed25519))$")),
    ("service account file", re.compile(r"firebase-adminsdk[^/]*\.json$")),
)

CONTENT_RULES = (
    ("API key", re.compile(rb"\bsk[-_][A-Za-z0-9_-]{20,}")),
    ("Razorpay live key", re.compile(rb"\brzp_live_[A-Za-z0-9]{8,}")),
    ("AWS access key", re.compile(rb"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,})")),
    ("Google API key", re.compile(rb"\bAIza[0-9A-Za-z_-]{30,}")),
    ("private key block", re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)

#: `NAME = value`, `NAME: value` or `NAME: str = value`. A quoted value may hold any character.
ASSIGN = (rb"""["']?\s*(?::\s*(?:\w+\s*=\s*)?|(?<![=!<>])=(?!=)\s*)"""
          rb"""(?:"([^"]+)"|'([^']+)'|([^\s"',#)]+))""")
SIGNING_KEY = re.compile(rb"\b\w*SECRET_KEY" + ASSIGN)
#: This project's own credentials. Short values are examples, so a length floor applies.
NAMED_SECRET = re.compile(
    rb"\b(?:RAZORPAY_KEY_SECRET|RAZORPAY_WEBHOOK_SECRET|SARVAM_API_KEY|OPENAI_API_KEY|"
    rb"ANTHROPIC_API_KEY)" + ASSIGN)
NAMED_SECRET_MIN_LENGTH = 16
#: Forms that refer to a key rather than contain one.
NOT_A_VALUE = re.compile(
    rb"^(\$[{(A-Z_]|\.\.\.|env\(|env\.|os\.|settings\.|None$|\w*SECRET_KEY$|\{|str$|\[|config\.)")

#: Exact synthetic values allowed in exact files, by SHA-256. A different value in the same
#: file is still reported, so a real key pasted into a CI or test file is caught.
ALLOWED_VALUES = {
    ".github/workflows/ci.yml": {
        "5e33be275c1476f1326c556f743f28b9550ea5a055822d5b3976e809785b2c50",
        "18cf182e2274543bc0303f29110e826315aad56b5e2ed74141f48f96119cbc2e",
        "65d7c10275eee579355c2d4dbf853e4e4e25b8eca97bfdcef3064d079f0b4a87",
    },
    "apps/core/tests/test_signing_key.py": {
        "b49688d91597f5ff9bb8e3aaf3b02da7ffe52cd7fb0ba9fd3e1d060a7fb58576",
        "821677673df4763634f247848176c3530bf1a66b9c4a6a8790c0f602376be952",
    },
    "apps/guardrails/tests/test_output_guardrail.py": {
        "3631b5f17840df1cb0575b3708c982cf0ad5f89a00a1b1af1dcdf21f75b9a1cf",
    },
    "apps/guardrails/tests/test_pii.py": {
        "3631b5f17840df1cb0575b3708c982cf0ad5f89a00a1b1af1dcdf21f75b9a1cf",
    },
    "apps/ops/tests/test_security.py": {
        "18cf182e2274543bc0303f29110e826315aad56b5e2ed74141f48f96119cbc2e",
    },
    "apps/ops/tests/test_verify.py": {
        "3c7936e7baf021de2689e47d8f1cb5e1a083e7562622881a42138ddaf57c2231",
        "d7712fa9af0ef6ba32160e0e41eea467bf121bb4bf8b62e54ccd7e00a9e45c79",
    },
    "apps/ops/verify.py": {
        "2f96cfe445af62685d01e5e38983fab6da3338298c76fb294c9a1e95aa82b5d0",
    },
    "config/settings/postgres_test.py": {
        "ed92bbcd62f12cb0558bed71af394ff774e57e2933badfbdbd33e6cab873add8",
    },
    "config/settings/test.py": {
        "ed92bbcd62f12cb0558bed71af394ff774e57e2933badfbdbd33e6cab873add8",
    },
    "docs/WINDOWS.md": {
        "b5c9089c6fd1518e06eb3c39b696e9037e610b1d3605ed9a7500391ecf694267",
    },
}


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def split_names(raw: bytes) -> list[str]:
    return [name.decode("utf-8", "surrogateescape") for name in raw.split(b"\0") if name]


def tracked() -> list[tuple[str, bytes]]:
    items = []
    for name in split_names(git("ls-files", "-z")):
        path = Path(name)
        items.append((name, path.read_bytes() if path.is_file() else b""))
    return items


def staged() -> list[tuple[str, bytes]]:
    names = split_names(git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z"))
    return [(name, git("show", f":{name}")) for name in names]


def added_lines(raw_diff: bytes) -> bytes:
    """Added lines placed at their real line numbers, so findings point to the right line.

    Only content after a hunk header counts, so an added line that begins `++ ` cannot be
    mistaken for a file header.
    """
    lines: dict[int, bytes] = {}
    number = None
    for line in raw_diff.split(b"\n"):
        hunk = re.match(rb"@@ -\S+ \+(\d+)", line)
        if hunk:
            number = int(hunk.group(1))
        elif number is not None and line.startswith(b"+"):
            lines[number] = line[1:]
            number += 1
    return b"\n".join(lines.get(i, b"") for i in range(1, max(lines, default=0) + 1))


def diff(base: str, head: str) -> list[tuple[str, bytes]]:
    """Only the lines the change adds, so existing findings do not repeat."""
    names = split_names(git("diff", "--name-only", "--diff-filter=ACMRT", "-z", base, head))
    items = []
    for name in names:
        raw = git("--literal-pathspecs", "diff", "-U0", "--no-color", "--no-ext-diff",
                  base, head, "--", name)
        if b"\n@@ " not in raw:
            # Git shows no lines for a file it calls binary, UTF-16 included.
            items.append((name, git("show", f"{head}:{name}")))
        else:
            items.append((name, added_lines(raw)))
    return items


def as_text(data: bytes) -> bytes:
    """PowerShell can write UTF-16 by default, which would otherwise look binary."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace").encode("utf-8")
    return data


def is_placeholder(value: bytes) -> bool:
    text = value.decode("utf-8", "replace").strip().lower()
    return not text or text.startswith(PLACEHOLDER_PREFIXES) or bool(NOT_A_VALUE.match(value))


def env_values(path: str) -> dict[str, bytes]:
    """Secret-named values from an env file, for exact matching. Never printed."""
    values = {}
    for line in Path(path).read_bytes().splitlines():
        line = line.strip()
        if line.startswith(b"#") or b"=" not in line:
            continue
        key, value = line.split(b"=", 1)
        value = value.strip().strip(b"\"'")
        named = re.search(rb"KEY|SECRET|PASSWORD|WEBHOOK", key)
        if named and len(value) >= 12 and not is_placeholder(value):
            values[key.decode()] = value
    return values


def assigned_value(match: re.Match) -> bytes:
    """The value from an assignment. An unquoted `$name` is a variable reference, so it is
    treated as no value. A quoted value beginning `$` is kept, as real keys can."""
    unquoted = match.group(3)
    if unquoted is not None and unquoted.startswith(b"$"):
        return b""
    return match.group(1) or match.group(2) or unquoted


def line_matches(line: bytes):
    """Every (rule, value) a line contains."""
    for rule, pattern in CONTENT_RULES:
        for match in pattern.finditer(line):
            yield rule, match.group(0)
    for match in SIGNING_KEY.finditer(line):
        value = assigned_value(match)
        if not is_placeholder(value):
            yield "signing key value", value
    for match in NAMED_SECRET.finditer(line):
        value = assigned_value(match)
        if len(value) >= NAMED_SECRET_MIN_LENGTH and not is_placeholder(value):
            yield "credential value", value


def scan(items: list[tuple[str, bytes]], exact: dict[str, bytes] | None = None) -> list[str]:
    findings = []
    for name, data in items:
        posix = name.replace("\\", "/")
        data = as_text(data)
        for rule, pattern in FORBIDDEN_PATHS:
            if pattern.search(posix):
                findings.append(f"{posix}: {rule} must not be committed")
        for key, value in (exact or {}).items():
            if value in data:
                findings.append(f"{posix}: contains the real value of {key}")
        if b"\0" in data:
            continue
        allowed = ALLOWED_VALUES.get(posix, ())
        for number, line in enumerate(data.split(b"\n"), 1):
            for rule, value in line_matches(line):
                if hashlib.sha256(value).hexdigest() not in allowed:
                    findings.append(f"{posix}:{number}: {rule}")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--tracked", action="store_true")
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--diff", nargs=2, metavar=("BASE", "HEAD"))
    parser.add_argument("--env-file")
    args = parser.parse_args()

    if args.tracked:
        items = tracked()
    elif args.staged:
        items = staged()
    else:
        items = diff(*args.diff)
    findings = scan(items, env_values(args.env_file) if args.env_file else None)

    for finding in findings:
        print(finding)
    print(f"Scanned {len(items)} file(s): {len(findings)} finding(s).")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
