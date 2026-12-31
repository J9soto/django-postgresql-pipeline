# Reporting a security issue

If a migration that should be blocked can run, a report can be altered without detection or a workflow exposes credentials, report it privately.

## How to report

Open the repository’s **Security** tab and select **Report a vulnerability** if available. If that option is missing, open a public issue titled “Private security contact requested” with no technical details. Wait for a maintainer to arrange a private channel before sharing the report.

In the private report, include the affected commit, relevant versions of Django and PostgreSQL, the decision you expected and what actually happened. Use a small synthetic example. Explain the likely impact.

Keep access tokens, database URLs, real records, connection details and unredacted logs out of reports. If credentials were exposed, revoke or rotate them immediately and follow your incident response process.

## Scope and response

Include the workflow template, checkers, policy files and optional delivery module in reports. Identify any local customization that affects the result. The maintainer will assess the report and coordinate a fix and disclosure with the reporter. There is no guaranteed response time or backport schedule.

## Before enabling delivery

Keep deployment credentials out of pull request jobs. Require independent review of changes to workflows, rules and release code. Verify that branch protections actually prevent a failed change from merging. Follow the [delivery guide](docs/DELIVERY.md) to configure a separate trusted runner and rehearse recovery.
