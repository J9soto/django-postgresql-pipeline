# Delivering a reviewed database change

The pull request workflow ends at CI. A separate, protected release runner must supply the approval, database identity and application checks. Leave delivery disabled until the owner has configured and rehearsed all three.

## Before enabling delivery

Require independent review of the workflow, runner, settings and migrations. Protect the target branch, require the result check and test that a failed change cannot merge. Keep production credentials off pull request runners. Use a dedicated migration role. Verify the server endpoint and TLS identity independently. Database, role and schema names can be identical on different servers.

Deploy an immutable build from the reviewed commit with pinned dependencies. Confirm the final revision passed CI and review all pending changes since the deployed revision. Rehearse on a sanitized copy and check data totals, old and new application compatibility, locks and recovery. Record the recovery owner and the last verified restore. Stop if the deployed schema differs from the expected baseline.

## Release record

Build the record during rehearsal. Keep it in a protected release system outside the application checkout. Replace every example value.

```json
{
  "revision": "0123456789abcdef0123456789abcdef01234567",
  "database": "example_db",
  "role": "migration_role",
  "schema": "public",
  "applied": ["assets.0001_initial"],
  "pending": ["assets.0002_create_location"]
}
```

Include every applied migration across all apps in sorted order, using app_label.migration_name. List pending migrations in Django execution order. An empty database has an empty applied list. The comparison accepts multiple pending atomic forward migrations. The delivery function allows exactly one atomic migration containing one standard CreateModel operation. Use a separately reviewed process for other changes, including non-atomic migrations, replacements and multi-database projects.

## Runner integration

Run from the project root after Django setup. The following is an integration example. The receiving team implements the functions supplied as arguments in protected runner code.

```python
from django.db import connections
from tools.dbre.release_plan import verify_plan, deliver

def release(build_sha, record, verify_approval, validate_application):
    db = connections["default"]
    verify_plan(db, build_sha, record)
    return deliver(db, build_sha, record,
                   authorize=verify_approval, postcheck=validate_application)
```

Supply build_sha from independently verified build metadata. verify_plan compares migration history and the plan in a read-only transaction. MATCH grants no permission. verify_approval receives a copy of the complete record. Return True only after validating an independent, current approval for this build, record and target environment. Reject expired or revoked approvals. Never use a constant approval or a record supplied by the pull request as proof. The module cannot authenticate a reviewer.

validate_application receives the open connection. Verify the actual table, expected columns and business data with read-only queries on that connection. Return True only if all checks pass. Exceptions or any other return value abort the transaction. Keep network calls and external writes outside the transaction. Django migrations run as trusted Python code. Review them for custom behavior and side effects.

## Failure and recovery

All participating runners must use the same advisory lock key. It cannot stop unrelated SQL or a manual migrate command. A busy lock stops the release. The local lock timeout is three seconds and each statement has a thirty-second timeout. Rehearse changes to these values in tools/dbre/release_plan.py.

Record the build, approval reference, target, outcome and time outside the database transaction. On failure, compare schema, migration history and application totals before retrying. If the connection drops during commit, determine whether it committed before taking further action. Preserve writes made since the last backup. Do not automatically reverse migrations or restore over live data. After commit, verify application reads and writes from a fresh connection, monitor errors and locks and use the reviewed recovery plan if needed.
