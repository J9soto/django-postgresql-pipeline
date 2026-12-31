"""Catalog checks for ordinary and partitioned PostgreSQL tables."""
import json
from pathlib import Path

RULES = {"MissingPrimaryKey", "InvalidIndex", "UnvalidatedConstraint",
         "MissingForeignKeyIndex", "PartialForeignKeyIndex"}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate schema policy key")
        result[key] = value
    return result


def read_policy():
    path = Path(__file__).with_name("schema.json")
    p = json.loads(path.read_text(encoding="utf8"), object_pairs_hook=unique)
    if (not isinstance(p, dict) or set(p) != {"version", "schemas", "rules"}
            or type(p["version"]) is not int or p["version"] < 1
            or not isinstance(p["schemas"], list) or not p["schemas"]
            or not all(isinstance(s, str) and s.strip() for s in p["schemas"])
            or len(set(p["schemas"])) != len(p["schemas"])
            or not isinstance(p["rules"], dict) or set(p["rules"]) != RULES
            or any(v not in ("BLOCK", "WARN") for v in p["rules"].values())):
        raise ValueError("Invalid schema policy")
    return p


def coverage(columns, indexes):
    result = "missing"
    for name, method, valid, partial, keys in indexes:
        if valid and method == "btree" and sorted(keys[:len(columns)]) == sorted(columns):
            if not partial:
                return "full"
            result = "partial"
    return result


def evaluate(tables, indexes, constraints, policy):
    findings = []
    counts = {"full": 0, "partial": 0, "missing": 0}

    def record(rule, obj):
        findings.append(dict(rule=rule, level=policy["rules"][rule],
                             table=table, object=obj))

    if not tables or set(policy["schemas"]) != {schema for schema, _ in tables.values()}:
        raise ValueError("One or more configured schemas have no tables")
    for oid, (schema, name) in sorted(tables.items(), key=lambda pair: pair[1]):
        table = schema + "." + name
        keys = constraints.get(oid, [])
        candidates = indexes.get(oid, [])
        if not any(kind == "p" for _, kind, _, _ in keys):
            record("MissingPrimaryKey", name)
        for index, _, valid, _, _ in candidates:
            if not valid:
                record("InvalidIndex", index)
        for key, kind, validated, columns in keys:
            if not validated:
                record("UnvalidatedConstraint", key)
            if kind == "f":
                status = coverage(columns, candidates)
                counts[status] += 1
                if status != "full":
                    record(status.title() + "ForeignKeyIndex", key)
    decision = "BLOCK" if any(x["level"] == "BLOCK" for x in findings) else (
        "WARN" if findings else "PASS")
    return dict(version=policy["version"], tables=len(tables), foreign_keys=counts,
                decision=decision, findings=findings)


def inspect_database(db):
    policy = read_policy()
    with db.cursor() as cur:
        cur.execute("""SELECT t.oid, n.nspname, t.relname
            FROM pg_catalog.pg_class t JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace
            WHERE t.relkind IN ('r','p') AND n.nspname::text = ANY(%s::text[])""",
                    [policy["schemas"]])
        tables = {oid: (schema, name) for oid, schema, name in cur.fetchall()}
        ids = [list(tables)]
        cur.execute("""SELECT i.indrelid, c.relname, a.amname,
            i.indisvalid AND i.indisready AND i.indislive,
            i.indpred IS NOT NULL, i.indkey::text, i.indnkeyatts
            FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class c ON c.oid=i.indexrelid
            JOIN pg_catalog.pg_am a ON a.oid=c.relam
            WHERE i.indrelid = ANY(%s::oid[]) ORDER BY i.indrelid, c.relname""", ids)
        indexes = {}
        for oid, name, method, valid, partial, keys, size in cur.fetchall():
            indexes.setdefault(oid, []).append(
                (name, method, valid, partial, list(map(int, keys.split()))[:size]))
        cur.execute("""SELECT conrelid, conname, contype, convalidated, conkey
            FROM pg_catalog.pg_constraint WHERE conrelid = ANY(%s::oid[])
            AND contype IN ('p','f','c','u','x') ORDER BY conrelid, conname""", ids)
        constraints = {}
        for oid, name, kind, valid, columns in cur.fetchall():
            constraints.setdefault(oid, []).append((name, kind, valid, columns))
    return evaluate(tables, indexes, constraints, policy)


def enforce(db):
    report = inspect_database(db)
    print(json.dumps(report, sort_keys=True), flush=True)
    if report["decision"] == "BLOCK":
        raise RuntimeError("PostgreSQL schema policy blocked this build")
