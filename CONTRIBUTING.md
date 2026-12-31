# Contributing

Start from the current main branch. Create a branch for one change and explain what a developer or operator will see differently. Report security concerns through [SECURITY.md](SECURITY.md).

## Before opening a pull request

1. Use synthetic examples. Keep application source, environment configuration, customer data, credentials and execution logs out of the repository.
2. For a policy change, follow [the rule guide](docs/RULES.md). Describe the previous and proposed decisions. Include an example that should pass and one that should stop or request review.
3. Add regression coverage for the behavior. From the repository root, run the offline tests and check the diff.

   ```bash
   python3 -I -B tools/dbre/test_rules.py
   git diff --check
   git diff --cached --check
   git status --short
   ```

4. For workflow changes, exercise the template in a separate test application. Confirm the expected PASS, REVIEW and BLOCK outcomes. For delivery changes, use a disposable PostgreSQL database and test competing releases, failed checks, retry and replay. See [the delivery guide](docs/DELIVERY.md).
5. Update the README and relevant guides. In the pull request, summarize the risk, test results, any checks you could not run and how to recover if the change fails.

Ask for independent review of changes to policy, approval handling or deployment behavior. Keep the checks in place while a proposed exception is under review.

## Licensing

Submit only material you have the right to contribute. Unless you explicitly state otherwise, contributions intentionally submitted for inclusion are offered under the [Apache License 2.0](LICENSE). Identify any third-party material and supply its license and applicable notices.
