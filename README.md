# Settlement Workbench

Reconcile an INR merchant ledger against a processor’s net payouts. A finance analyst can distinguish a declared processing fee from a short payment, investigate missing records, and export the original amounts alongside each review decision.

Use the bundled sample for a six-reference walkthrough. Each visitor gets a separate review history for fictional statements. [Open the live workbench](https://settlement-workbench.vercel.app)

Choose **Release desk** in the top navigation to see the payout snapshot, inspect two recorded Jenkins promotions and a rollback, and download the restored release ZIP. Both workflows share this deployment. The [release pipeline source and local instructions](release-desk/README.md) include the Jenkinsfile, Terraform configuration and archived run evidence.

## Try the sample

The package includes a [23-second walkthrough](demo/walkthrough.mp4) and both reports downloaded from the sample review. [Excel workbook](demo/example-review.xlsx) · [CSV register](demo/example-review.csv)

On a fresh checkout, build the frontend using the commands below. On Windows with `uv` installed, then double-click **start-local.cmd** and open [the local workbench](http://127.0.0.1:8126). The first launch downloads the Python dependencies. Stop the server with Ctrl+C.

1. Select **Use sample files**. Six fictional references produce three matches and three exceptions.
2. Open **Matched** and select `TXN-1005`. The processor declares a ₹20 fee on a ₹2,500 sale. The ₹2,480 deposit matches exactly.
3. In **Open**, select `TXN-1002`. The merchant expects ₹10,000 and receives ₹9,750 with no fee declared. Select **Follow up with processor**, enter a reviewer name and note, and save the decision.
4. Open **Follow-up** to see the ₹250 item. Download **Excel workbook** for statement totals, recorded follow-ups and the full register. **Export report (CSV)** downloads the register as plain data. Both retain the original ₹250 shortfall, the reviewer name and a UTC timestamp. Reimporting the same files in a different row order reopens the saved comparison.

### What the numbers mean

| Measure in the sample | Initial value | How to read it |
| --- | ---: | --- |
| Gross ledger | ₹14,949.50 | Sum of amounts expected by the merchant |
| Declared fees | ₹20.00 | Fees supplied in the processor statement |
| Deposited | ₹14,005.50 | Actual net payouts in the processor statement |
| Net difference | ₹924.00 | Signed differences summed across all references |
| Unreviewed variance | ₹1,174.00 | Absolute differences on the three open references |

The exceptions are a ₹799 missing payout, a ₹250 shortfall, and a ₹125 deposit without a ledger entry. The last one offsets part of the first two in the signed total. Recording a decision on the ₹250 item brings the unreviewed variance to ₹924. The imported amounts and the ₹924 signed difference stay intact.

## Bring a pair of statements

The merchant file uses `reference,amount`. The processor file uses `reference,amount` or `reference,amount,fee`. Its amount is the **actual net deposit**. If the fee column is present, enter an explicit zero on rows with no declared fee. Downloadable examples are in the `samples` directory.

- Both files use UTF-8 and accept up to 1,000 records and 256,000 characters each. The comparison uses exact, case-sensitive references.
- Enter nonnegative INR amounts with at most ten whole digits and two decimal places. The Python service converts to integer paise and rejects duplicate references in either file.
- Where both sides exist, the difference is gross ledger amount less declared fee less actual deposit. A missing payout contributes the amount expected. A processor-only row contributes the negative of its actual deposit, with its expected amount shown as unknown.
- The CSV includes every reference, the separate fee, original finding, review status, disposition, user-entered reviewer, note and UTC review time. Missing amounts are blank. A saved decision is immutable. Recording follow-up documents an investigation and does not post a journal entry or transfer money.
- The Excel workbook preserves references such as `00041` as text. Its Summary shows fees linked to ledger entries separately from fees on unmatched deposits. Follow-up includes recorded processor queries and ledger corrections. Transactions includes every reference. Ordinary amounts are numeric. Totals that exceed Excel’s 15-digit precision are stored as exact decimal text.
- The queue shows 25 references per page. Search and filters cover the entire comparison. Switching entries or opening history preserves unfinished notes in the current tab until the page is reloaded.
- This release supports one merchant record and one processor record per reference in a single currency. Split payouts, refunds and foreign-exchange matching require a different matching rule.

## Run from source

From the project root, build with Node 22.12+, npm and Python 3.12. The frontend build also verifies the archived release fingerprints and generates the Release Desk pages. If Python is outside your PATH, set `WORKBENCH_PYTHON` to the interpreter's full path before running npm.

```powershell
npm --prefix frontend ci
npm --prefix frontend run build
```

Python 3.12 runs the API. SQLite is the default local database. To start the application in PowerShell, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8126
```

Set `DATABASE_URL` to use a dedicated PostgreSQL database. The service creates its tables on startup. Existing local SQLite comparisons and review notes remain accessible after upgrading. The service leaves unavailable historical reviewer details blank.

The compiled app serves both the UI and [the API reference](http://127.0.0.1:8126/docs). For frontend development, run `npm --prefix frontend run dev` in another terminal. Vite proxies `/api` to port 8126.

## Storage and deployment

**Local workspace.** The default mode is intended for a trusted operator using the loopback address. `settlements.sqlite3` contains the run history. Back up that file or the configured PostgreSQL database to retain the work.

**Visitor demo.** Set `APP_MODE=demo` to give each browser a separate anonymous workspace. A browser can create ten distinct comparisons and reopen existing ones. The server scopes history, reviews and exports to its HTTP-only cookie. Clearing the cookie loses access to its runs. Enter fictional data in a shared demo. Reviewer names are self-reported.

**Free hosting configuration.** The included Vercel configuration builds the React frontend and serves the FastAPI app from `main.py`. Use the owner's personal Hobby workspace, a dedicated Neon Free database, and the included provider domain. Set the pooled PostgreSQL URL as the production `DATABASE_URL` secret. Vercel deployments enforce visitor isolation and require PostgreSQL when serving. Public hosting is a separate step from running or testing the local app. [Vercel FastAPI hosting](https://vercel.com/docs/frameworks/backend/fastapi) · [Vercel Hobby limits](https://vercel.com/docs/plans/hobby) · [Neon Free plan](https://neon.com/pricing)

### Deploy from this repository

Daksha’s `daksha12` Hobby project follows the `main` branch. A push starts a production build. The dedicated Neon Free database supplies `DATABASE_URL` to the production environment.

1. Import this repository into the owner's Vercel Hobby workspace, using the repository root as the project directory. The project configuration selects FastAPI, builds the frontend and requests the Singapore function region.
2. Connect a dedicated Neon Free database to the project's **Production** environment. Choose Singapore for the database region when available. Supply the pooled connection URL through the protected `DATABASE_URL` environment variable, then deploy or redeploy. The service creates its application tables in the new database. [Neon integration guide](https://neon.com/docs/guides/vercel-native-integration)
3. Open the production domain shown by Vercel. Load the sample, save a fictional review, download both reports and refresh the page. A private window should start with an empty run history. Select **Release desk**, open the release history and download the restored ZIP from the same domain.

## Verify

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
```

The suite covers exact money arithmetic, declared fees, invalid imports, old review records, stable run labels, concurrent decisions, database readiness, workspace isolation, demo quotas and both export formats. To include PostgreSQL acceptance tests, set `TEST_POSTGRES_URL` to a dedicated test database with permission to create temporary test schemas. The tests create, verify and remove their own schemas.

For the frontend, run `npm --prefix frontend run typecheck` and `npm --prefix frontend run build`. Use the sample above to exercise the compiled browser interface against a fresh SQLite database in demo mode. A second private browser window should begin with an empty history.
