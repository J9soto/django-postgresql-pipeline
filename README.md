# Django database changes for PostgreSQL

Use these files inside a Django application repository. They check proposed changes and build a temporary PostgreSQL database on a pull request. An authorized person handles delivery using the release checklist. This package has no deploy credentials or automatic production job.

## Operational disclaimer

**A passing CI check does not authorize a production deployment or guarantee that a database change is safe.** A migration can block writes, interrupt service or cause data loss even when every check passes.

Before deploying, your team is responsible for verifying the target server and database, reviewing the exact migration plan, testing against representative data and obtaining independent approval. Confirm that backups are current, rehearse restoration and plan how to preserve writes made after the backup. Stop if the schema, migration history or target differs from the approved plan.

The optional delivery function supports one atomic migration with one standard Django `CreateModel` operation. It requires a trusted runner and application-specific checks. A transaction rollback cannot undo external side effects. Follow the [delivery guide](docs/DELIVERY.md) before enabling it.

The software is provided **as is**, without warranties or conditions of any kind, except as required by applicable law or agreed to in writing. See sections 7 and 8 of the [Apache License 2.0](LICENSE) for the warranty disclaimer and limitations of liability.

## License and contributions

Copyright 2026 Rebecca Herrera. This framework and its included documentation are licensed under the [Apache License, Version 2.0](LICENSE). When redistributing the framework, include the license, preserve applicable notices from [NOTICE](NOTICE) and identify files you modified.

Read [CONTRIBUTING.md](CONTRIBUTING.md) before submitting a change. Follow [SECURITY.md](SECURITY.md) to report a vulnerability privately.

## File list

| File | Why it is here |
| --- | --- |
| README.md | Installation, developer steps, operational disclaimer and release checklist. |
| LICENSE | Full Apache License 2.0 terms. |
| NOTICE | Project name and copyright attribution. |
| SECURITY.md | Private vulnerability reporting and release precautions. |
| CONTRIBUTING.md | Change, testing and review instructions. |
| docs/DELIVERY.md | Release record, approval integration, limitations and recovery. |
| tools/dbre/release_plan.py | Compare PostgreSQL history and run a single approved atomic CreateModel migration. |
| docs/RULES.md | Instructions for adding, changing, testing and retiring rules. |
| templates/database-ci.yml | GitHub Actions template. Copy it to .github/workflows/database-ci.yml in the receiving repository. |
| tools/dbre/rules.json | Versioned mapping from Django operations to decisions. |
| tools/dbre/evidence.py | Repeats the migration check and compares the full report with the expected result. |
| tools/dbre/check.py | Compares two Git commits and checks added migration operations against the base policy. |
| tools/dbre/schema.json | Schema names and severity for the physical checks. |
| tools/dbre/physical_schema.py | Checks PostgreSQL catalogs after migrations and before project tests. |
| tools/dbre/database.py | Checks the CI connection, loads Django’s migration graph, applies migrations and runs project tests. |
| tools/dbre/querysets.py | Flags selected changes to public QuerySet methods, including manager access, early evaluation and writes. |
| tools/dbre/test_rules.py | Runs offline tests of the rule reader, action decisions and a QuerySet example. |

The receiving team supplies its own Python dependencies, manage.py, settings, migrations, test data, application tests and release process. The package includes no database dump, application, user credentials or Git history.

## One-time setup for the repository owner

1. Extract this package outside the application. Run the command below from the extracted folder. Python 3.11 or newer and Git are required for the offline tools. The template uses Python 3.14 and PostgreSQL 16. Adjust them to supported versions for your project.

       python -I -B tools/dbre/test_rules.py

2. Copy the entire tools/dbre directory into the application repository. Keep its existing README. Merge the tools into the base branch first. The workflow reads its checker and rules from that branch. Do not combine installation with a database change.
3. Provide a dedicated CI settings module that uses only the temporary PostgreSQL service. Example settings for the default database follow. Supply all other Django settings locally. Never load a shared database URL, production secrets or external write integrations. Review database routers and extra aliases. This template handles one database.

       import os
       DATABASES = {"default": {
           "ENGINE": "django.db.backends.postgresql",
           **{key: os.environ["PG" + env] for key, env in [
               ("NAME", "DATABASE"), ("HOST", "HOST"), ("PORT", "PORT"),
               ("USER", "USER"), ("PASSWORD", "PASSWORD")
           ]}
       }}

4. Set DBRE_CI_SETTINGS to your dotted Django CI settings module in GitHub Actions repository variables. The checker scans Python changes across the checkout, including multiple apps and nested directories. It checks conventional migrations directories. Set these paths relative to the repository root.

   | Variable | Default | Example for a nested backend |
   | --- | --- | --- |
   | DBRE_CI_SETTINGS | Required | config.settings.ci |
   | DBRE_PROJECT_DIR | . | backend/src |
   | DBRE_REQUIREMENTS | requirements.txt | backend/requirements/ci.txt |

   The project directory must make the settings module importable. The runner calls Django directly. It does not execute custom startup code from manage.py. Install packaged dependencies or adjust the CI settings as needed. Use a single default PostgreSQL connection without extra OPTIONS, mirrors or alternate migration directories. The runner rejects unsupported configurations. Adapt the template for other dependency managers, database roles, extensions or test runners. Run only on a disposable runner with no access to shared databases. The checks verify configured settings, not the behavior of arbitrary project code.
5. The default workflow stops every REVIEW before database testing. To enable human approval, first protect workflow changes and require the result check on the target branch. Configure the database-review environment with independent required reviewers and prevent self-approval. Keep the environment free of secrets. Only after verifying those settings, remove the four-line block from 'if [[ "$review" == yes ]]' through its matching 'fi' in the workflow. Keep the review output and human-review job. Validate that a review waits and rejection prevents the test job in an isolated repository. If enforcement is unavailable, leave the stop in place. A failed status alone cannot prevent merging on an unprotected branch.
6. Copy the workflow template to .github/workflows/database-ci.yml. Require the result job on protected branches and independent review for workflows, rules, tests and settings. Use disposable hosted runners. Validate with a harmless change, a review case and a blocked case before relying on the workflow. Confirm that REVIEW stops by default or waits with protected approval enabled and that failed or skipped tests cannot produce a successful result.

## Developer steps for each change

Start from an up-to-date base branch. For nested projects run manage.py commands from its directory and Git and tools/dbre commands from the repository root. The example assumes origin/main, Bash and an active project virtual environment pointed at a disposable developer database. Replace the two example identifiers. Change the model and its tests before generating a migration. Replace the sample paths with your own.

    git switch -c change/add-reference
    APP=your_app
    MODEL_FILE=your_app/models.py
    python manage.py makemigrations "$APP"
    python manage.py migrate --plan
    git status --short

Read the generated migration. Check defaults, null handling, data loss, indexes and dependencies. Use the generated filename below. Include the specific test file in the commit. Never stage all local files by default.

    MIGRATION=your_app/migrations/0002_add_reference.py
    python manage.py sqlmigrate "$APP" "$(basename "$MIGRATION" .py)"
    python manage.py test
    TEST_FILE=your_app/tests/test_reference.py
    git add -- "$MODEL_FILE" "$MIGRATION" "$TEST_FILE"
    git diff --cached
    git commit -m "Add optional reference and tests"
    python -I -B tools/dbre/test_rules.py
    python -I -B tools/dbre/check.py --base origin/main
    python -I -B tools/dbre/querysets.py --base origin/main

The migration check reads committed changes only. The QuerySet check also sees working files. Run each command separately so you can inspect a review result. Push the branch through your team's normal process and open a pull request. Include the SQL, risk, test results, expected lock behavior and recovery plan.

## How the pull request runs

1. Inspect the candidate with the base branch controls. Verify the migration report against the same base and checked-out merge commit. Candidate rule tests run in the test job after the review decision. A change to the controls themselves requests review.
2. PASS continues. REVIEW stops by default. With protected approvals enabled it waits for a reviewer. BLOCK or INCOMPLETE stops the run. Fix the cause and submit a new commit. Never edit the rule in the same request to get around a finding.
3. CI checks that model changes have migrations, builds an empty PostgreSQL database, checks for pending migrations and runs the project's Django tests. Django normally creates a separate test database. Require meaningful tests in the receiving project.
4. The result job must succeed. It grants no permission to change a deployed database.

## Delivery checklist for an authorized operator

See [the delivery guide](docs/DELIVERY.md) for the optional Python interface. It requires a protected external runner.

Use the approved revision and independently confirm the server, database, schema, role and recovery plan. First run these commands against a disposable rehearsal target.

    python manage.py showmigrations --plan
    python manage.py migrate --plan

**New database.** Verify that the target is empty and that required roles and extensions exist. Rehearse all approved migrations in dependency order. Verify the expected tables, indexes and permissions.

**Existing database.** Compare the actual schema and recorded migration names with the deployed version. The pull request base may be ahead of the deployed release. Review every pending migration, even changes merged earlier. Rehearse on a representative sanitized copy. Verify previous records, lock waits, old and new application versions and a tested recovery path. Stop on drift. An empty database build cannot prove upgrade safety.

**After separate approval.** Use the approved release runner and credentials. Repeat the target and plan checks. Only when the plan matches the rehearsal should the operator run the following on that target.

    python manage.py migrate --noinput
    python manage.py migrate --check

Roll out compatible code in the rehearsed order. Verify schema, business totals and application reads and writes. Watch errors, latency and blocked sessions. Stop on failure. Preserve new data and use the reviewed recovery plan. Never assume that reversing a migration is safe.

## Physical schema checks

Configure the PostgreSQL schemas in tools/dbre/schema.json. The default is public. After applying migrations, the runner prints a JSON summary and findings. BLOCK stops the job. WARN continues to tests. A missing or empty configured schema fails the job. The schema check runs against the temporary database. Review the policy independently before adopting it.

## Additional migration checks

Policy version 4 compares literal CharField limits and nullability against the preceding field definition. It also examines AddField nullability and defaults, literal SQL in both directions (including multiple statements and UPDATE without an outer WHERE) and nested database and state changes. See [the rule guide](docs/RULES.md) before modifying the defaults. A required field with no explicit default is blocked even on an empty table. Plan a staged change or review a policy exception separately.

## Boundaries

This is an application-independent starter. The action checker reads Python syntax. It does not execute migrations during inspection, prove SQL safety, reconstruct arbitrary field histories or predict locks. CI later runs application code and migrations on the disposable service. The QuerySet checker is advisory and cannot prove tenant isolation or query performance. Supply your own workload tests, schema expectations, protected approvals, monitoring and deployment controls. Hosted behavior and the receiving application's migration path must be validated before adoption.

## Checking migration evidence

Install evidence.py and check.py on the protected base before enabling the updated workflow. Replace the receiving workflow when upgrading the template. The inspect job runs both scripts from the base in a temporary directory. It compares every field, including the policy digest, findings and decision. A disagreement stops CI. A matching BLOCK still stops CI. Read the migration JSON in the inspect log.

This verifies consistency within a run. It cannot authenticate an external report or detect a shared checker bug. Protect workflow changes independently. QuerySet findings, database tests and human approval have separate checks. This report never authorizes deployment.
