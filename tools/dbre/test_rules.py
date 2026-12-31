"""Run from the project root. Synthetic snippets only."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import field_history, inspect_source, policy, CODES
from querysets import review
from database import verify


class Controls(unittest.TestCase):
    def test_evidence(self):
        import json
        from evidence import validate
        expected = dict(base="a", revision="b", policy_sha256="c", findings=[],
                        execution_authorized=False, decision="PASS")
        for decision, code in [("PASS", 0), ("REVIEW", 2), ("BLOCK", 3)]:
            report = dict(expected, decision=decision)
            self.assertEqual(validate(json.dumps(report), report), code)
        for key, value in dict(base="x", revision="y", policy_sha256="z", findings=[1],
                               execution_authorized=0, decision="BLOCK", extra=True).items():
            with self.assertRaises(ValueError):
                validate(json.dumps(dict(expected, **{key: value})), expected)
        for raw in ('{}', '{', '{"decision":"PASS",' + json.dumps(expected)[1:]):
            with self.assertRaises(ValueError):
                validate(raw, expected)

    def test_connection_boundary(self):
        env = dict(PGHOST="127.0.0.1", PGPORT="45678", PGUSER="ci", PGDATABASE="ci")
        db = dict(ENGINE="django.db.backends.postgresql", HOST=env["PGHOST"],
                  PORT=45678, NAME="ci", USER="ci")
        verify({"default": db}, env)
        for override in [dict(NAME="other"), dict(USER="other"), dict(PORT=5432),
                         dict(HOST="other"), dict(ENGINE="django.db.backends.sqlite3"),
                         dict(OPTIONS={"service":"other"}), dict(TEST={"MIRROR":"other"})]:
            with self.assertRaises(ValueError):
                verify({"default": db | override}, env)
        with self.assertRaises(ValueError):
            verify({"default": db, "second": db}, env)

    def test_policy(self):
        policy(Path(__file__).with_name("rules.json").read_bytes())

    def test_invalid(self):
        for raw in ['{}', '{"version":1,"actions":{}}',
                    '{"version":1,"actions":{"X":"PASS","X":"BLOCK"}}',
                    '{"version":1,"actions":{"X":"SKIP"}}']:
            with self.assertRaises(ValueError):
                policy(raw)

    def test_operations(self):
        for expr, want in [("migrations.CreateModel()", "PASS"),
                           ("migrations.AddField(field=models.IntegerField(null=True))", "REVIEW"),
                           ("migrations.RemoveField()", "BLOCK"),
                           ("migrations.AddField(field=models.IntegerField(null=True)), migrations.RemoveField()", "BLOCK"),
                           ("migrations.Unknown()", "INCOMPLETE"),
                           ("custom()", "INCOMPLETE"), ("", "REVIEW")]:
            with self.subTest(expr=expr):
                source = "class Migration(migrations.Migration):\n    operations = [" + expr + "]"
                found = inspect_source(source, policy(Path(__file__).with_name("rules.json").read_bytes())["actions"])
                self.assertEqual(max((v for _, v in found), key=CODES.get), want)

    def test_detailed_operations(self):
        cases = [
            ("AddField(field=models.CharField(null=True))", "REVIEW"),
            ("AddField(field=models.IntegerField())", "BLOCK"),
            ("AddField('record','size',models.IntegerField(null=False))", "BLOCK"),
            ("AddField(field=models.TextField(default=None))", "BLOCK"),
            ("AddField(field=models.IntegerField(default=0))", "REVIEW"),
            ("AddField(field=models.BooleanField(db_default=False))", "REVIEW"),
            ("AddField(field=models.IntegerField(null=setting))", "INCOMPLETE"),
            ("AddField(field=make_field())", "INCOMPLETE"),
            ("RunSQL('SELECT 1')", "REVIEW"),
            ("RunSQL('ALTER TABLE t DROP COLUMN x')", "BLOCK"),
            ("RunSQL('SELECT 1', reverse_sql='truncate t')", "BLOCK"),
            ("RunSQL(sql='delete from t')", "BLOCK"),
            ("RunSQL(sql=statement)", "INCOMPLETE"),
            ("RunSQL('SELECT 1', state_operations=[migrations.DeleteModel()])", "BLOCK"),
            ("SeparateDatabaseAndState(database_operations=[migrations.RemoveField()])", "BLOCK"),
            ("SeparateDatabaseAndState(state_operations=[migrations.Unknown()])", "INCOMPLETE"),
            ("SeparateDatabaseAndState(database_operations=ops)", "INCOMPLETE"),
            ("SeparateDatabaseAndState([], [migrations.AddIndex()])", "REVIEW"),
        ]
        actions = policy(Path(__file__).with_name("rules.json").read_bytes())["actions"]
        for expr, expected in cases:
            with self.subTest(expr=expr):
                source = "class Migration(migrations.Migration):\n    operations = [migrations." + expr + "]"
                findings = inspect_source(source, actions)
                self.assertEqual(max((v for _, v in findings), key=CODES.get), expected)

    def test_repository_layouts(self):
        import tempfile
        import subprocess
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()
            def commit():
                git("add", "--all")
                git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "fixture")
            git("init", "-q")
            policy_path = root / "tools/dbre/rules.json"
            policy_path.parent.mkdir(parents=True)
            policy_path.write_bytes((here / "rules.json").read_bytes())
            commit()
            base = git("rev-parse", "HEAD")
            for folder in ("first", "backend/src/second"):
                app = root / folder
                (app / "migrations").mkdir(parents=True)
                (app / "migrations/0001.py").write_text(
                    "class Migration(migrations.Migration):\n    operations = [migrations.AddField(field=models.IntegerField(null=True))]\n")
                (app / "views.py").write_text(
                    "class SampleQuerySet:\n    def active(self): return list(self)\n")
            commit()
            for name in ("check.py", "querysets.py"):
                run = subprocess.run([sys.executable, "-I", "-B", str(here / name),
                                      "--base", base], cwd=root, capture_output=True, text=True)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn("first/", run.stdout)
                self.assertIn("backend/src/second/", run.stdout)

    def test_history(self):
        rules = policy(Path(__file__).with_name("rules.json").read_bytes())["actions"]
        def migration(action, parent):
            return f"class Migration(migrations.Migration):\n    dependencies={parent}\n    operations=[{action}]"
        def change(field):
            return f"migrations.AlterField(model_name='unit',name='code',field={field})"
        def char(size, null):
            return f"models.CharField(max_length={size},null={null})"
        first = migration("migrations.CreateModel(name='Unit',fields=[('code',"+char(80, True)+")])", [])
        parent = [("sample", "0001_initial")]
        def result(field, parents=parent, prior=first):
            rows = field_history(migration(change(field), parents), "sample",
                                 {"0001_initial": prior}.__getitem__, rules)
            return max((v for _, v in rows), key=CODES.get)
        self.assertEqual(result(char(20, True)), "BLOCK")
        self.assertEqual(result(char(120, True)), "REVIEW")
        self.assertEqual(result(char(80, False)), "BLOCK")
        self.assertEqual(result(char("LIMIT", True)), "INCOMPLETE")
        self.assertEqual(result(char(30, True), []), "INCOMPLETE")
        self.assertEqual(result(char(30, True), parent + [("sample","other")]), "INCOMPLETE")
        self.assertEqual(result(char(30, True), [("other","0001_initial")]), "INCOMPLETE")
        self.assertEqual(result(char(30, True), prior=migration("", parent)), "INCOMPLETE")
        self.assertEqual(result(char(30, True), prior=migration("migrations.RunSQL('SELECT 1')", parent)), "INCOMPLETE")
        two = change(char(110, True)) + "," + change(char(95, True))
        findings = field_history(migration(two, parent), "sample", lambda _: first, rules)
        self.assertIn("BLOCK", [v for _, v in findings])

    def test_physical_indexes(self):
        from physical_schema import coverage
        for keys, method, valid, partial, want in [
            ([2, 3], "btree", True, False, "full"),
            ([3, 2, 4], "btree", True, False, "full"),
            ([1, 2, 3], "btree", True, False, "missing"),
            ([2], "btree", True, False, "missing"),
            ([2, 3], "btree", True, True, "partial"),
            ([2, 3], "btree", False, False, "missing"),
            ([2, 3], "hash", True, False, "missing"),
            ([0, 3], "btree", True, False, "missing"),
        ]:
            with self.subTest(keys=keys, method=method, valid=valid, partial=partial):
                self.assertEqual(coverage([2, 3], [("i", method, valid, partial, keys)]), want)

    def test_physical_decisions(self):
        from physical_schema import evaluate, read_policy
        p = read_policy()
        tables = {1: ("public", "sample")}
        keys = {1: [("pk", "p", True, [1]), ("ref", "f", True, [2])]}
        self.assertEqual(evaluate(tables, {}, {}, p)["decision"], "BLOCK")
        self.assertEqual(evaluate(tables, {}, keys, p)["decision"], "WARN")
        bad = {1: [("idx", "btree", False, False, [2])]}
        self.assertEqual(evaluate(tables, bad, keys, p)["decision"], "BLOCK")
        p["rules"]["MissingForeignKeyIndex"] = "BLOCK"
        self.assertEqual(evaluate(tables, {}, keys, p)["decision"], "BLOCK")
        with self.assertRaises(ValueError):
            evaluate({}, {}, {}, p)

    def test_sql(self):
        rules = policy(Path(__file__).with_name("rules.json").read_bytes())["actions"]
        cases = [
            ("SELECT 'DROP TABLE x;'", "REVIEW"),
            ("SELECT 'it''s DELETE'", "REVIEW"),
            ('SELECT "truncate" FROM t', "REVIEW"),
            ("/* DROP /* DELETE */ */ SELECT 1", "REVIEW"),
            ("SELECT 1 -- DELETE FROM t", "REVIEW"),
            ("SELECT 1; /* harmless */ DROP TABLE t", "BLOCK"),
            ("SELECT 1 -- comment\rTRUNCATE t", "BLOCK"),
            ("UPDATE t SET x=1", "BLOCK"),
            ("UPDATE t SET x='WHERE'", "BLOCK"),
            ("UPDATE t SET x=(SELECT x FROM q WHERE id=1)", "BLOCK"),
            ("UPDATE t SET x=1 /* WHERE */", "BLOCK"),
            ("UPDATE t SET x=1 WHERE id=2", "REVIEW"),
            ("WITH x AS (SELECT 1) UPDATE t SET x=1", "INCOMPLETE"),
            ("DO $$BEGIN DELETE FROM t; END$$", "INCOMPLETE"),
            ("SELECT 'oops", "INCOMPLETE"),
            ("SELECT (1", "INCOMPLETE"),
            ("SELECT 1 /* open", "INCOMPLETE"),
            ("CALL custom_proc()", "INCOMPLETE"),
            ("SELECT 1; UPDATE t SET x=2", "BLOCK"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                source = f"class Migration(migrations.Migration):\n    operations=[migrations.RunSQL({text!r})]"
                rows = inspect_source(source, rules)
                self.assertEqual(max((v for _, v in rows), key=CODES.get), expected)

    def test_queryset(self):
        src = "class ExampleQuerySet:\n    def selected(self): return Item.objects.all()"
        self.assertTrue(any("manager" in msg for _, msg in review("", src, "input.py")))


if __name__ == "__main__":
    unittest.main()
