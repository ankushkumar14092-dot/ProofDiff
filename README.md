# ProofDiff

**A green scan can still hide a new warning.** ProofDiff compares the effect of Ruff and ESLint exceptions in two Git snapshots. It reports newly hidden diagnostics, even when not a single exception directive changed. It does not infer the author's identity or intent.

[Open the interactive dashboard](demo.html) in a browser. It works offline. Compare Proposal, Fixed and Incomplete, select any file, filter by rule, or inspect and export the evidence. Use **Open JSON** to review a `--json` report from another checkout. The viewer accepts 1–10 schema 2 reports with coverage records, up to 5 MB. It does not authenticate imported data or upload your files.

## Run the planted example

Use Python 3.13, Git, Ruff 0.17.8, Node.js 24 and ESLint 10.17.0. From this folder, with Git, Node, npm and `uv` installed, run this bootstrap command (first use downloads dependencies):

```sh
npm exec --yes --ignore-scripts --package=eslint@10.17.0 -- uv run --no-project --python 3.13 --with ruff==0.17.8 python -I demo.py --with-error
```

Or, with those tools already on PATH, run `python3 -I demo.py --with-error`. Add `--json` for machine-readable reports. The demo creates temporary Git trees, not commits. It never executes the sample application. Its own exit code is zero only if the checker returns the expected exit codes (1, 0, and optionally 2).

In a fictional payment module a legacy file-level exception covers one old assertion. New runtime validation introduces another assertion. An existing JS exception also covers a new debugger statement. Normal visible output stays at zero. ProofDiff flags `payments/validation.py:7:5` and `web/receipt.js:3:5`. Explicit input validation and removal of the debugging statement restore the old hidden count. This demonstrates a policy change in effect, not an exploitable vulnerability.

| Local fixture | Hidden before → after | Completed / expected | Check exit |
| --- | --- | --- | --- |
| Proposal | 1 → 3 | 3 / 3 | 1, fail |
| Fixed | 1 → 1 | 3 / 3 | 0, pass |
| Incomplete JavaScript | 1 → 1 on completed files | 2 / 3 | 2, incomplete |

`notes.md` is outside the scanner profiles. The incomplete run is intentionally broken and is not a valid hackathon best save.

## Run against your project

From the root of the target Git repository, point the script at two revisions or tree IDs:

```sh
python3 -I /path/to/proofdiff.py --base origin/main --head HEAD --json > review.json
```

Replace `origin/main` with the reviewed branch tip or merge base for your workflow. Uncommitted edits are not included. Omit `--head` for `HEAD`. The default base comes only from `CHAINGUARD_BASE_REVISION`; there is no guessed fallback. `--json` includes both tree IDs, tool versions, file counts, findings, and policy-review notices. Treat paths as potentially sensitive; source lines and native diagnostic messages are not emitted. Failure to resolve Git inputs produces a short error instead of a coverage report.

| Exit | Meaning |
| --- | --- |
| 0 | No new hidden findings in scope. No relevant files produces no text output. Configuration notices are advisory. |
| 1 | At least one newly hidden diagnostic. Fix the underlying issue or get an independent policy review. |
| 2 | Incomplete: missing tools or refs, unsupported input, analysis failure, or resource limit. Do not treat as clean. |

## Chainguard installation

1. Enable [Chainguard Checks](https://www.chainguard.dev/docs/chainguard/checks/getting-started) on a repository you control. For a fresh repo, copy **both** `.chainguard/ci.yaml` and `proofdiff.py` to the same paths at the project root. The separately distributed single-file `ci.yaml` has the same Python checker embedded and only needs to be placed at `.chainguard/ci.yaml`. Pick one variant, not both.
2. If a workflow already exists, merge the five packages and `proofdiff` job into its compatible environment instead of overwriting it. Run `chainctl checks validate .` and `chainctl checks explain .`. No network destinations, secrets, API keys, or model calls are requested. Chainguard supplies Git, Python, Ruff, Node.js 24 and ESLint via Wolfi packages. The checker uses Node directly for the Wolfi ESLint entry point so it does not require a separate `/usr/bin/env` launcher. Host-side dependency resolution happens at admission, not during offline validation.
3. Open an owned, synthetic PR. Chainguard supplies `CHAINGUARD_BASE_REVISION` and a test merge at `HEAD`. Confirm actual package resolution, logs and both outcomes in hosted CI before requiring the check. For gradual adoption set `advisory: true` on the job before rollout. A failing job only prevents merges when the non-advisory presubmit summary is required in repository settings.
4. Protect the configuration, checker source and CODEOWNERS file with independent review. The job cannot guarantee its own integrity when a PR can edit its runner. Remove the job and its dedicated files to uninstall; do not remove unrelated requirements.

To generate a fresh single-file workflow from the source repository, run `python3 -I bundle.py ../ci.yaml` and `chainctl checks validate ../ci.yaml`. Use a new destination; generation replaces the selected file. Do not run the generator on unreviewed code.

## Reproduce the PR demonstration

`examples/checkout/` is an intentionally planted payment fixture. This repository includes an independent [GitHub Actions workflow](.github/workflows/proofdiff.yml) that installs pinned scanner versions in a hosted runner, extracts `proofdiff.py` from the PR base and compares the test merge. The workflow has read-only repository access. A result from this workflow is **not** a Chainguard run. Protect both workflows separately. The Chainguard job uses its own package declarations and requests no runtime network access.

1. On an owned machine, run `python3 -I demo.py --export ../proofdiff-fixtures`. This creates three new folders without modifying any Git refs. Use a fresh destination. The three snapshots are alternatives, not three folders to put in the PR.
2. On an empty demonstration repository, install ProofDiff and copy the **contents** of `baseline` into its root. Establish this as the initial reviewed revision. Enable the Chainguard GitHub App only for that repository. Confirm the correct organization and required terms yourself.
3. On a separate proposal branch, replace those fixture files with the contents of `proposal`. Open the PR and confirm both new diagnostics in the hosted result. Keep the PR URL and failing run link. Do not count setup errors as a detection.
4. Replace only the fixture files with `fixed` on the same branch. Do not change the checker or exceptions. Verify the new green run and retain both links. This planted example is for demonstration only. For Checkmate, create a fresh best save during the official window.

## Scope and tradeoffs

- Changed regular UTF-8 `.py`, `.js`, `.mjs` and `.cjs` files are read from Git as data. No checkout, application imports or project plugins. A fixed, isolated Ruff `S` profile scans Python normally and again ignoring `noqa`. ESLint uses `--no-config-lookup` with `no-debugger`, `no-eval`, `no-implied-eval`, `no-new-func` and `no-script-url`, comparing regular results with inline configuration disabled. No JSX or TypeScript parser. This is **not** an audit of the exact settings of an existing CI pipeline.
- Subtract visible from raw by rule and position within the same snapshot. Then compare hidden multisets across versions. Python uses named class/function scope and parsed statement structure. JavaScript uses rule and trimmed source line without trailing `eslint-disable-line`, not AST or scope matching. Line moves normally survive; changed constants or additional identical occurrences count. Moved JS statements with the same text can be indistinguishable, and formatting changes may trigger review. Previously visible matches are labelled `visible_to_hidden` rather than `newly_hidden` when possible.
- New visible-only findings belong to normal lint/security checks. Keep those checks enabled. Hiding a warning is not proof of a defect. Test assertions can be appropriate. Review before enforcing. Matching is structural, not semantic: renames, repeated statements, complex edits or code moving between files can cause ambiguous matches. Deleted files are not scanned. Git's rename detection is heuristic.
- Changes to parsed `ruff.toml`, `.ruff.toml` or `[tool.ruff]` in `pyproject.toml`, and paths starting with `eslint.config.`, `.eslintrc` or `.eslintignore` get a separate advisory. It does not determine if coverage expanded or shrank. Global exclusions, CI job execution, dependency analysis, other scanners and approval history are out of scope.
- Coverage = changed eligible candidate files with completed comparisons / all changed eligible candidate files. Deleted and unsupported files are listed separately. A detected rename out of scope requires review. The checker cannot prove another scanner ran. Limits: 100 changed supported files, 1 MiB per analyzed blob, 90 seconds per ESLint invocation for cold starts and 15 seconds per other subprocess. Unsupported syntax or relevant symlink means incomplete. A pass applies only to the selected profiles.

## Checkmate work log

**Pre-event · December 2026:** research, fixtures, Python and JavaScript adapters, per-file receipts, local CLI, dashboard, single-file workflow, offline validation, GitHub Actions and synthetic replay. This is not the event best save. The [event rules](https://www.wemakedevs.org/hackathons/checkmate/rules) require significant new work during January 28–31, 2027 IST for an existing project. Document it separately. Suggested event work: scope-aware JS identities, independent scanner-manifest reconciliation, held-out evaluation, fresh-repository installation and a real Chainguard red-to-green PR.

ProofDiff is available under the [MIT License](LICENSE). External tools retain their own licenses.

Conceptual references: [FSE suppression study](https://doi.org/10.1145/3715729), [Semgrep issue 11868](https://github.com/semgrep/semgrep/issues/11868), [Ruff S101](https://docs.astral.sh/ruff/rules/assert/), [Ruff CLI](https://docs.astral.sh/ruff/configuration/), [Chainguard configuration](https://www.chainguard.dev/docs/chainguard/checks/configuration).
