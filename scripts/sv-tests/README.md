# sv-tests Pages pipeline

[The workflow](../../.github/workflows/sv-tests-pages.yml) runs on pushes to
`main`.

## Inputs and outputs

1. From the pinned sv-tests checkout, run `bash "$GITHUB_WORKSPACE/formatter/scripts/sv-tests/report.sh" GENERATORS`.
   `GENERATORS` is the directory containing the two pinned report scripts.
   Set `FORMATTER_SHA` to the tested commit, `FORMATTER_REPOSITORY` to
   `owner/repository`, and `RUNNERS_FILTER=VerihoggFormat` as in CI. The
   formatter and `slang-driver` must be on `PATH`. The script patches and
   smoke-tests the pinned runner, then runs `make info`, gets the generator
   list, and calls `make generate-NAME` followed by `make` for each generator.
   It runs `fusesoc` and `black-parrot` after the others, preserving their
   order from the list, then runs `make report`. A failing command stops the
   script.
2. `prepare-report.py REPORT GENERATORS FORMATTER SNAPSHOT` turns the runner
   table into `report.html`, installs the landing page as `index.html`, and
   adds `unsupported.html`, `constructs.html`, and `sv-tests-reports.css`.
   It generates the full report and writes the snapshot before generating the
   compact report. With zero warning tests, it renders the empty compact page
   directly. The snapshot path in `report.sh` is
   `${RUNNER_TEMP:-out}/formatter-history-snapshot.json`. CLI validation errors
   exit with status 2. A failed generator is reported by the wrapper as an
   error with status 1.
3. `publish-history.sh FORMATTER REPORT SNAPSHOT [--publish]` writes
   `history.html` using the `formatter-history` branch at `HISTORY_REMOTE`,
   or an empty archive when no remote is configured. `--publish` requires
   the remote and records the snapshot before rendering. CI supplies this
   flag on upstream `main` when the history token is available. The archive
   is committed and pushed only when its files change.
4. `unsupported_report.py PROJECT --site -o OUTPUT` generates each project
   artifact. The standalone command can render a report listing skipped files
   even when every file fails. In Pages mode, that case exits with status 2.
   After downloading the base site and the available project artifacts,
   `build_index.py --assemble-site SITE ARTIFACTS` copies
   `unsupported-*.html` into `projects/details/`, writes
   `projects/index.html`, and adds project links to the base reports.
   An empty artifact directory produces an empty project index. Missing
   artifact directories and invalid navigation markers exit with status 2.
   Both Python commands exit with status 0 on success and support `--help`.

The workflow passes the build as `formatter-closure`, the base site as
`sv-tests-site` (containing `sv-tests-site.tar`), and each project report as
`unsupported-project-NAME`. It uploads the assembled tree as
`sv-tests-report` and packages the same tree for Pages. A failed base report
can be uploaded as `sv-tests-incomplete-report`.

## History archive version 1

`history.json` contains `version: 1`, a `runs` array, and an optional
`backfill` array for the historical commit inventory. Runs store commit
metadata, the configuration ID, the previous SHA and commit distance, a
baseline flag, and support changes. Comparable runs can also store diagnostic
and report count deltas. Snapshots are stored under
`snapshots/<sha>/<config_id>.json`. Their configuration includes the sv-tests
revision, Slang version, and digest of the pinned diagnostic parser. The
configuration ID is a SHA-256 digest of the configuration serialized with
sorted keys.

A repeated snapshot identity is skipped. A change of configuration starts a
new baseline. When recording the latest run, the previous archived SHA must
be on the tested commit's first-parent history. `backfill-history.py` builds
an archive from collected snapshots and the commit inventory. Support changes
come from named construct and unsupported token diagnostics in sv-tests.
A diagnosis is considered resolved when it disappears and each test that
reported it passes syntax-tree verification in both runs. A new diagnosis is
shown as a regression only if every test reporting it previously passed
without warnings and passes syntax-tree verification in both runs. Other new
diagnoses are shown in the expandable diagnostics list. Older snapshots may lack
`verified`, `report_metrics`, or `unsupported_tokens`. Token changes require
token data in both snapshots.

## Refactor parity checks

Capture the same inputs on the base commit and after each pass. Compare exit
statuses, generator invocation order, artifact trees, JSON, HTML links, and
counts. Normalize generated timestamps and temporary paths in HTML.

| Input | Expected behavior to compare |
| --- | --- |
| Runner report with warnings, without warnings, and with an external generator error | Full and compact pages, snapshot, and files left on failure |
| Mixed project with repeated diagnostics and a timeout, plus a project with only failures | Category labels, totals, first line per file, row order, and standalone and Pages exit statuses |
| All, some, or none of the project artifacts, plus malformed report markers | Site tree, relative links, index counts, and failure status |
| Old and new snapshots, configuration change, repeat, and backfill | Archive JSON and timeline, including metric Before and After values |
| Regular and resource-heavy generator targets, plus a failing target | Arguments to `make`, generator order, and stopping at the first error |
