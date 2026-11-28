# Release rehearsal

The release was exercised with Jenkins LTS 2.580.3, Terraform 1.17.1, the locked local provider 2.9.1, and Python 3.12 on Windows. Staging and production were separate loopback targets. All settlement data were synthetic.

## Jenkins

| Build | Requested action | Result | Active production version | SHA-256 prefix |
| --- | --- | --- | --- | --- |
| 1 | Deploy | Success | build-1 | `48e0ca5c1e18` |
| 2 | Deploy | Success | build-2 | `a49ae894de0d` |
| 3 | Rollback | Success | build-1 | `48e0ca5c1e18` |

The authenticated Jenkins job ran the repository’s Jenkinsfile. The two archived release ZIPs matched the digests reported by the application. Production returned to the first build’s exact bytes. A fresh rebuild using this handoff source reproduced both archive hashes. Anonymous requests to the test job were denied. The QA controller used a disposable home and was stopped after the run. [Full recorded build results](jenkins-runs.json)

## Infrastructure and application

- **Terraform** passed formatting, validation and six native tests. A saved plan created two target definitions. A subsequent plan showed zero changes. Deliberately changing the staging configuration produced a staging-only repair. Applying the saved repair restored its original bytes. A fresh checkout connected to the same state produced another zero-change plan. Destroying the disposable definitions preserved a separate runtime artifact. [Recorded plan outcomes](terraform-plans.json)
- **Python** passed 12 unit tests covering reproducible packaging, integer-paise totals, invalid input, digest matching, retry, concurrency and rollback.
- **Running server** passed 13 end-to-end checks. A one-paisa error failed staging. Attempting to promote an older artifact failed before production changed. Promotion and rollback both changed the served snapshot without restarting the HTTP process. Repeating rollback left exactly one rollback event.
- **Operator interface** passed navigation and JSON checks in Chromium at 1440, 390 and 320 pixels. The release history remained available before a first deployment. Automated accessibility scans returned zero violations for the checked snapshot and history views. Physical devices and manual screen readers were outside this rehearsal.
- **Scope** includes local deployment definitions, artifact promotion and application rollback. Cloud provisioning, multi-host failover, managed monitoring and automatic recovery of a failed machine were outside the project. Python has no separately configured static type checker or linter. The application uses the Python standard library.
