"""Compare the current Django plan with a separately reviewed release record."""
import re


def verify_plan(connection, revision, expected):
    from django.db import transaction
    from django.db.migrations.executor import MigrationExecutor

    if connection.vendor != "postgresql" or connection.alias != "default":
        raise ValueError("Expected default PostgreSQL connection")
    if not connection.get_autocommit() or connection.in_atomic_block:
        raise ValueError("Use a fresh connection outside a transaction")
    if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Expected full Git revision")
    if type(expected) is not dict or set(expected) != {
        "revision", "database", "role", "schema", "applied", "pending"
    }:
        raise ValueError("Invalid release fields")
    if expected["revision"] != revision:
        raise ValueError("Release revision differs")
    with transaction.atomic(using=connection.alias):
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute("SELECT current_database(), current_user, current_schema()")
            identity = cursor.fetchone()
        if not all(identity) or identity != tuple(expected[k] for k in ("database", "role", "schema")):
            raise ValueError("Database, role or schema differs")
        executor = MigrationExecutor(connection)
        loader = executor.loader
        loader.check_consistent_history(connection)
        if loader.detect_conflicts() or loader.replacements:
            raise ValueError("Conflicts or replacement migrations require manual review")
        applied = sorted(f"{a}.{n}" for a, n in loader.applied_migrations)
        if set(loader.applied_migrations) - set(loader.disk_migrations):
            raise ValueError("Unknown migration history")
        if applied != expected["applied"]:
            raise ValueError("Applied history differs")
        plan = executor.migration_plan(loader.graph.leaf_nodes())
        if any(backwards or not migration.atomic for migration, backwards in plan):
            raise ValueError("Reverse or non-atomic migration requires manual review")
        pending = [f"{m.app_label}.{m.name}" for m, _ in plan]
        if not pending or pending != expected["pending"]:
            raise ValueError("Empty or different migration plan")
    return {"decision": "MATCH", "pending": pending, "execution_authorized": False}


LOCK_KEY = 731207115


def deliver(connection, revision, request, *, authorize, postcheck):
    """Apply one reviewed atomic CreateModel migration through a trusted runner."""
    from copy import deepcopy
    from django.db import transaction
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.operations.models import CreateModel

    record = deepcopy(request)
    if not callable(authorize) or authorize(deepcopy(record)) is not True:
        raise PermissionError("Independent authorization required")
    if not callable(postcheck):
        raise ValueError("Application postcheck required")
    verify_plan(connection, revision, record)
    with transaction.atomic(using=connection.alias, durable=True):
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '3s'")
            cursor.execute("SET LOCAL statement_timeout = '30s'")
            cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [LOCK_KEY])
            if not cursor.fetchone()[0]:
                raise BlockingIOError("Release already running")
            cursor.execute("SELECT current_database(), current_user, current_schema()")
            if cursor.fetchone() != tuple(record[k] for k in ("database", "role", "schema")):
                raise ValueError("Target changed")
        executor = MigrationExecutor(connection)
        loader = executor.loader
        loader.check_consistent_history(connection)
        if loader.detect_conflicts() or loader.replacements:
            raise ValueError("Unexpected graph")
        applied = sorted(f"{a}.{n}" for a, n in loader.applied_migrations)
        leaves = loader.graph.leaf_nodes()
        plan = executor.migration_plan(leaves)
        if applied != record["applied"] or len(plan) != 1:
            raise ValueError("Unexpected starting point")
        migration, reverse = plan[0]
        pending = [f"{migration.app_label}.{migration.name}"]
        if reverse or not migration.atomic or record["pending"] != pending:
            raise ValueError("Unexpected migration")
        if len(migration.operations) != 1 or type(migration.operations[0]) is not CreateModel:
            raise ValueError("Only a single CreateModel operation is supported")
        executor.migrate(leaves, plan=plan)
        final = MigrationExecutor(connection)
        history = sorted(f"{a}.{n}" for a, n in final.loader.applied_migrations)
        if final.migration_plan(leaves) or history != sorted(applied + pending):
            raise RuntimeError("Unexpected final migration history")
        if postcheck(connection) is not True:
            raise RuntimeError("Postcheck failed")
        if connection.needs_rollback:
            raise RuntimeError("Transaction marked for rollback")
    return {"decision": "COMMITTED", "applied": pending}
