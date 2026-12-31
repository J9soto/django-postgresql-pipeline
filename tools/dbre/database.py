"""Run project checks against one explicitly selected disposable PostgreSQL service."""
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from physical_schema import enforce


def verify(connections, env):
    if set(connections) != {"default"}:
        raise ValueError("Exactly one CI database alias is required")
    db = connections["default"]
    expected = {"NAME": env["PGDATABASE"], "USER": env["PGUSER"],
                "HOST": "127.0.0.1", "PORT": env["PGPORT"]}
    if (env["PGHOST"] != expected["HOST"] or not all(expected.values())
            or db["ENGINE"] != "django.db.backends.postgresql"
            or any(str(db.get(k)) != v for k, v in expected.items())):
        raise ValueError("The Django CI connection does not match the disposable service")
    if db.get("OPTIONS") or db.get("TEST", {}).get("MIRROR"):
        raise ValueError("Use plain PostgreSQL CI settings without overrides or mirrors")


def run():
    root = Path(os.environ.get("DBRE_PROJECT_DIR") or ".")
    if root.is_absolute() or not root.resolve().is_relative_to(Path.cwd()) or not root.is_dir():
        raise ValueError("Project directory must be inside the checkout")
    os.chdir(root)
    sys.path.insert(0, str(Path.cwd()))
    import django
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections

    verify(settings.DATABASES, os.environ)
    django.setup()
    verify(connections.databases, os.environ)
    db = connections["default"]
    with db.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user, inet_server_addr() IS NOT NULL")
        if cursor.fetchone() != (os.environ["PGDATABASE"], os.environ["PGUSER"], True):
            raise RuntimeError("Unexpected database identity")
    from django.db.migrations.loader import MigrationLoader
    loader = MigrationLoader(db)
    loader.check_consistent_history(db)
    if loader.detect_conflicts():
        raise RuntimeError("Resolve conflicting migration branches before continuing")
    if settings.MIGRATION_MODULES:
        raise RuntimeError("Custom migration modules require a matching static scan configuration")
    print("Django migration graph validated", len(loader.disk_migrations), "migrations")
    call_command("makemigrations", "--check", "--dry-run", "--noinput")
    call_command("migrate", "--plan", "--noinput")
    call_command("migrate", "--noinput")
    call_command("migrate", "--check", "--noinput")
    enforce(db)
    call_command("test", "--noinput")


if __name__ == "__main__":
    run()
