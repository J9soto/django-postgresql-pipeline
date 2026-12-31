# Changing the rules

Work in a separate policy pull request. Identify the rule owner, the reason, the expected decision and the test that would catch an accidental change. Record the old and new behavior in the pull request. Keep the old version in Git.

## Which file changes?

| What changed | Edit | Also check |
| --- | --- | --- |
| Add, change or remove a decision for a direct Django operation | tools/dbre/rules.json | Increase version and update tools/dbre/test_rules.py. |
| Adjust how a required field is handled | RequiredFieldWithoutDefault in tools/dbre/rules.json | Update test_detailed_operations. Change inspect_operation in check.py to recognize new argument forms. JSON alone cannot distinguish them. |
| Change treatment of edited, removed or renamed migration files | assess in tools/dbre/check.py | Exercise a Git comparison for each case. A rename appears as removal plus addition. |
| Add a new check for query construction | review or manager_context in tools/dbre/querysets.py | Add examples of a safe method and a risky method to test_rules.py. |
| Add another outcome or change priority | CODES and assess in check.py | Update the workflow shell status handling, review conditions, result job, tests and documentation together. |
| Change when checks run, PostgreSQL version or test commands | .github/workflows/database-ci.yml in the receiving repository | Update templates/database-ci.yml for future users. Test success, failure and skipped jobs. |
| Change database connection checks, dependency checks or test runner | tools/dbre/database.py | Update the database settings examples and connection tests. |
| Change who approves a release | Protected branch and environment settings, plus the team's release procedure | Confirm a contributor cannot approve their own change or skip mandatory checks. |
| Change expected data, query counts or schema | Receiving application's own tests | Ensure the workflow runs those tests. These expectations vary by application. |

## Current action list

| Decision | Direct operations |
| --- | --- |
| PASS | CreateModel |
| REVIEW | AddField, AlterField, RenameField, RenameModel, AddIndex, RemoveIndex, AddConstraint, RemoveConstraint, RunSQL, RunPython, SeparateDatabaseAndState |
| BLOCK | RemoveField, DeleteModel, RequiredFieldWithoutDefault, DestructiveSQL, ShorterCharField, NullableToRequired, UnfilteredUpdate |
| INCOMPLETE | Unlisted operations, unsupported expressions, missing policy or invalid input |

### Version 4 SQL review

RunSQL checks literal forward and reverse strings without running the SQL. Findings identify the direction and statement number. Standard quoted values, quoted identifiers, line comments and nested block comments are skipped when looking for keywords. A semicolon inside a string does not start another statement.

| Input | Default result |
| --- | --- |
| SELECT 'DROP TABLE t' | REVIEW |
| SELECT 1 followed by TRUNCATE t | BLOCK through DestructiveSQL |
| UPDATE t SET active = false | BLOCK through UnfilteredUpdate |
| UPDATE with WHERE only inside a subquery | BLOCK through UnfilteredUpdate |
| UPDATE with a top-level WHERE | REVIEW even if the condition matches every row |
| Dynamic expressions, SQL lists, dollar quoting, backslash escapes, complex WITH updates and unsupported commands | INCOMPLETE |

Change DestructiveSQL or UnfilteredUpdate in tools/dbre/rules.json, increase the version and update test_sql in tools/dbre/test_rules.py. To retire a rule remove the key and test that a matching statement returns INCOMPLETE. Change sql_statements or sql_findings in tools/dbre/check.py to support new syntax. Set RunSQL to BLOCK to prohibit all custom SQL. Even with a PASS mapping, literal SQL has a minimum REVIEW. An INCOMPLETE result also stops the job.

This is a conservative text inspection. It does not validate SQL grammar, resolve stored functions, measure locks or prove that a WHERE clause is selective. Non-ASCII unquoted tokens, unbalanced quotes or parentheses and strings over 262144 characters require separate handling. Review affected row counts, transaction scope, rollback and generated SQL before approving.

### Version 3 field history

For a direct AlterField the checker searches earlier operations in the file, then follows the declared dependency in the same app directory. It uses the nearest CreateModel, AddField or AlterField definition. File numbering alone does not determine the previous definition.

| Change to a literal models.CharField | Rule | Default |
| --- | --- | --- |
| max_length falls from 80 to 20 | ShorterCharField | BLOCK |
| null=True becomes null=False or omitted | NullableToRequired | BLOCK |
| max_length grows from 80 to 120 | AlterField and comparison | REVIEW |

Edit the two extra decisions in tools/dbre/rules.json, increase version and update test_history in tools/dbre/test_rules.py. Change field_history in tools/dbre/check.py for new comparison logic. A successful comparison always requires at least REVIEW. Deleting a matching extra rule gives INCOMPLETE.

Use conventional app labels matching the app directory and keyword operation arguments. Multiple same-app parents, missing history, nested AlterField, dynamic limits, unresolved dependencies and intervening custom operations can stop the check as INCOMPLETE. Other field types get review without a length comparison. This reads committed migration declarations. It does not inspect deployed columns or count affected rows. Check actual data lengths and null counts before planning a change.

### Version 2 details

The base action and every applicable extra finding are evaluated together. The strictest outcome wins. A REVIEW for a nullable field is not permission to deploy. No input code is executed by the static checker.

| Example | Why | Default |
| --- | --- | --- |
| AddField with null=True | Existing rows can retain NULL | REVIEW |
| AddField without null=True or a non-None explicit default | RequiredFieldWithoutDefault applies. This conservative rule may also flag empty tables and automatically populated fields. | BLOCK |
| AddField with default=0 or db_default=False | A value is supplied. Review its suitability, cost and lock implications. | REVIEW |
| RunSQL containing DROP, DELETE or TRUNCATE | DestructiveSQL applies to literal forward and reverse strings. | BLOCK |
| SeparateDatabaseAndState containing RemoveField | Both state and database lists are inspected recursively. The inner decision wins. | BLOCK |
| Dynamic nullability, unresolved fields, computed SQL or unsupported lists | The reviewer cannot reliably determine the operation. | INCOMPLETE |

Keyword matching can miss side effects in functions and may flag non-destructive uses such as DROP DEFAULT. It is not a SQL parser. A default expression is not evaluated. General field history, lock measurement, data volume and rollback behavior need separate review. Never run untrusted migrations on a shared database.

Change the extra rule names in rules.json only to adjust their outcome. To change matching logic edit inspect_operation in tools/dbre/check.py and update test_detailed_operations in tools/dbre/test_rules.py. Removing a required mapping makes matching cases INCOMPLETE. Always test both the direct and nested form. Keep each policy change separate from the application change.

## Add a rule

For example, handling AddIndexConcurrently requires checking how the migration imports it. If the file actually uses the direct form migrations.ActionName(...), a new mapping is enough. Other import forms need a parser change and tests.

A straightforward example is the direct Django operation migrations.AlterModelOptions. Add the following entry inside actions, with commas between entries. Increase version from 4 to 5 if starting from the original file.

    "AlterModelOptions": "REVIEW"

Add this case to the list in test_operations in tools/dbre/test_rules.py.

    ("migrations.AlterModelOptions()", "REVIEW"),

## Modify a rule

To stop all custom SQL changes, change RunSQL from REVIEW to BLOCK and increase version again. Add or update this test.

    ("migrations.RunSQL()", "BLOCK"),

Keep a mixed example so one blocked operation cannot be hidden by a passing operation. Do not lower a destructive rule merely to make a release pass.

## Delete a rule

Remove the mapping and fix commas. Keep at least one action. Increase version. Retain a regression case expecting INCOMPLETE for the retired operation. Removal means no supported decision. To allow an operation explicitly, assign PASS only after reviewing its risks.

## Test and roll out

From the application root with a committed policy change, run each command separately.

    python -I -B tools/dbre/test_rules.py
    python -I -B tools/dbre/check.py --base origin/main

The first command reads the proposed rules. The second uses the base policy. Expect REVIEW for the control edit alone. A new action stays unsupported until the policy is merged into the base. In a separate change, verify the new outcome and make sure unrelated actions still behave as before. Recheck open requests against the updated base.

| Exit | Meaning | Next step |
| --- | --- | --- |
| 0 | PASS | Continue with tests. |
| 2 | REVIEW | Review the operation and generated SQL. |
| 3 | BLOCK | Redesign the change. |
| 4 | INCOMPLETE | Correct missing inputs or unsupported syntax. |

The highest numeric result wins across migration findings. INCOMPLETE and BLOCK both stop the job. Review the full findings list. If a policy revision is faulty, restore the previous action mapping in a new reviewed commit with a higher version. Reverting a policy never reverses an applied database migration.

## Physical database rules

Migration rules predict risks from source. Physical rules inspect the resulting PostgreSQL catalogs. Edit tools/dbre/schema.json to select schemas or switch an individual finding between WARN and BLOCK. Increase its version and update test_physical_decisions in tools/dbre/test_rules.py. This version is independent of migration policy v4. Require separate review for changes to these controls.

| Rule | Default | What to investigate |
| --- | --- | --- |
| MissingPrimaryKey | BLOCK | A table lacks a declared primary key. Confirm row identity before choosing a key. |
| InvalidIndex | BLOCK | The index is invalid, not ready or no longer live. Investigate the build. |
| UnvalidatedConstraint | WARN | A constraint still requires validation. Track completion of staged deployments. |
| MissingForeignKeyIndex | WARN | No qualifying B-tree prefix covers all referencing columns. Check workload and plans. |
| PartialForeignKeyIndex | WARN | Only a predicate-limited B-tree covers the key. Check rows outside the predicate. |

Add or retire a check in RULES and evaluate in tools/dbre/physical_schema.py, then update schema.json, tests and this table. Missing rules and unknown keys fail validation. Do not add application names to the shared checker. The policy tests assume the shipped defaults. Adapt the test fixtures when selecting other schemas or severities.

The check includes ordinary and partitioned tables in the selected schemas. Composite key columns may be in any order within the leading positions. INCLUDE columns do not count. Full coverage takes precedence over partial coverage. These are structural checks. They cannot predict the query planner's choices, verify data quality or discover a missing table without an application-specific inventory. WARN is informational and does not trigger an approval job. The candidate workflow reads the candidate schema policy, so protect policy and workflow edits with independent review.

## Migration report changes

For a rule change, update rules.json and its tests as described above. The verifier reuses check.py and needs no separate list of actions. If you change the decision names, exit codes or authorization field, update check.py, evidence.py, test_rules.py and both copies of the workflow together. Test mismatched revisions, altered findings and blocked results. Keep the previous controls active until the new versions are reviewed and merged.

## Delivery limits

Changing rules.json changes CI decisions only. The optional delivery function in tools/dbre/release_plan.py separately limits execution to one atomic CreateModel migration. Before expanding that scope, update docs/DELIVERY.md and rehearse the new operation with a mismatched plan, competing release, failed postcheck, successful retry and replay. Keep application fixtures outside the reusable package.
