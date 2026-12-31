"""Recompute migration evidence using the protected base checker."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def validate(raw, expected):
    actual = json.loads(raw, object_pairs_hook=unique)
    if json.dumps(actual, sort_keys=True, allow_nan=False) != json.dumps(expected, sort_keys=True, allow_nan=False):
        raise ValueError("migration evidence differs from replay")
    if expected["execution_authorized"] is not False:
        raise ValueError("unexpected execution permission")
    return {"PASS": 0, "REVIEW": 2, "BLOCK": 3}[expected["decision"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    for sha in (args.base, args.revision):
        if not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError("full commit SHA required")
    subprocess.run(["git", "merge-base", "--is-ancestor", args.base, args.revision],
                   check=True, timeout=30)
    run = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).with_name("check.py")),
                          "--base", args.base], stdout=subprocess.PIPE, timeout=120)
    expected = json.loads(run.stdout, object_pairs_hook=unique)
    if expected["base"] != args.base or expected["revision"] != args.revision:
        raise ValueError("unexpected checkout")
    code = validate(args.report.read_bytes(), expected)
    if code != run.returncode:
        raise ValueError("checker exit mismatch")
    print("Verified migration report", args.revision, expected["decision"])
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, RecursionError):
        sys.exit(4)
