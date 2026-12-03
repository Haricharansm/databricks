# Crosslake — SQL Server and SSIS migration accelerator

A local web app for assessing legacy SQL, stored procedures, and SSIS packages, then generating Databricks SQL, Python/PySpark notebooks, migration plans, and draft workflow definitions with Lakebridge engines.

[Download the latest source ZIP](https://github.com/Haricharansm/databricks/archive/refs/heads/main.zip), extract it, and open a terminal in `databricks-main`. You do not need access to the remote workspace where this was built.

## Install and run

Requirements: Python 3.10+; Java 21+ for SQL/stored-procedure conversion; internet access during engine installation. Windows, macOS, and Linux are supported by the upstream engines, but this version was tested on Linux.

```bash
python setup_engine.py
python setup_ssis.py
python server.py
```

Open http://127.0.0.1:8000 **on your computer**. On Windows, use `py` in place of `python` if needed. SQL-only users can omit `setup_ssis.py`; SSIS-only users can omit `setup_engine.py` and Java.

- `setup_engine.py` downloads and SHA-256-verifies the pinned official Morpheus 0.10.0 JAR.
- `setup_ssis.py` installs official `databricks-bb-plugin==0.3.0` and its dependencies in `engine/bladebridge`, a project-local virtual environment.
- Neither standalone conversion route requires Databricks workspace credentials. Generated code is not run against your databases or workspace by this app.

## Use the app

1. Upload `.sql`, `.dtsx`, or `.ispac` files. Mixed batches are supported. Use the SQL and SSIS sample buttons to try it first.
2. Select **Assess readiness** and expand results. Review procedure parameters and unresolved textual references, or SSIS tasks, data-flow components, connections, parameters, and precedence constraints.
3. Select **Convert sources**. SQL/procedures use Morpheus; SSIS packages use experimental BladeBridge notebook conversion.
4. Select artifacts in the output dropdown. Inspect generated code, migration plans, diagnostics, and coverage. A partially converted batch explicitly lists blocked sources.
5. Select **Download bundle**. ZIP paths are preserved so notebook locations and workflow templates can be matched.

Assessment is available without installing either conversion engine. The UI displays engine readiness separately. In a mixed batch, an available engine can convert its sources while the coverage report records sources blocked by the other engine.

## Databricks settings and connection tests

The **Databricks settings** section configures workspace access and SQL warehouse defaults. It configures workspace access and runs connection probes. Converted SQL is executed only from the separate Deploy to Databricks section; notebooks and jobs are not deployed.

### Configure your workspace

1. Start the app and open **Databricks settings** in its sidebar.
2. Enter the base workspace URL from your Databricks browser session, such as `https://dbc-<workspace>.cloud.databricks.com`. Remove editor paths, `?o=...` query parameters, and fragments. An account-console URL is not a workspace URL.
3. Select one authentication method below. Enter credentials only in your local app or server environment, never in chat, source files, or GitHub.
4. Select **Save settings**, then **Test workspace connection**. This reads the current workspace identity through the workspace SCIM `Me` API and does not start a warehouse or run SQL.
5. Select **Load SQL warehouses**. Choose a visible warehouse or paste its ID, then save settings again. Listing warehouses does not start compute. If copying an HTTP path such as `/sql/1.0/warehouses/<id>`, enter only the final warehouse ID.
6. Optionally set a catalog and schema. Blank values use the workspace/warehouse defaults; these fields do not create objects or rewrite converted code.
7. To verify SQL access, explicitly check the compute-consent box and select **Run fixed SELECT 1 test**. This may start a stopped warehouse and use compute. The only submitted statement is `SELECT 1 AS connection_test`; uploaded SQL and validation-case query text are never submitted.

The warehouse test requests a 10-second inline wait with cancellation on timeout, a one-row/1 KB result bound, and verifies that the returned scalar equals 1. Pending tests receive a best-effort cancellation request when a statement ID is available. Canceled/pending tests are labeled not verified; cold warehouses may need warm-up before retrying. Check query history if cancellation or verification is incomplete. Workspace authentication, warehouse permission, and migrated-query correctness are separate checks.

Databricks Free Edition support depends on the authentication methods, SQL warehouse access, and APIs enabled for your account. If personal access tokens are disabled, use a supported CLI OAuth login. No live workspace account was available during development; API behavior was tested with mocked Databricks responses, not a real account.

### Authentication choices

| Method | Configuration and lifetime |
| --- | --- |
| Personal access token | Enter in the password field. It is sent to the local app server, held in memory, and never returned in settings responses or written to SQLite. The input clears after saving. Re-enter after restarting the server. A blank field preserves an existing token only for the same workspace and authentication mode. |
| Existing CLI OAuth login | Install the official Databricks CLI on the machine running this app and run `databricks auth login --host <workspace-url>` there. An optional profile can be selected in the UI. The app invokes `databricks auth token --host ... [--profile ...]` to obtain a token for a test; it does not start an interactive login or persist token output. CLI availability is not proof that a login is valid. |
| Server environment token | Set `DATABRICKS_HOST` and `DATABRICKS_TOKEN` in the app server process environment before starting it. The saved host must match the environment host before that token can be used. The token value is not displayed or copied into the database; the workspace URL is non-secret metadata and is saved normally. The app does not automatically load `.env` files. |

PAT creation and CLI OAuth availability depend on workspace policy and your permissions. Use the least-privileged account that can access the workspace and intended SQL warehouse. A valid credential can still receive a permission error when listing or using warehouses.

Only workspace URL, authentication-mode/profile names, warehouse ID, optional catalog/schema, settings revision, and sanitized test results are stored in the existing local database. Identity names in successful test results are non-secret metadata but can contain personal information. Tokens are not placed in browser storage, query strings, reports, source ZIPs, or GitHub updates. Changing the saved workspace or authentication mode clears the old session token. **Clear session credential** removes it and selects session-token mode; it does not revoke tokens or erase credentials managed by your environment or Databricks CLI.

Settings saves reset cached test outcomes. Displayed test outcomes are historical observations with timestamps, not a guarantee that a credential is still valid. After a restart, a historical successful test can remain visible while the current session has no token. Version checks reject stale edits and tests when settings change concurrently.

### Network and local hosting boundary

Requests use HTTPS with normal TLS verification and inherited proxy/CA settings. Supported workspace suffixes are `cloud.databricks.com`, `azuredatabricks.net`, and `gcp.databricks.com`; arbitrary hosts, IP addresses, custom ports, URL credentials, account-console URLs, and redirect targets are rejected. Government/custom workspace domains require a reviewed allowlist extension. Network, VPN, and private-DNS access still need to work from the app server.

The app's API accepts localhost/loopback Host headers for its listening port by default to reduce DNS-rebinding exposure. For an authenticated TLS reverse proxy, `ACCELERATOR_ALLOWED_HOSTS` can add comma-separated, exact Host-header values, such as `migration.example.com`; include a port when the browser Host header includes one. This setting is not an authentication mechanism. The included local app has no user accounts or per-user credential isolation: run it on a trusted computer. Shared deployment requires an authenticated gateway, TLS, appropriate access controls, and a reviewed credential model before enabling it for a team.

### Settings API

- `GET /api/databricks/settings`: non-secret settings, credential-presence indicators, and last test outcomes.
- `POST /api/databricks/settings`: save metadata and optional session `token`, using the current `revision`.
- `POST /api/databricks/test-workspace`: verify current identity using the saved `revision`.
- `POST /api/databricks/warehouses`: list visible warehouse metadata using the saved `revision`.
- `POST /api/databricks/test-warehouse`: fixed SQL probe; requires current `revision` and `allow_compute: true`.
- `POST /api/databricks/forget-credential`: clear the in-memory credential using the current `revision`.

All action responses are sanitized. Authentication failures, permission denials, unsupported APIs, network problems, and incomplete SQL probes are surfaced without returning raw upstream error bodies or CLI output. No token value is returned by any endpoint.

## Automatic fixes

Conversion and deployment repair common problems automatically and list every change, so you do not edit scripts by hand. Your uploaded sources are never modified.

- **Before conversion** (SQL Server script): adds the comma SQL Server lets you omit before a table-level `PRIMARY KEY`/`CONSTRAINT`/`FOREIGN KEY`; fixes a `PRIMARY KEY`/`UNIQUE` that names a column the table does not have when one existing column clearly matches (for example `Pk_RoleTypeID` → `RoleTypeID`), and otherwise removes that key (Databricks keys are informational).
- **After conversion** (Databricks SQL): removes bare `NULL` column constraints from `CREATE TABLE`, which Databricks rejects.
- **SSIS notebook repairs**: invalid BladeBridge `%DF%` assignment cells become explicit `NotImplementedError` blockers. Recognized single CozyRoc `Site | List Item` REST sources with string output columns receive an experimental Microsoft Graph reader; unknown filters, complex types, multiple REST sources, and unsupported components still require manual rewrite. Repairs are reported in engine diagnostics. Unsupported replacements remain blocked rather than being marked as successful conversions.
- **SSIS Execute SQL repairs**: static multi-statement `spark.sql` cells are split into one call per statement. Bare `NULL` constraints and stray/trailing semicolons are repaired; supported `CREATE TABLE` statements with defaults receive the Delta column-default feature property. Dynamic f-string SQL is left intact with a review note. The same SQL repair runs when importing older notebooks. Only unused known template imports are removed.
- **At deploy**: handles tables and views that already exist, so deployments can be re-run. **Skip** (default) adds `IF NOT EXISTS` and keeps the existing object and its data; **Replace** uses `CREATE OR REPLACE`, which rebuilds tables and deletes their data; **Stop with an error** keeps the original statement.
- **At deploy**: creates each schema the SQL writes to (for example `dbo`) with `CREATE SCHEMA IF NOT EXISTS` before the objects. Untick the option to skip this.

Changes appear under **Engine diagnostics & errors** ("Automatic fixes applied") and as notes in deploy Preview. Problems these rules do not cover still need a manual fix; paste the error to get help.

## Deploy SQL and import SSIS notebooks to Databricks

The **Deploy to Databricks** section runs a converted run's `.sql` files on the SQL warehouse saved in Databricks settings, using the saved default catalog and schema.

1. Configure Databricks settings: workspace URL and credential; choose a SQL warehouse for SQL execution and optional catalog/schema defaults. Save, then test the workspace connection.
2. Open a converted run in the Migration monitor. Its converted SQL files and Python source notebooks appear in the Deploy section, all selected. Deselect artifacts you do not intend to deploy.
3. Select **Preview statements** to see SQL actions and notebook import destinations in order. Nothing is sent to Databricks.
4. Tick the consent box and select **Deploy to Databricks**. Statements run one at a time through the SQL Statement Execution API. By default deployment stops at the first failed statement and shows the Databricks error message; choose **Continue with the remaining statements** to run everything and list all failures. **Cancel deployment** cancels the running statement and stops.

Before running, bare SQL Server style `NULL` column constraints (for example `col INT NULL`) are removed from `CREATE TABLE` column lists, because Databricks accepts only `NOT NULL` and columns are nullable by default. `NOT NULL`, `DEFAULT NULL`, strings and CHECK clauses are untouched, and Preview notes each adjusted statement. Files are split on top-level semicolons; semicolons inside strings, comments, `$$` bodies and `BEGIN … END` blocks do not split. Each statement may run for up to 15 minutes. Selected Python source notebooks are imported into the workspace without execution; workflow templates, plans and reports are not deployed. Preview shows each destination. Leave the notebook folder blank to use `/Users/<workspace-user>/crosslake_migration`, or choose `/Shared/...`, `/Users/...`, or `/Workspace/...`. Existing notebooks are preserved by default; enable **Overwrite existing notebooks** explicitly to replace them. Notebook-only imports need no SQL warehouse. Imported notebooks retain a review gate and receive a catalog/schema cell after it. Two-part object names keep their explicit schema; fully qualified names override the defaults. Create any required schemas before running notebooks. Deployment progress is kept in memory until the server restarts, and start/finish summaries are added to the run timeline. Fully qualified names in the SQL override the default catalog and schema.

## Migration monitoring dashboard

The monitor saves runs, source code, generated artifacts, assessment results, engine diagnostics, per-source review notes, and manual validation evidence in `.data/migration.sqlite3` on the computer running the server. This changes the earlier browser-only behavior: run data now persists until you delete it. The database and engine runtime files are ignored by Git and are never included in source downloads.

- **Assess readiness** creates a saved run and queues its assessment. **Convert sources** starts background conversion for that assessed run. One worker processes sources sequentially, recording each source as queued, converting, converted, or blocked.
- The page polls saved progress and restores the selected run after refresh. Closing a tab does not stop server-side work. Run history can be searched, filtered, paginated, and reopened to restore reports and downloadable artifacts.
- Dashboard counts summarize all saved runs/source attempts, not deduplicated database objects. Run timestamps display in your browser's local timezone. Durations refer to the current/last phase (assessment or conversion).
- Open a source's **Review notes & manual validation** panel to record pending/in-review/approved status, notes, and a manual validation result. Passed or failed validation requires evidence. A source must be converted and its review approved before you can mark it passed. Blocked sources cannot be approved or marked passed.
- These validation results are **manual attestations**, not automatic Databricks checks. The migration monitor is not connected to Databricks job execution; workspace connection probes are configured separately in Databricks settings. Saving a passed result does not remove SSIS notebook review gates, enable workflows, or set engine-generated `validated_on_databricks` to true.
- Review changes have an event history and version checks to reject stale edits from another tab. This single local workspace has no authenticated reviewer identities or tamper-proof audit guarantees.
- Use **New run from these sources** to create a separate attempt. Completed/failed runs are not silently overwritten or automatically retried. A server restart marks unfinished runs interrupted instead of claiming completion or replaying conversion.
- **Delete saved run** removes a finished run's sources, outputs, and review records from the app database. Active runs cannot be deleted. This is not a secure-erasure guarantee for disk backups or previously exported files.
- Exported readiness reports and bundles include the selected run's monitoring metadata and review history.

Keep the database private: it can contain proprietary SQL, package contents, connection values carried through engine output, and notes. It is not encrypted by this app. To back it up, stop the server and copy `.data/migration.sqlite3`. `MIGRATION_DB_PATH` can select a different local database file. Run one server process per database; multi-process scheduling is not supported. Graceful server shutdown waits for queued work; force-stopped runs are recovered as interrupted on the next startup.

### Monitoring API

- `POST /api/runs` with the existing files payload creates a persistent assessment run (`202`).
- `GET /api/runs` lists runs; `q`, `status`, `limit` (up to 50), and `offset` filter/page results. Global dashboard statistics accompany the list.
- `GET /api/runs/<id>` restores sources, assessment, artifacts, and history. Add `?summary=1` to poll progress without transferring source/artifact bodies.
- `POST /api/runs/<id>/convert` queues conversion of an assessed run (`202`).
- `POST /api/runs/<id>/review` records a source's review/manual result with its current version.
- `POST /api/runs/<id>/delete` deletes a non-active run.

Existing synchronous `/api/assess`, `/api/convert`, and `/api/export` endpoints remain for compatibility; direct synchronous calls do not create monitored runs. The web interface uses the persistent run endpoints.

## Validation workbench: SQL and stored procedures

The first validation workbench compares **result exports supplied by you**. It does not connect to SQL Server/Databricks, execute queries, or independently verify export provenance. A passing comparison establishes a match only for the supplied snapshots and declared rules; it is not proof of complete migration correctness. SSIS pipeline validation, procedure return codes/output parameters, multiple result sets, side effects, transaction behavior, and performance validation are not automated in this version.

### Suggested workflow

1. Open a saved migration run in the monitor after its active phase finishes. The workbench offers SQL files and stored procedures from that run.
2. Create a test case: select its source, give it a name and scenario, and optionally record the SQL Server/Databricks queries or procedure calls and a JSON object of parameter values. Query text is metadata only and is never executed.
3. Declare result columns using exact exported names, explicit types, nullability, and matching rules. Save the case before comparing. The **Load demo case** button supplies clearly labeled synthetic fixtures so you can learn the interface without database access.
4. Run both queries manually against aligned, representative fixtures or consistent snapshots. Export their result sets as UTF-8 CSV or JSON. Preserve decimal precision, NULL versus empty-string distinctions, duplicate rows, and any meaningful ordering.
5. Import or paste the SQL Server expected results and Databricks actual results. Record both export/query references plus execution evidence: fixture identity, parameters, export times, workspace/job references, and known limitations. These are manually supplied references, not authenticated execution evidence.
6. Select **Compare uploaded results**. Inspect individual checks, mismatch samples, and the recorded definition/evidence. Download the JSON comparison report.
7. Add cases for normal inputs, no rows, nulls, duplicates, decimal boundaries, date/time boundaries, and unsupported-feature rewrites. Each procedure result set should have a separate case. Review side effects and procedural semantics separately.

### Matching rules

| Mode | Behavior |
| --- | --- |
| Unordered | Exact normalized rows compared as multisets. Row order is ignored; duplicate multiplicity is preserved. Nonzero numeric tolerance is rejected. |
| Ordered | Rows align by position. Use deterministic source/target ordering. Explicit absolute numeric tolerances can be set per column. |
| Keyed | Rows align by declared unique, non-NULL keys. Duplicate/null keys fail the comparison. Keys always compare exactly; non-key numeric columns can have explicit absolute tolerances. |

Column names and field sets must match exactly, including case. Header order can differ because columns map by name. Every row must have the declared fields. Supported declared types are `string`, `integer`, `decimal`, `boolean`, `date`, and `timestamp`. These check exported values against the declared types; they do **not** inspect actual database column metadata.

- Strings remain case-sensitive and whitespace-sensitive. Numeric values are not implicitly converted into strings.
- Numbers use decimal arithmetic, not binary floating-point comparison. Integers must be integral. Numeric text can use standard decimal/scientific notation; non-finite values and excessively large numbers/exponents are rejected.
- CSV uses the explicit NULL token `\N` by default. Empty text remains an empty string. You can deliberately change the token, including selecting an empty token when that matches an export convention; doing so cannot recover empty-string/NULL distinctions already lost in an export.
- JSON uses actual `null`; a string containing a backslash followed by N is not treated as NULL. Duplicate JSON object keys and NaN/Infinity constants are rejected.
- Boolean values are true/false (JSON booleans or true/false text). Dates require `YYYY-MM-DD`. Timestamps require an explicit UTC offset or `Z`, normalize to UTC, and support at most six fractional digits. Naive timestamps and higher precision are rejected rather than silently assigned a timezone or truncated.
- JSON accepts a nonempty array of row objects or an explicit envelope such as `{"columns":["id","amount"],"rows":[]}`. Use the envelope for empty results; plain `[]` cannot establish a schema. CSV always requires headers.

Reports include row-count, schema, declared-type, null-count, key-quality (when applicable), and value checks. Exact duplicate-row counts are reported separately. Up to 20 mismatch samples are shown with a total value-mismatch count. Structural/type failures can stop value comparison; inspect earlier failed checks even when the value mismatch count is zero. `error` means the input could not be compared, not that a query execution failed.

### Definitions, history, and data storage

Each case belongs to one source/run. Saving edits creates a new version; previous comparisons retain their original definition and result. The current summary marks old-version comparisons as superseded rather than treating them as a pass for new rules. Version checks reject stale saves/comparisons from another tab.

Each attempt stores both raw result snapshots, input formats/hashes, the definition snapshot, source/run artifact hashes, manually supplied evidence, timestamp, and result in the existing local database. Reports are immutable through the app API. **Restore recorded inputs** reuses inputs from a historical attempt, while the next comparison applies the currently saved definition. The latest 50 comparisons per case are listed in the UI.

A matched comparison does not change source review, manually recorded validation status, notebook execution gates, `validated_on_databricks`, or deployment readiness. Comparison reports download separately from migration artifact bundles. Their mismatch samples, optional query text, and evidence can contain sensitive information; raw datasets remain in the local database unless you restore/export them yourself. Deleting the owning migration run cascades to its cases and comparison records.

Limits: 100 columns, 10,000 rows and 2 MB per result set; 100 cases and 500 saved attempts per run. No sampling or truncation is used to make a dataset pass. Database disk usage grows with saved snapshots; delete unwanted runs and maintain appropriate local access/backup policies. Existing local databases gain the validation tables automatically on server startup; no additional packages are required.

### Validation API

- `GET /api/runs/<run>/validation`: case list and current-definition comparison summary.
- `POST /api/runs/<run>/validation/cases`: create a case.
- `GET /api/runs/<run>/validation/cases/<case>`: definition and latest 50 attempt summaries.
- `POST /api/runs/<run>/validation/cases/<case>`: save a new definition version using the current `version`.
- `POST /api/runs/<run>/validation/cases/<case>/compare`: compare `expected` and `actual` datasets (`format` and `content`), with current `version`, `expected_ref`, `actual_ref`, and `evidence`.
- `GET /api/runs/<run>/validation/attempts/<attempt>`: immutable report and whether its definition has been superseded. Add `?inputs=1` to restore the recorded raw inputs.

## Inputs and assessment

### SQL and stored procedures

Supply T-SQL in `.sql` files, including `CREATE`, `ALTER`, or `CREATE OR ALTER PROCEDURE`. Morpheus generates Databricks SQL scripting equivalents where supported. The app inventories procedure names and parameter types/modes, flags output parameters, and shows unresolved textual table/procedure references.

The heuristic scanner also flags dynamic SQL, cursors, transactions, temporary tables, table variables, query hints, linked-server constructs, identity columns, MERGE, OUTPUT, exception handling, dialect-specific functions, TOP, collations, and session settings. Comments and literals are masked before scanning. Textual inventory is not a complete grammar or a resolved dependency graph.

The app does not silently translate unsupported procedural behavior into PySpark. Dynamic SQL, complex procedural logic, result sets, transactions, caller bindings, and target-runtime procedure support need review. Inspect Morpheus diagnostics and FIXME comments, then test representative cases.

### SSIS packages and projects

Upload unencrypted `.dtsx` exports, or `.ispac` project archives. Browser file inputs decode UTF-8 and BOM-marked UTF-16 text. ISPAC processing expands DTSX entries in memory, rejects unsafe paths/duplicates/oversized contents, and inventories other project filenames. No archive contents are extracted to disk.

Assessment inventories control-flow tasks, data-flow component types, connection-manager names/types, variable names/scopes, parameter names, precedence constraints, and embedded Execute SQL task text. Unknown components, Script Tasks/Components, nested loops/containers, package calls, conditional/failure branches, unresolved/cyclic edges, parameter bindings, and connection mappings are flagged.

**Project-level parameter values and connection-manager files are not applied by the per-package converter.** They must be mapped separately. Encrypted packages, DTDs/entities, unsupported formats, and deeply nested or oversized inputs are rejected. Remove embedded credentials before uploading packages. The assessment inventory does not include connection strings, but generated engine output can preserve values from source packages: review before sharing or deploying.

This assessment is a heuristic SQL scan and XML inventory, **not Lakebridge Analyzer** or a live database assessment. Complexity is High for high-severity findings, Medium for medium findings or an SSIS package, otherwise Low. No matching rules does not establish readiness. Data volumes, query history, live dependencies, and result equivalence are not assessed.

## SSIS output and workflow review

BladeBridge's supported SSIS target option is `SPARKSQL`. Its output is a Databricks Python source notebook using Spark SQL/PySpark APIs, not a guaranteed all-DataFrame implementation. This app requests that supported target rather than an unsupported `PYSPARK` SSIS flag.

For each package, the bundle includes:

- `notebooks/<package-key>/...`: original engine notebook/artifact paths, with a review gate added to executable notebooks.
- `plans/<package-key>.json`: source inventory, engine findings, review actions, and explicit `deployable: false` state.
- `workflows/<package-key>.job.json`: one package-level job template when the engine produces exactly one notebook entrypoint.
- `migration-coverage.json`: each source's conversion status in a mixed or SSIS batch.
- `report.json`: the assessment plus conversion metadata selected for export.

If the engine produces multiple notebooks, the app does not invent their ordering: it generates the plan and flags that the entrypoint/workflow needs manual construction. Templates are per package, not an inferred cross-package dependency graph. Intra-package ordering remains in engine-generated notebook code and is recorded in the source plan for review.

### Test in Databricks

1. Import generated `.py` source notebooks into your Databricks workspace, preserving their relative folders.
2. Map connections, secrets, catalog/schema names, file locations, variables, and parameter bindings.
3. Inspect **all** notebook cells. Script Task/Component C#/VB.NET logic requires manual rewriting; generated placeholders are not equivalent implementations. Review data-flow semantics, scopes, branch conditions, and transaction handling.
4. Replace `/REVIEW_REQUIRED/...` notebook paths in job templates with actual workspace paths and select compute supported by your workspace. No schedule is generated or enabled.
5. Set the notebook/job parameter `migration_reviewed=true` **only after review**. It defaults to `false`, causing the first notebook cell to stop before the generated body runs.
6. Run against disposable sample data and compare with source behavior: row counts, values, nulls, date precision, types, side effects, and failure/retry behavior.

Databricks Free Edition may be suitable for supported sample workloads; check its current compute, procedure, connection, and workflow capabilities. The app does not automatically deploy jobs, connect to a workspace, or claim Databricks execution validation.

## Alternative existing Lakebridge CLI setup

If `databricks` is installed and `LAKEBRIDGE_TRANSPILER_CONFIG` points to an existing Morpheus config, SQL conversion uses `databricks labs lakebridge transpile --source-dialect mssql --skip-validation true`. Otherwise it uses the local Morpheus JAR. `MORPHEUS_JAR` can override that path. `BLADEBRIDGE_PYTHON` can select an existing Python interpreter with the official BladeBridge package installed; keep the virtualenv executable path rather than resolving its symlink to a base interpreter.

## Verification

```bash
python -m unittest discover -s tests -v
node --check static/app.js
node --check static/monitor.js
node --check static/validation.js
node --check static/databricks.js
```

Tests cover SQL masking/line references, procedure metadata, SSIS inventory/constraints, unsafe XML/ISPAC inputs, output guards/paths, partial conversion, CLI behavior, LSP edits, HTTP routing/origin checks, and ZIP exports. Real Morpheus/BladeBridge integration tests skip when their engines are not installed. Browser testing on Linux exercised mixed-source assessment, actual engine conversion, artifact selection, ZIP download, and mobile layout. Monitoring tests also cover restart recovery, persistent artifacts/reviews, partial failures, evidence requirements, optimistic edit conflicts, pagination, and deletion. Browser testing verified refresh during conversion, restoration of saved reviews/artifacts, and history filtering. Validation-workbench tests cover exact decimal handling, row multiplicity, NULL/empty distinctions, ordered/keyed comparisons, explicit tolerances, timezone rules, invalid inputs, immutable version history, evidence requirements, run scoping, and persistence. Browser testing covered case creation/versioning, matching/mismatching CSV/JSON results, refresh restoration, file import, historical report download, and mobile layout. Databricks-settings tests also cover session/environment/CLI authentication selection, credential non-persistence, host binding, safe URL handling, sanitized failures, fixed-query consent, incomplete-probe cancellation, stale settings, and local API Host checks. Browser tests exercised settings against mocked API responses. Live workspace/warehouse testing and Databricks execution validation have not been performed.

## Runtime and limits

This remains a local pilot app; the GitHub repository is a downloadable source distribution, not a hosted web service. The server binds to `127.0.0.1`. Team hosting requires a Python/Java-capable server behind authenticated TLS hosting; the included Python server does not provide user accounts; durable run data is stored in local SQLite.

- Up to 50 expanded sources and 4 MB source text; ISPAC archives also cap total expanded contents at 4 MB / 200 entries.
- One background worker per server process; up to 20 active/queued runs. One engine conversion at a time per process. Each engine batch/package has a 180-second limit; Morpheus uses a 768 MB JVM heap.
- Maximum combined SSIS/mixed output: 200 artifacts / 16 MB. Input filenames are unique, flat, and limited to letters, digits, spaces, underscores, dots, parentheses, and hyphens.
- Sources and generated results are saved in the local monitoring database. Temporary engine working files are removed after processing. Saved runs can be restored after refresh.
- The app never executes uploaded SQL or generated notebook code; it invokes trusted engine programs to generate code.

## Upstream sources

- https://github.com/databrickslabs/lakebridge
- https://databrickslabs.github.io/lakebridge/docs/transpile/pluggable_transpilers/morpheus
- https://databrickslabs.github.io/lakebridge/docs/transpile/source_systems/ssis
- Morpheus artifact: `com.databricks.labs:databricks-morph-plugin:0.10.0`, SHA-256 `befab886308f7ccdc4775c9045f584209b6bd993a7eb2a65206be24edd5732d3`.
- BladeBridge package: `databricks-bb-plugin==0.3.0`.

Third-party engines download separately and remain subject to upstream licenses and notices. This is an independent accelerator, not an official Databricks product.

### Migration toolkit

The **Migration toolkit** section adds five connected workflows:

1. **Representative test suite:** create a saved run containing SQL decimal/NULL/duplicate cases, a procedure, incremental and lookup queries, the read-only SSIS sales sample, and a Script Task rewrite fixture. Convert it through Migration monitor. **Run local regression checks** checks inventory and result-comparator behavior; these checks do not certify conversion or run in Databricks. The sample folder contains expected SSIS CSV results.
2. **Automatic target validation:** save a case in Validation workbench, including declared result columns and one fully bound `SELECT`/`WITH` target query. Load the migration in the toolkit, select the case, upload an expected SQL Server CSV/JSON export, record its origin, and explicitly enable warehouse execution. Use **Execute target and compare**, then **Refresh tracked operations** until complete. A successful complete result creates an immutable comparison attempt with statement ID, workspace, warehouse, query hash, settings revision, and target execution evidence. Source export provenance remains user supplied. SSIS cases validate an explicit output query, not whole-pipeline behavior. Query parameters must be bound in the saved query; this mode does not interpolate the case parameters.
3. **Dependency mappings:** load textual SQL references, SSIS task names and connection-manager names. Save target object/connection references and notes in the JSON editor. These persist with the run and travel in its package; they do not rewrite converted code or resolve dynamic SQL/database metadata. Never put secrets in mappings.
4. **Deployment packaging:** download converted artifacts, content hashes, mappings, review status, validation summaries, deployment instructions, and a `databricks.yml` with dev/prod targets. Recognized Python source notebooks receive separate unscheduled serverless job resource definitions with `migration_reviewed=false`. Review compute compatibility, notebook paths, parameters, permissions, and orchestration before deploying. SQL artifacts and unsupported notebooks require an explicit reviewed task wrapper. Saved workspace credentials and uploaded result datasets are excluded; review generated artifact contents for sensitive literals before sharing. The package is not proof of deployment readiness. CLI validate/deploy use your local authenticated profile. Production requires explicit workspace/run_as configuration.
5. **Live job monitoring:** attach a numeric existing Databricks job run ID and refresh to retrieve lifecycle/result status, task states, and start/end times from the configured workspace. Tracking persists locally; this does not launch jobs. A run must be accessible to the configured identity. Settings changes require starting a new tracked operation.

Target validation uses the SQL Statements API with bounded inline results: a single chunk, at most 10,000 rows and a 900 KB requested byte limit. Truncated, incomplete, multi-chunk, ambiguous-column, or oversized results are refused rather than marked passed. Failed queries never create a successful comparison. Narrow the query into independently meaningful checks for larger datasets. Refresh operations manually after warehouse startup; execution continues in Databricks if this local app closes. Manage/cancel an outstanding statement in Databricks. A comparison never automatically approves migration review or marks the complete migration deployable.

All tracked operations, mappings, and comparison evidence persist in `.data/migration.sqlite3`. Preserve `.data` when updating the app. Credentials remain in the configured session/environment/CLI mechanism. Local fixture tests cover API request/result behavior; real workspace permissions, warehouse startup, and compute compatibility require a test in your environment.


### Testing a repaired SharePoint SSIS notebook

The SharePoint rewrite is an experimental starting point, not verified SSIS equivalence. Review field names (Graph uses internal field names), filters, row counts, NULLs, string lengths and destinations against the original package. Connection managers, credentials, local Windows paths and project expressions are not guessed. The generated code refuses unsupported complex Graph fields, overlength strings, page loops and driver limits rather than silently accepting partial data.

1. Register an Azure app with admin-approved Microsoft Graph application permissions: prefer `Sites.Selected` plus a grant to the required site, or use `Sites.Read.All` when appropriate for your organization.
2. Create a Databricks secret scope (default `sharepoint`) containing `tenant-id` (tenant GUID), `client-id`, and `client-secret`. Never embed secrets in uploaded packages, mappings or notebooks.
3. Set notebook widgets `sharepoint_host` (for example `contoso.sharepoint.com`), `sharepoint_site_path` (`/sites/Legal`), `sharepoint_list` (exact display name or list GUID), and `graph_secret_scope`.
4. Ensure the notebook environment has `requests`, Spark, Databricks widgets/secrets support, and outbound HTTPS access to `login.microsoftonline.com` and `graph.microsoft.com`.
5. Review the entire notebook before setting `migration_reviewed=true`. Test with a small list and compare outputs. The reader follows at most 1,000 pages and collects at most 100,000 rows on the driver, with bounded retries for throttling. It rejects redirects and Graph next links outside the expected API host. Use a production ingestion design for larger lists.

Notebook import is a workspace write, not a test execution. Import completion does not prove SQL correctness, SSIS control-flow equivalence, or successful access to SharePoint. Automated checks use simulated Graph and workspace responses; live credentials and source-specific equivalence must be tested in your environment.

## Lakeflow Studio: Jobs and Spark Declarative Pipelines

**Lakeflow studio** generates a separate review bundle from a saved SSIS run. It does not deploy resources, start compute, enable schedules, or execute SQL. Existing conversion, deployment and validation flows remain available.

1. Upload and assess SSIS packages in the migration workspace. For **auto_sql** tasks, convert the run first with BladeBridge so Lakeflow can extract static *converted Databricks SQL*, rather than executing original T-SQL. The existing read-only sales smoke package generates three notebook tasks with its two success dependencies.
2. Select the saved run in Migration monitor, open **Lakeflow studio**, and choose **Load selected SSIS run**.
3. Set the target catalog/schema and review each task mapping:
   - **auto_sql** extracts a supported static Execute SQL cell into its own guarded notebook. It refuses temporary objects, session directives, dynamic f-strings, variables, output/result bindings and stored-procedure mode. Separate task sessions are intentional; verify cross-task behavior. Generated SQL notebooks select the configured catalog/schema after their review gate; two/three-part object names retain their explicit namespaces. Existing mapped notebooks must configure their own namespace.
   - **pipeline** requires a recognized one-source/one-destination SSIS copy flow with direct lineage. Explicitly select a Unity Catalog source table (`catalog.schema.table`) or `/Volumes/catalog/schema/volume/path`, the target table, and batch/streaming mode. File inputs require a schema DDL and csv/json/parquet format; CSV assumes a header. Connection strings, credentials and source object names are not guessed or automatically remapped.
   - **notebook** references an existing workspace notebook you reviewed. Supply its absolute `/Shared`, `/Users`, or `/Workspace` path. The bundle does not include that notebook; configure its parameters, secret references and review guard in the workspace.
   - **unmapped** remains a blocker; no package Job is generated while any task is blocked.
4. Save mappings, preview generation, inspect each blocker and download the Lakeflow bundle. Edits invalidate the current preview. Profiles persist in SQLite with optimistic versions; changed source/conversion fingerprints require reviewing and saving the profile again.
5. Authenticate the Databricks CLI, run `databricks bundle validate -t dev`, inspect generated resources/code, and deploy explicitly with `databricks bundle deploy -t dev`. Serverless support, Unity Catalog permissions, pipeline capabilities and notebook paths must be verified in your workspace.
6. Review/test outputs before setting each generated notebook's `migration_reviewed` parameter and each pipeline's `crosslake.migration_reviewed` configuration to `true`. Start a test run in Databricks; compare outputs through Validation workbench. Existing job run IDs can be attached in Migration toolkit. Schedules are exported **PAUSED** even if a supplied profile requests otherwise.

**Generated assets:** per-task source notebooks, `pipelines/*.py` using `from pyspark import pipelines as dp`, `resources/lakeflow.json`, `databricks.yml`, a hashed `lakeflow-plan.json`, and a deployment README. SQL notebook tasks and pipeline tasks are connected with the original supported AND/success precedence edges. Disconnected roots remain independent; no cross-package order is invented. Default retries are zero because retrying DML may duplicate side effects; explicitly review idempotency before increasing them. Quartz expressions and timezones receive basic format checks; Databricks must validate scheduling semantics.

**Pipeline semantics:** batch mappings use `@dp.materialized_view` and refresh a snapshot; streaming mappings use `@dp.table`. Streaming file sources use Auto Loader with an explicit schema; streaming table sources must meet Databricks Delta streaming restrictions. Neither mode infers SSIS append/upsert/CDC behavior. Catalog, schema and target names currently accept simple identifiers only. Source schemas, column identity, parse rules, malformed records, ownership and output parity require review. No lookup/join/derived-column logic, custom REST reader, Script Task, source SQL filter or column rename is automatically translated into a declarative pipeline.

**Blocked orchestration:** nested containers, loops, event handlers, required transactions, disabled executables, custom concurrency limits, package/project variables and parameters, cyclic/unresolved edges, OR joins, and failure/completion/expression branches require manual orchestration. Do not bypass a blocker by assuming the omitted behavior is unnecessary. A blocked package has no Job resource; individual eligible pipeline resources may remain in a partial bundle for review and must not be mistaken for a complete migration.

The repository's `samples/lakeflow` folder provides a synthetic direct-copy fixture, CSV rows and configuration examples. The fixture exercises this accelerator's inventory/generation path; it has not been certified as a complete runnable SSDT/SSIS project. Generation and schema checks do not establish live Databricks execution or SQL Server equivalence.

References: [Lakeflow Python API](https://docs.databricks.com/aws/en/ldp/developer/python-ref), [Databricks bundle resources](https://docs.databricks.com/aws/en/dev-tools/bundles/resources).

## Assessment Studio

**Assessment studio** adds seven views while preserving Crosslake's SQL/SSIS conversion, validation, deployment and Lakeflow flows:

- **Highlights:** uploaded files/lines, statement units, unique normalized SQL texts, declared tables/views/procedures, reference-only objects, SSIS package/task counts, lexical control-flow indicators, complexity distributions and statement/object usage categories.
- **Analysis:** searchable SQL units, source-relative evidence, complexity, workload match status and object inventory. SQL previews are limited to 4,000 characters. Procedure/compound bodies remain one statement unit, not a count of every nested query. `GO` batches and top-level semicolons are separated. Counts and object resolution are lexical heuristics, not a SQL Server grammar-parser result.
- **Optimization:** source-linked review candidates such as SELECT *, leading-wildcard searches, DISTINCT and procedural iteration. These do not measure speedup, estimate savings, or automatically change production code.
- **Lineage:** switch between SSIS process/control flow and SQL/SSIS data references. Search/focus a node, follow immediate neighbors, inspect edge evidence, zoom/reset/full-screen, and export an SVG. SQL relationships are object-level and partly unresolved; SSIS paths are component-level. Recognized flat-file connection paths can appear as metadata endpoints; no filesystem existence or access is verified. Database connection strings are not exposed as graph labels. Column-level lineage and a live database catalog are not inferred. The focused canvas draws at most 20 upstream/downstream neighbors per side; the full retained edge list is in exported reports.
- **Scope:** choose uploaded entrypoint files. Static procedure/object/package references determine reachability and dependency planning waves. Cycles remain explicit groups requiring review. Files not reached are not classified as unused; dependency waves are not a runnable orchestration plan.
- **Workload:** import source-side Query Store or equivalent CSV/JSON evidence. CPU/duration totals, logical reads, application/user/file resource shares, query observations and interval trends come from this evidence only. No telemetry is fabricated when evidence is absent.
- **Recommendations:** Databricks-oriented migration actions and a Crosslake target architecture, with current source coverage stated as SQL Server and SSIS. A diagram does not assert deployed connectivity or additional source-platform support.

Select a saved run in Migration monitor, then choose **Assessment studio → Load selected run**. Reports download as a ZIP containing printable HTML, JSON, query/entity CSVs and recommendations. Open HTML locally and use browser Print to save PDF. Source identifiers and SQL are escaped for HTML and common spreadsheet formula prefixes are neutralized in CSV exports. Report data can contain sensitive source SQL; share only through approved channels.

### Runtime evidence contract

Workload import accepts a CSV header or JSON array, up to 2 MB and 5,000 rows. Required columns: `query_text`, `execution_count` (nonnegative integer), `interval_start`, `interval_end` (ISO timestamps with explicit offsets). Optional columns: `total_duration_ms`, `total_cpu_ms` (nonnegative finite totals), `logical_reads` (nonnegative integer), `application`, `user`. Missing metrics remain unknown. Record source/export origin, observation window and completeness in the evidence field. App-generated import timestamps and SHA-256 identify the upload; they do not authenticate its contents.

Matching ignores comments/whitespace and word case but preserves literal spelling/value and token boundaries. It is not semantic equivalence: parameterized queries and statement-only Query Store text may not match a compound procedure unit. Identical query text in different files is marked ambiguous and receives no unique file CPU/I/O attribution. Workload imports **replace**, not append, prior evidence; duplicate/overlapping rows inside an import are summed. Application/user dimensions are optional and are not invented from Query Store catalog rows. Resource shares are percentages of imported totals, not CPU utilization or infrastructure I/O capacity. Ranking tables retain up to 100 groups per dimension initially ordered by CPU/duration and show up to 30; changing the metric sorts that retained subset. Interval trends show the latest 100 retained chronological intervals.

Runtime observations never prove unobserved code unused. An object without an uploaded declaration is **reference-only**, not proven absent from SQL Server. Schema/database context, aliases, dynamic SQL and incomplete metadata can prevent correct resolution. Static scope relies on exact names or explicitly labeled unique-suffix heuristics. Recommendations require review of target plans, real data, runtime capabilities and semantic parity.

Scope choices and imported evidence persist in `.data/migration.sqlite3`, with versions to prevent stale-tab overwrites. Deleting a run cascades its evidence. Preserve `.data` during updates. Analysis is bounded at 3,000 statement units, 20,000 lexical tokens per unit, 8,000 graph nodes/object identities and 16,000 edges/references; reaching a bound marks the report incomplete. No parser, workload import, report generation or diagram executes SQL or calls Databricks.

Use `samples/assessment` for a synthetic end-to-end demonstration and a read-only SQL Server Query Store export template. The template must be reviewed and run in your own source environment; live SQL Server telemetry has not been verified here.

## Golden test automation and CI/CD

The **Test automation** section runs saved validation cases as a versioned suite.
Select a saved migration run, create cases in Validation workbench, load that run
in Test automation, and upload a golden CSV/JSON baseline for each case. Record
where the baseline came from and an input fixture/snapshot reference. CSV NULL is
`\N`; JSON NULL is `null`. Baselines must satisfy each case's declared schema.
Changing a case invalidates its baseline; changing artifacts or baselines marks
previous suite evidence stale without rewriting its saved report.

Choose a mode:

* **Recorded fixtures:** replays the latest current comparison's target dataset
  against the golden baseline without contacting SQL Server or Databricks.
* **Databricks:** runs the declared target SELECT/WITH queries on the saved SQL
  warehouse, optionally after an explicitly selected existing Databricks job.
* **SQL Server + Databricks:** optionally runs an allowlisted SQL Agent/SSIS job,
  queries SQL Server and compares its output to the golden baseline, then runs
  the optional target job and compares target output against both golden and
  source output. Source drift prevents the target job from starting.

Live queries and each job start have separate consent controls. Source execution
requires `pyodbc`, Microsoft ODBC Driver 18, and a connection string in
`CROSSLAKE_SQLSERVER_CONNECTION_STRING` on the app host. For example, configure
an encrypted connection with a dedicated least-privileged account outside the UI.
Allow SQL Agent jobs by setting `CROSSLAKE_SQLSERVER_ALLOWED_JOBS` to a JSON array
of exact approved names. Restrict those jobs to exclusive test use: SQL Agent does
not return a unique execution token for `sp_start_job`, so concurrent external
starts can make attribution uncertain. No arbitrary source commands are accepted.

Each query result is bounded to 10,000 rows / 2 MB. Databricks inline results must
be complete and single-chunk. Fully bind query values yourself and leave case
parameters empty for automation. Naive timestamps require an explicit source SQL
timezone conversion. Fixture preparation, input seeding, source/target snapshot
alignment, and source-export provenance remain operator responsibilities.

Suite history, stages, query IDs, job run IDs, hashes and comparison results are
saved locally. Cancellation requests stop tracked work where supported; an app
restart marks active suites interrupted and does not replay remote actions.
Inspect recorded remote IDs after interruption because jobs may still be running.
Suite passes never automatically approve source reviews or production deployment.

**Download CI package** exports selected golden data, definitions, a standalone
stdlib runner, JSON/JUnit reports and a manually triggered GitHub Actions workflow.
Explicitly approve dataset inclusion and use an approved private repository for
customer data. Optionally include the migration review bundle for protected dev
bundle deployment; only enable generated notebook review flags after every source
has been reviewed and approved. Configure the exported workflow's `crosslake-dev`
environment and Databricks OIDC identity using its included README. This is a dev
validation workflow; production promotion is outside this iteration.

Try the synthetic offline example without credentials:

```sh
python ci_runner.py samples/golden-suite/suite.json --mode fixtures --output suite-results
```

The runner exits nonzero on comparison, configuration or execution failure.
`--check-only` verifies manifest/baseline/candidate hashes without remote execution.
Reports redact mismatch values and SQL by default; review all metadata before
sharing. The repository CI runs local regression tests and this synthetic example;
it does not validate connectivity or execution in your real environments.

## Finding your way around Crosslake

The navigation follows the work rather than the order features were added:

1. **Start:** Overview → Add sources → Readiness report → Assessment studio.
   Assessment and conversion can begin without a Databricks connection.
2. **Build:** Conversion studio → optional Lakeflow studio for SSIS review bundles.
   Use **Runs & reviews** to inspect saved source progress and approve code reviews.
3. **Test & deliver:** configure Databricks settings when you need live access;
   define cases/compare exported results in Validation workbench, then use Test
   automation for golden suites. Review deployment options for your sandbox or
   target environment and retain validation evidence before production use.
4. **Manage:** Runs & reviews resumes saved work; Migration toolkit provides
   dependency mappings, local checks, existing job tracking and packaging tools.

Overview shows the selected saved run. Studios that offer **Load selected run**
keep their own loaded context, so check that panel's run label before editing or
executing. The sidebar highlights your location as you scroll. On smaller screens,
use **Menu** to navigate; keyboard users can use **Skip to main content** and Escape
to close the menu. Navigation does not bypass review or execution consent controls.

### Lakeflow single-row SSIS result outputs

Lakeflow `auto_sql` supports package-scope, output-only `User` Int32/Int64 variables
written once by an Execute SQL single-row result binding. Named columns and
zero-based ordinals map to Databricks task values; preview and the exported plan
show each producer and key. Generated tasks validate row cardinality, column
resolution, NULL/type and integer range before publishing values. Downstream
variable reads, input bindings, parameters, expressions, multiple writers, nested
scope and noninteger variable types remain blocked rather than silently losing
state. Run the generated notebooks as Job tasks to inspect task values.

See [the ProductPackage demo](samples/lakeflow/ProductPackage/README.md) for the
three-task demo and expected result (`ssis_User_ProductCount = 4`). It requires
an isolated sandbox because its first task drops and recreates `dbo.Product`.

## Lakeflow live deployment, monitoring and post-run golden tests

Lakeflow studio now has **Deploy, run & validate in Databricks** below the bundle
preview. Save mappings and resolve every package blocker first. All source files
must be converted and approved in **Runs & reviews**. The existing downloaded
bundle workflow remains available.

1. Save/test Databricks settings. The identity needs workspace import/export,
   Jobs create/run/read/cancel, and (for declarative data flows) pipeline create/read
   permissions. Runtime compute also needs access to the target catalog/schema,
   tables, volumes and source data. These privileges are workspace-specific.
2. In the live panel, click **Load selected run & history**, then **Review live
   deployment plan**. Verify the workspace, namespace and resource list. Confirm
   the displayed reviewed bundle and click **Deploy reviewed resources**.
3. Each deployment creates new resources and a unique folder under
   `/Shared/Crosslake/<migration-run>/<deployment-id>`. Existing Jobs/resources are
   not overwritten. Schedules stay paused. The live-deployed review gates are
   enabled only through the explicit reviewed-code deployment confirmation;
   exported bundles still default to disabled gates. No compute is started by
   deployment. Partial resources are retained with recorded IDs after failure;
   inspect them before retrying and remove them manually when no longer needed.
4. Choose the completed deployment and Job resource. Separately confirm execution
   and target-data changes, then **Run Job**. The app verifies imported notebook
   hashes and captured Job/pipeline settings before submission. It records the
   remote run ID, polls task states and exposes cancellation. Open the Databricks
   run link for full logs. Supported generated integer task values are returned
   as structured notebook results and shown in the evidence table.
5. To validate automatically, first create test cases in Validation workbench and
   save current golden baselines in Test automation. In Lakeflow's live panel,
   select those cases, record the aligned input fixture reference, and consent to
   post-run warehouse queries. Saved validation catalog/schema must match the
   deployment namespace. A successful Job then queues a golden suite linked to
   its deployment and remote run IDs. A failed/cancelled Job never starts it.
   Job success and data comparison status are shown separately. A validation
   failure or inability to start a suite never appears as a migration pass.

Definitions and baseline versions are captured before Job submission and checked
again before post-run validation. If they change during execution, validation is
blocked rather than silently using newer expectations. Workspace/credentials
revision changes or another active suite can also block validation; the original
Job result remains recorded. Inputs must be prepared/aligned by the operator;
only selected result queries are validated. No source SSIS job or source data
copy is automatically started by this post-run flow.

The app saves evidence locally and keeps credentials in existing session/env/CLI
handling. On restart, unfinished operations become `interrupted`; no deployment,
Job start, or validation is replayed. **Read remote status** can reconcile the
recorded run's state without resubmitting work. Workspace changes after the
pre-run verification remain possible; use access controls and isolated data to
prevent unrelated edits/updates during tests. Run polling is bounded to two hours;
cancellation requests wait up to a minute for remote confirmation, then require
inspection in Databricks. A lost create/submit response may leave an unrecorded
remote resource; inspect the unique folder and Jobs list before retrying.

Live deployment supports generated notebooks and generated declarative pipelines
orchestrated through Jobs, up to 100 tasks per Job. Existing external notebook
mappings remain export-only. Pipeline files are imported as Python notebooks and
referenced through pipeline notebook libraries. Workspace serverless/pipeline
capabilities must be tested in your tenant. This feature has automated fixture
and browser coverage; it has not been executed against a real Databricks workspace
from this development environment. No production promotion or auto-scheduling is
performed.

### Serverless environment compatibility

Lakeflow notebook Jobs require an explicit **Serverless environment version** in
Lakeflow studio. Use the numeric version offered by the target workspace's
**Environment and Libraries** editor, save mappings, regenerate the preview and
review the live deployment plan. Crosslake emits
`environments[].spec.environment_version`; it no longer emits the deprecated
hardcoded `client: "1"` for Lakeflow Jobs. A syntactically valid version is not a
compatibility guarantee: available versions depend on the workspace.

Existing Lakeflow profiles without this setting must be updated before generating
notebook Jobs. Existing deployed Jobs are not modified automatically. After saving
the supported version, explicitly create a new reviewed deployment and select that
new deployment for execution; old deployment snapshots still retain their old
configuration. Pipeline-only Jobs do not need a notebook environment selection.
An `Invalid platform channel Client-1` launch failure occurs before notebook code
executes; changing `migration_reviewed` or SQL does not fix it.

### Serverless environment compatibility (Client-1 fix)

Lakeflow notebook Jobs no longer generate the deprecated `spec.client: "1"`.
In Lakeflow mappings, set **Serverless environment version** to a numeric version
supported by the target workspace's Databricks **Environment and Libraries**
editor. Crosslake emits `spec.environment_version` in both downloaded bundles and
live deployments and includes the selection in the deployment plan and hash.
Version availability is workspace-specific; the example version used in local
fixtures is not a compatibility recommendation for every tenant.

Previously saved mappings have an empty selection until you choose and save a
version. No default is silently substituted. After upgrading, load the saved run,
select the environment version, save mappings, preview and deploy new resources.
An existing Job created with Client-1 is not automatically updated. Select the
new deployment/Job before running. Keep the old failed run for diagnostics.

This corrects the environment specification; it does not establish that your
workspace supports every version, or that target SQL and permissions are valid.
The screenshot error `Invalid platform channel Client-1` occurs before notebook
execution, so changing SQL or the migration review parameter cannot fix it.

### Windows conversion log locks (WinError 32)

If SSIS conversion reports that `lsp-server.log` in a temporary
`ssis-conversion-*` folder is in use, update Crosslake and restart the local app.
The LSP client now stops its own converter process tree on Windows, waits for
process exit, closes its handles, and retries temporary-folder cleanup briefly.
A remaining cleanup lock no longer discards successfully generated artifacts;
a warning identifies the retained folder, which may contain source code and logs.
Remove it only after the converter has exited and the files are no longer in use.
Actual conversion failures remain blocked and are not changed into successes.

For a previously failed saved run, use **Runs & reviews → New run from these
sources**, assess again, then convert. Existing failed records remain unchanged.
Do not remove `.data` or stop unrelated Python processes. The Windows process-tree
and lock handling are covered with simulated Windows tests; real conversion is
also checked with the locally installed engines on the development host.

## Application migration workspace

**Application workspace** groups up to 20 saved migrations into a business
application. Add selected runs from Runs & reviews, set recognizable business
labels and a naming prefix/environment, then review explicit success dependencies.
The source-to-target architecture register and scheduler register document customer
intent; they do not rewrite SQL, provision databases or infer execution contracts.

The application view includes normalized repeated-SQL groups with source locations,
static cross-asset object references, unresolved package references, source review
status and links to existing per-run execution/validation evidence. Duplicate
analysis is capped at 1,200 SQL units and reports truncation; per-run inventories
remain available for deeper review. A match is not proof of semantic equivalence.
No duplicate is removed and no caller is automatically refactored. Read-only
extraction candidates are exported for human review only.

A reviewed application handoff contains an architecture/naming report, application
manifest and source/artifact fingerprints, duplicate analysis, a shared runtime
logging notebook, and (when ready) child Job/pipeline resources plus a master
`run_job_task` workflow. Stable resource keys and an application-ID-based bundle name preserve references
and isolate deployment state while business labels control display names. Code review gates remain disabled; all schedules are
paused. CLI bundle validation and explicit sandbox deployment are required. This
iteration does not live-deploy the application master from Crosslake or certify
application-wide parity. Individual run live deployment/validation remains available.

Executable release is blocked by unconverted/unapproved sources, unreviewed
application dependencies/schedules, manual/unresolved architecture decisions,
unresolved package references, unsupported SQL/procedure-only members, invalid
Lakeflow mappings or distinct scheduler patterns that cannot safely share a master.
Blocked exports include reports/planning material, not executable Job resources.
Run deletion is prevented while the run belongs to an application; remove membership
and save first. Application saves use optimistic versions and exports reject changed
member snapshots.

### Reusable logging and positional SQL inputs

Lakeflow mappings can include **shared structured notebook audit logging**. SQL
notebooks reuse one `_crosslake_runtime` library per package, recording start,
completion/failure, correlation and run IDs, application/package/task identifiers
and duration. Only error class names are logged, not exception text, SQL, parameter
values or credentials. Choose JSON stdout or Python logging; configure a Datadog,
Splunk or other collector outside Crosslake. This is an integration point, not a
preconfigured external logging service or a row-level audit system.

Static Execute SQL Input bindings now support explicitly supplied, nonsecret
package-scope User Int32/Int64/string variables with contiguous zero-based positions.
Enter values as a JSON object in that task's Lakeflow mapping. Generated widgets
validate types/ranges; SQL values use named Spark arguments. Recognized engine
f-string placeholders are converted to bound markers by AST inspection, without
executing or formatting expressions. Unknown expressions, mismatched placeholders,
sensitive inputs, output-variable consumers, combined input/result tasks and stored
procedure calls remain blocked. SQL parameter types and source/target behavior
still require representative runtime testing.

### Scheduler and packaging consistency

Import scheduler mappings as JSON with member run IDs, original SQL Agent/Windows/
enterprise references, a user-translated Quartz expression and timezone. Imports
start unreviewed; explicitly review calendar, DST and dependency semantics before
export. A single reviewed schedule pattern is assigned to the application master,
paused. Distinct patterns block a single-master release. No source scheduler is
modified and no holiday/event-calendar translation is inferred.

Migration toolkit and its CI package exports now use explicit
`environment_version`, matching Lakeflow. Enter a supported version in Toolkit/CI
export, or reuse the saved Lakeflow version. Notebook Job packaging without a
version is blocked; the deprecated Client-1 fallback has been removed.

See [the daily finance application demo](samples/application-finance/README.md)
for two related packages, repeated SQL, an explicit BusinessDate input, optional
procedure assessment, logging, scheduler handoff and synthetic golden results.
These scenarios are tested locally with fixtures and installed conversion engines;
customer scheduling and live Databricks behavior need tenant-specific testing.


## Microsoft Fabric (export and manual sandbox validation)

Crosslake now has a separate **Build → Fabric studio** (`#fabric`). Existing
Databricks/Lakeflow profiles and deployment remain separate. Supported SSIS static
Execute SQL tasks reuse converted Spark SQL as an intermediate and become Fabric
Lakehouse `.ipynb` notebooks. Flat success/AND dependencies become Data Factory
Notebook activities. Single-row Int32/Int64 outputs use `notebookutils.notebook.exit`
JSON instead of Databricks task values. Notebook parameters use a tagged parameter
cell; review gates always default to the string `"false"`.

Demo: convert `samples/lakeflow/ProductPackage/ProductPackage.dtsx`, inspect code,
then select the saved run and open Fabric studio. Enter actual workspace/Lakehouse
UUIDs and name; choose a **schema-enabled Lakehouse** and create `dbo`. Save the
Fabric mapping and preview. Download/import notebooks into Fabric, verify their
Lakehouse attachment and SQL compatibility, then enter imported notebook IDs using
the generated task keys. Approve source reviews in Runs & reviews, reload/save the
Fabric profile, and preview again. A fully mapped, approved run exports
`pipeline-content.json`; otherwise it exports `pipeline-template.json` with mapping
instructions. Create/import the pipeline in Fabric and explicitly enable reviewed
notebook parameters before a sandbox run. Inspect output JSON; compare exported
Fabric results against source snapshots in Validation workbench.

The complete selected run is blocked if any task is unsupported. Input bindings,
output consumers, procedures, data flows, scripts, nested containers, conditional
branches, project parameters and Databricks-specific SQL need explicit rewrite.
Fabric compatibility is a separate review; Databricks review or execution does not
prove it. No resources are deployed by this feature. No Fabric credentials are
stored. No schedules, live Fabric API execution/monitoring, automated Fabric golden
queries, application master pipelines, Warehouse T-SQL or Dataflow Gen2 are provided.
Actual Fabric import and execution require a capacity-backed customer workspace and
have not been verified by the local regression suite. Do not advertise those
capabilities as automated or validated.

References: [Notebook activity](https://learn.microsoft.com/en-us/fabric/data-factory/notebook-activity),
[notebook authoring/import](https://learn.microsoft.com/en-us/fabric/data-engineering/author-execute-notebook),
[NotebookUtils](https://learn.microsoft.com/en-us/fabric/data-engineering/notebook-utilities),
[pipeline REST API](https://learn.microsoft.com/en-us/fabric/data-factory/pipeline-rest-api).


## Azure Marketplace recurring managed-service deployment (engineering preview)

See [the Azure Marketplace build and acceptance runbook](azure/marketplace/README.md).
The new package generator puts `mainTemplate.json` and `createUiDefinition.json`
at the ZIP root; the repository ZIP is not a Marketplace deployment package. The
customer-subscription appliance adds Entra/group authentication through a private
proxy, HTTPS, a persistent managed disk, Key Vault and identity-based Blob backups.
The release workflow builds an image and a preview ZIP. A public approved image,
Azure installation/recovery testing, commercial setup and Microsoft certification
are still required. This is not a certified offer, perpetual licence implementation
or completed Marketplace billing integration. The selected commercial model is a
recurring management fee, subject to Microsoft's Azure Application pricing rules.
