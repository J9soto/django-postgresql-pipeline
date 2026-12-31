"""Review changed direct QuerySet methods without importing application code."""
import argparse
import ast
from pathlib import Path
import subprocess
import sys


def methods(source, path):
    result = {}
    for cls in ast.parse(source, filename=path).body:
        if not isinstance(cls, ast.ClassDef):
            continue
        if not (cls.name.endswith("QuerySet") or any(
                ast.unparse(b).split(".")[-1] == "QuerySet" for b in cls.bases)):
            continue
        for fn in cls.body:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and not fn.name.startswith("_"):
                result[cls.name + "." + fn.name] = fn
    return result


def review(before, after, path):
    old = methods(before, path)
    new = methods(after, path)
    for name in sorted(old.keys() - new.keys()):
        yield name, "public method removed or renamed"
    for name, fn in new.items():
        if name in old and ast.dump(old[name]) == ast.dump(fn):
            continue
        yield name, "changed"
        for node in ast.walk(fn):
            if isinstance(node, ast.Attribute) and node.attr in {"objects", "_default_manager", "_base_manager"}:
                yield name, f"line {node.lineno} inspect manager access for lost caller filters"
            if isinstance(node, ast.Call):
                op = ast.unparse(node.func)
                if op in {"list", "tuple", "len", "bool", "set"} and node.args and any(
                        isinstance(x, ast.Name) and x.id == "self" for x in ast.walk(node.args[0])):
                    yield name, f"line {node.lineno} inspect possible eager evaluation via {op}"
                if op.startswith("self.") and op.split(".")[-1] in {"update", "delete", "bulk_update", "bulk_create"}:
                    yield name, f"line {node.lineno} review write invariants and transaction scope"


def git(*args):
    return subprocess.check_output(["git", *args], timeout=30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("--app", default=".", help="optional project subtree")
    args = parser.parse_args()
    root = Path.cwd()
    app = root / args.app
    if not app.resolve().is_relative_to(root) or app.resolve() != app or not app.is_dir():
        raise ValueError("expected a project directory inside the checkout")
    if Path(git("rev-parse", "--show-toplevel").decode().strip()) != root:
        parser.error("run from repository root")
    base = git("rev-parse", "--verify", "--end-of-options", args.base + "^{commit}").decode().strip()
    tracked = git("--literal-pathspecs", "ls-tree", "-rz", "--name-only", base, "--", args.app).decode().split(chr(0))
    current = git("--literal-pathspecs", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", args.app).decode().split(chr(0))
    count = flags = 0
    for path in sorted(set(tracked + current)):
        if not path.endswith(".py") or "migrations" in Path(path).parts:
            continue
        p = root / path
        if p.is_symlink() or p.resolve() != p:
            raise ValueError("linked source " + path)
        before = git("show", base + ":" + path) if path in tracked else b""
        after = p.read_bytes() if p.exists() else b""
        if before == after:
            continue
        for name, message in review(before, after, path):
            print(path, name, message)
            count += message == "changed"
            flags += message != "changed"
    print("Base", base, "changed methods", count, "review findings", flags)
    return 2 if flags else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, SyntaxError, UnicodeError, ValueError, subprocess.SubprocessError) as exc:
        print("INCOMPLETE", exc, file=sys.stderr)
        sys.exit(4)
