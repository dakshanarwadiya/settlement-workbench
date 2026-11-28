# Settlement Release Desk

A local Jenkins and Terraform pipeline for publishing a Python-built merchant payout report. A release operator can see exactly which artifact reached staging and production, reject a stale candidate, and restore the previous production artifact while the report server is running.

The report uses eight fictional Pune and Nagpur settlement references. Expected payouts total ₹2,10,266.65 and deposits total ₹2,09,941.65. The signed shortfall is ₹325.00. Both the HTML page and the downloadable JSON use the same integer-paise calculation.

## Open the demo

[Open the hosted Settlement Release Desk](https://settlement-release-desk.vercel.app).

Vercel rebuilds the public demo when a commit lands on `main`. In Vercel’s Deployments view, open the production deployment to match its Git commit to the revision you pushed. The Jenkins runs shown in the demo come from the release evidence archived in this repository.

The hosted portfolio demo shows an archived Jenkins rehearsal with two successful deployments and a rollback. Release history includes the actual UTC journal entries, both artifact fingerprints and the restored release ZIP. The local installation below runs the pipeline and accepts new releases.

To publish the read-only site on Vercel, import this repository using the project root and the **Other** framework preset. The checked-in configuration runs `python3 build_public.py` and serves `public/`. No database, secrets or paid services are required. The build checks the generated artifacts against the archived SHA-256 values before writing the site.

On the installed Windows copy, double-click **start-demo.cmd**. Once the terminal prints the address, open [Payout snapshot](http://127.0.0.1:8765/) or [Release history](http://127.0.0.1:8765/releases). Leave the terminal open while using the demo. Ctrl+C stops the web server. Starting it again reopens the same release history.

For a fresh source checkout, use Python 3.11+ and Terraform 1.6+ below version 2. Run `python demo.py` from the project directory. Set `TERRAFORM` to the path of the executable if it is outside your PATH. The first Terraform initialization downloads the locked `hashicorp/local` provider unless a compatible local mirror is configured. The installed Windows copy includes that mirror and the Terraform executable.

The preview runs the local Terraform plan and prepares a first release. The Jenkins workflow below also runs the tests, promotes subsequent builds and archives the evidence.

## Run the Jenkins pipeline

Follow [the Jenkins setup guide](ci/README.md) for a personal Windows controller or a Pipeline job from Git. Use **DEPLOY** twice, then **ROLLBACK**. Each deploy receives a distinct version based on the Jenkins build number. On rollback, the production SHA-256 should match the first build’s archived SHA-256, and staging should still contain the second version.

| Stage | What to inspect |
| --- | --- |
| Test and package | Python tests and Terraform formatting run before the build. The candidate ZIP contains the report, its stylesheet and its JSON data. Building the same version from the same inputs produces identical bytes. |
| Plan and apply | Terraform writes separate staging and production target definitions. Jenkins applies the exact saved plan. The default listener ports are 8764 and 8765. |
| Stage and promote | The release tool validates the rows and totals. The smoke check requests the report, stylesheet, JSON and health endpoint through a temporary loopback HTTP server. Promotion compares the requested artifact’s SHA-256 with staging before copying its exact bytes to production. |
| Verify and archive | Jenkins checks production and archives its release record. Deploy jobs also archive the candidate ZIP. SQLite keeps the artifact, previous version and UTC event together in one transaction. |

## Rehearse a release by hand

Run the following in PowerShell from the project folder with Python available. These commands use the preview environments under `.runtime`. The Jenkins job has its own persistent directory.

```powershell
python demo.py --prepare-only
python releasectl.py build --version interview-2 --out dist/candidate.zip
python releasectl.py deploy --target .runtime/targets/staging --artifact dist/candidate.zip
python releasectl.py smoke --target .runtime/targets/staging
python releasectl.py promote --from-target .runtime/targets/staging --target .runtime/targets/production --artifact dist/candidate.zip
python releasectl.py status --target .runtime/targets/production
python releasectl.py rollback --target .runtime/targets/production
python releasectl.py smoke --target .runtime/targets/production
```

Keep the preview open in a second terminal to see a promotion or rollback take effect on refresh. The release journal shows the active and previous versions. Retrying the last rollback returns the existing result. A failed candidate or stale digest leaves the active production version intact.

## Verify and inspect

```powershell
python -m unittest discover -s tests -v
terraform -chdir=infra fmt -check -recursive
terraform -chdir=infra init -backend=false -lockfile=readonly
terraform -chdir=infra validate
terraform -chdir=infra test
```

The Terraform test and validation commands work from a clean checkout. To isolate their working files from an existing configured checkout, set `TF_DATA_DIR` to a separate empty directory. The [verification record](evidence/verification.md) identifies the tools, deployment exercises and checks used for this handoff.

## Operational scope

Both environments run on one computer. Terraform owns their JSON definitions and its own state. Python owns the local release databases and the read-only HTTP server. A rollback changes the published artifact. It does not reverse a Terraform change or an external financial transaction. The demo uses fictional data and neither reads nor modifies Project 1.

The application and pipeline require no cloud account, paid service, Docker installation or payment credentials. Keep the Jenkins controller and report servers on loopback for this personal lab. The checked-in sources omit tool binaries, Terraform state, Jenkins homes, credentials and generated releases.

The implementation uses the official [Jenkins Pipeline guide](https://www.jenkins.io/doc/book/pipeline/jenkinsfile/) and [Terraform saved-plan workflow](https://developer.hashicorp.com/terraform/cli/commands/plan).
