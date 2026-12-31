"""Compare two committed Git trees. Never import candidate migrations."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

CODES = {"PASS": 0, "REVIEW": 2, "BLOCK": 3, "INCOMPLETE": 4}
POLICY = "tools/dbre/rules.json"


def git(*args):
    return subprocess.check_output(["git", *args], timeout=60)


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate rule or key")
        result[key] = value
    return result


def policy(raw):
    data = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(data, dict) or set(data) != {"version", "actions"}:
        raise ValueError("expected version and actions")
    actions = data["actions"]
    if type(data["version"]) is not int or data["version"] < 1 or not isinstance(actions, dict) or not actions:
        raise ValueError("invalid version or empty policy")
    for key, value in actions.items():
        if not re.fullmatch("[A-Z][A-Za-z0-9]*", key) or value not in ("PASS", "REVIEW", "BLOCK"):
            raise ValueError("invalid action or decision")
    return data


def sql_statements(text):
    """Small lexical scanner for standard PostgreSQL strings, not a SQL grammar."""
    if len(text) > 262144 or "\x00" in text:
        raise ValueError
    i = depth = 0
    row = []
    word = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")
    while i < len(text):
        c = text[i]
        if text.startswith("--", i):
            i += 2
            while i < len(text) and text[i] not in "\r\n":
                i += 1
        elif text.startswith("/*", i):
            i += 2
            level = 1
            while level and i < len(text):
                if text.startswith("/*", i):
                    level += 1
                    i += 2
                elif text.startswith("*/", i):
                    level -= 1
                    i += 2
                else:
                    i += 1
            if level:
                raise ValueError
        elif c in ("'", '"'):
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    raise ValueError
                if text[i] == c:
                    i += 1
                    if i == len(text) or text[i] != c:
                        break
                i += 1
            else:
                raise ValueError
            row.append(("quoted", depth))
        elif c == ";":
            if depth:
                raise ValueError
            if row:
                yield row
            row = []
            i += 1
        elif c in ("$", "\\") or not c.isascii():
            raise ValueError
        elif c in "()":
            depth += 1 if c == "(" else -1
            if depth < 0:
                raise ValueError
            i += 1
        elif match := word.match(text, i):
            row.append((match[0].upper(), depth))
            i = match.end()
        else:
            i += 1
    if depth:
        raise ValueError
    if row:
        yield row


def sql_findings(value, label, rules):
    if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
        return [(label + " nonliteral", "INCOMPLETE")]
    result = []
    try:
        for number, tokens in enumerate(sql_statements(value.value), 1):
            place = f"{label} statement {number}"
            top = [word for word, depth in tokens if depth == 0]
            words = {word for word, _ in tokens}
            if words & {"DELETE", "TRUNCATE", "DROP"}:
                result.append((place + " destructive keyword", rules.get("DestructiveSQL", "INCOMPLETE")))
            if not top or top[0] not in {"SELECT", "CREATE", "ALTER", "INSERT", "UPDATE",
                                         "DELETE", "TRUNCATE", "DROP", "COMMENT", "WITH"}:
                result.append((place + " unsupported command", "INCOMPLETE"))
            elif top[0] == "UPDATE" and "WHERE" not in top:
                result.append((place + " no outer WHERE", rules.get("UnfilteredUpdate", "INCOMPLETE")))
            elif top[0] == "WITH" and "UPDATE" in words:
                result.append((place + " complex update", "INCOMPLETE"))
            if words & {"FUNCTION", "PROCEDURE", "EXECUTE", "PROGRAM", "TRIGGER", "RULE"}:
                result.append((place + " executable body", "INCOMPLETE"))
            result.append((place + " SQL review", "REVIEW"))
    except ValueError:
        result.append((label + " unsupported or malformed SQL", "INCOMPLETE"))
    return result or [(label + " empty SQL", "REVIEW")]


def inspect_operation(item, rules, prefix=""):
    if not (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute)
            and isinstance(item.func.value, ast.Name) and item.func.value.id == "migrations"):
        return [(prefix + "unrecognized expression", "INCOMPLETE")]
    action = item.func.attr
    label = prefix + action
    results = [(label, rules.get(action, "INCOMPLETE"))]
    if prefix and action == "AlterField":
        results.append((label + " nested history unsupported", "INCOMPLETE"))
    kwargs = {kw.arg: kw.value for kw in item.keywords}
    if None in kwargs or any(isinstance(arg, ast.Starred) for arg in item.args):
        return results + [(label + " expanded arguments", "INCOMPLETE")]

    def argument(name, position):
        return kwargs.get(name, item.args[position] if len(item.args) > position else None)

    if action == "AddField":
        field = argument("field", 2)
        if not isinstance(field, ast.Call) or not ast.unparse(field.func).startswith("models."):
            return results + [(label + " unresolved field", "INCOMPLETE")]
        options = {kw.arg: kw.value for kw in field.keywords}
        null = options.get("null", ast.Constant(False))
        if None in options or not isinstance(null, ast.Constant) or type(null.value) is not bool:
            return results + [(label + " unresolved nullability", "INCOMPLETE")]
        if not null.value:
            defaults = [options[k] for k in ("default", "db_default") if k in options]
            if not defaults or all(isinstance(d, ast.Constant) and d.value is None for d in defaults):
                results.append((label + " required without explicit default",
                                rules.get("RequiredFieldWithoutDefault", "INCOMPLETE")))
            else:
                results.append((label + " verify default and existing rows", "REVIEW"))
    if action == "RunSQL":
        for name, pos in (("sql", 0), ("reverse_sql", 1)):
            value = argument(name, pos)
            if name == "reverse_sql" and (value is None or
                    isinstance(value, ast.Constant) and value.value is None):
                continue
            results.extend(sql_findings(value, label + " " + name, rules))
    nested = {"SeparateDatabaseAndState": (("database_operations", 0), ("state_operations", 1)),
              "RunSQL": (("state_operations", 2),)}.get(action, ())
    for key, position in nested:
        value = argument(key, position)
        if value is None or isinstance(value, ast.Constant) and value.value is None:
            continue
        if not isinstance(value, (ast.List, ast.Tuple)):
            results.append((label + " unresolved " + key, "INCOMPLETE"))
            continue
        for index, child in enumerate(value.elts):
            results.extend(inspect_operation(child, rules, f"{label}.{key}[{index}]."))
    return results


def inspect_source(source, rules):
    tree = ast.parse(source)
    classes = [x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == "Migration"]
    if len(classes) != 1:
        raise ValueError("missing or ambiguous Migration class")
    cls = classes[0]
    assignments = [x for x in cls.body if isinstance(x, ast.Assign) and
                   len(x.targets) == 1 and ast.unparse(x.targets[0]) == "operations"]
    if len(assignments) != 1 or not isinstance(assignments[0].value, (ast.List, ast.Tuple)):
        raise ValueError("use one literal operations list")
    items = assignments[0].value.elts
    if not items:
        return [("empty operations", "REVIEW")]
    results = []
    for item in items:
        results.extend(inspect_operation(item, rules))
    ordinary = {"dependencies", "operations", "initial"}
    if (cls.decorator_list or [ast.unparse(b) for b in cls.bases] != ["migrations.Migration"]
            or cls.keywords or any(not isinstance(x, ast.Assign) or len(x.targets) != 1
                or ast.unparse(x.targets[0]) not in ordinary for x in cls.body)
            or any(x is not cls and not isinstance(x, (ast.Import, ast.ImportFrom)) for x in tree.body)):
        results.append(("additional Python or migration options", "REVIEW"))
    return results


def field_history(source, app, load, rules):
    """Follow a single same-app dependency chain for direct AlterField calls."""
    def sequence(node):
        if not isinstance(node, (ast.List, ast.Tuple)):
            raise ValueError("nonliteral sequence")
        return node.elts

    def literal(node):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            raise ValueError("nonliteral name")
        return node.value.lower()

    def parse(raw):
        classes = [x for x in ast.parse(raw).body if isinstance(x, ast.ClassDef) and x.name == "Migration"]
        if len(classes) != 1:
            raise ValueError("ambiguous class")
        fields = {}
        for stmt in classes[0].body:
            if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
                raise ValueError("dynamic class")
            name = ast.unparse(stmt.targets[0])
            if name in fields or name in ("replaces", "run_before"):
                raise ValueError("unsupported history")
            fields[name] = stmt.value
        return fields, sequence(fields["operations"])

    def args(op):
        if not isinstance(op, ast.Call) or op.args or any(k.arg is None for k in op.keywords):
            raise ValueError("unsupported operation form")
        return {k.arg: k.value for k in op.keywords}

    def previous(fields, earlier, model, name):
        visited = set()
        while True:
            for op in reversed(earlier):
                kw = args(op)
                kind = ast.unparse(op.func)
                if kind == "migrations.CreateModel":
                    if literal(kw["name"]) == model:
                        for pair in sequence(kw["fields"]):
                            key, field = sequence(pair)
                            if literal(key) == name:
                                return field
                        raise ValueError("no such field")
                elif kind in ("migrations.AddField", "migrations.AlterField", "migrations.RemoveField"):
                    if literal(kw["model_name"]) == model and literal(kw["name"]) == name:
                        return kw["field"]
                elif kind not in ("migrations.AddIndex", "migrations.RemoveIndex",
                                  "migrations.AddConstraint", "migrations.RemoveConstraint"):
                    raise ValueError("intervening operation")
            parents = []
            for pair in sequence(fields["dependencies"]):
                label, ref = sequence(pair)
                if literal(label) == app.lower():
                    if not isinstance(ref, ast.Constant) or not isinstance(ref.value, str):
                        raise ValueError("dynamic dependency")
                    parents.append(ref.value)
            if len(parents) != 1 or parents[0] in visited or not parents[0].isidentifier() and not re.fullmatch(r"[0-9][A-Za-z0-9_]*", parents[0]):
                raise ValueError("unresolved dependency")
            visited.add(parents[0])
            fields, earlier = parse(load(parents[0]))

    def shape(field):
        if not isinstance(field, ast.Call) or ast.unparse(field.func) != "models.CharField":
            raise ValueError("unsupported field type")
        kw = args(field)
        length = ast.literal_eval(kw["max_length"])
        nullable = ast.literal_eval(kw.get("null", ast.Constant(False)))
        if type(length) is not int or length <= 0 or type(nullable) is not bool:
            raise ValueError("unknown length or nullability")
        return length, nullable

    out = []
    try:
        fields, operations = parse(source)
        for i, op in enumerate(operations):
            if not isinstance(op, ast.Call) or ast.unparse(op.func) != "migrations.AlterField":
                continue
            kw = args(op)
            model, name = literal(kw["model_name"]), literal(kw["name"])
            old = previous(fields, operations[:i], model, name)
            if any(isinstance(x, ast.Call) and ast.unparse(x.func) == "models.CharField"
                   for x in (old, kw["field"])):
                before, was_null = shape(old)
                after, now_null = shape(kw["field"])
                note = f"{model}.{name} length {before} -> {after}, null {was_null} -> {now_null}"
                out.append((note, "REVIEW"))
                if after < before:
                    out.append((note + " shortened", rules.get("ShorterCharField", "INCOMPLETE")))
                if was_null and not now_null:
                    out.append((note + " required", rules.get("NullableToRequired", "INCOMPLETE")))
            else:
                out.append((f"{model}.{name} outside CharField comparison", "REVIEW"))
    except (KeyError, TypeError, ValueError, SyntaxError, subprocess.CalledProcessError):
        out.append(("unresolved field history", "INCOMPLETE"))
    return out


def assess(base):
    base = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").decode().strip()
    head = git("rev-parse", "HEAD").decode().strip()
    raw = git("show", base + ":" + POLICY)
    data = policy(raw)
    changes = git("diff", "--no-ext-diff", "--no-renames", "--name-status", "-z", base, head).split(b"\0")[:-1]
    results = []
    controls = ("tools/dbre/", ".github/workflows/")
    for status, path in zip(changes[::2], changes[1::2]):
        path = path.decode()
        if path.startswith(controls):
            if path == POLICY:
                candidate = policy(git("show", head + ":" + POLICY))
                if candidate["version"] <= data["version"]:
                    raise ValueError("increase the policy version")
            results.append((path, "control change", "REVIEW"))
        if "migrations" not in path.split("/")[:-1] or not path.endswith(".py"):
            continue
        if status != b"A":
            results.append((path, "changed existing migration history", "BLOCK"))
            continue
        if not git("ls-tree", head, "--", path).startswith(b"100"):
            raise ValueError("expected a regular migration file")
        source = git("show", head + ":" + path)
        if path.endswith("/__init__.py") and not source.strip():
            continue
        findings = inspect_source(source, data["actions"])
        if any(label == "AlterField" for label, _ in findings):
            folder = Path(path).parent
            def load(parent):
                return git("show", head + ":" + (folder / (parent + ".py")).as_posix())
            findings.extend(field_history(source, folder.parent.name, load, data["actions"]))
        for action, verdict in findings:
            results.append((path, action, verdict))
    verdict = max((row[2] for row in results), key=CODES.get, default="PASS")
    return dict(base=base, revision=head, policy_version=data["version"],
                policy_sha256=hashlib.sha256(raw).hexdigest(), findings=results,
                decision=verdict, execution_authorized=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    try:
        report = assess(args.base)
    except (OSError, SyntaxError, ValueError, subprocess.SubprocessError, RecursionError) as exc:
        report = dict(decision="INCOMPLETE", reason=str(exc)[:180], execution_authorized=False)
    print(json.dumps(report, indent=2))
    sys.exit(CODES[report["decision"]])
