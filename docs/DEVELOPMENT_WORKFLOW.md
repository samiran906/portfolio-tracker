# Portfolio Tracker — Development Workflow

**Last updated:** 7 December 2026 (Asia/Kolkata)

This document records the agreed collaboration and implementation workflow
for changes to the Portfolio Tracker repository and its SSH-hosted checkout.

## 1. Repository and working environment

- GitHub repository: `samiran906/portfolio-tracker`
- Branch: `main`
- SSH working directory: `/home/theboredeng/portfolio_api`
- Python environment: `venv`
- Source analysis baseline: GitHub repository, normally the `main` branch
- Runtime changes: applied by the user in the SSH checkout, usually through
  VS Code Remote SSH.

The GitHub repository is the source-controlled reference point. The server
checkout is where local implementation, tests and runtime verification occur.

## 2. GitHub-first source analysis

For Python source-code analysis, use the GitHub repository whenever possible.

1. Fetch the relevant source and test files from
   `samiran906/portfolio-tracker`, branch `main`.
2. Review the existing implementation and tests before proposing a change.
3. Identify the smallest set of files that need modification.
4. Compare against the server checkout when local uncommitted changes,
   deployment-specific differences or runtime behaviour could affect the
   answer.
5. Do not assume GitHub `main` contains local uncommitted work.

Ask the user to paste local file content only when the difference between
GitHub and the server checkout is material, or when the required information
cannot be established from repository source (for example runtime logs,
configuration shape, live schema or query output).

Never request or expose secrets from `.env`.

## 3. Applying code changes over SSH

The user prefers direct edits to the actual project files from the SSH
terminal.

- Provide executable terminal commands that modify the intended project
  files in place.
- Prefer small, deterministic Python or shell edit scripts with exact,
  unique-anchor checks.
- If an expected anchor is missing or appears more than once, stop without
  guessing or applying a partial replacement.
- Do not create temporary patch files under `/tmp` or require manual
  file downloads/transfers for routine source edits.
- Do not create per-change `.bak` files by default; the agreed workflow
  relies on reviewed source changes and GitHub checkpoints.
- Remember that uncommitted local changes are not backed up on GitHub.
  Never imply otherwise.

## 4. Pre-change Git inspection

Before editing, ask the user to run:

~~~bash
cd ~/portfolio_api
source venv/bin/activate
git status -sb
git log -1 --oneline
~~~

Review the status before proceeding.

- Preserve unrelated modifications and untracked files.
- Do not use `git add .` or `git add -A`.
- Do not use broad reset, checkout or clean commands to discard changes.
- Do not revert a file unless the affected changes have been reviewed and
  the user has explicitly approved that action.
- After editing, inspect the exact diff for the intended paths.

## 5. Protected local script

`reset_portfolio_data.sh` is protected.

Do not inspect, execute, modify, stage, commit, delete, rename or otherwise
touch this file. Its presence as an untracked file must not interfere with
normal work on explicitly selected source and documentation paths.

Do not run seed/reset scripts or alter database contents without explicit
approval.

## 6. Testing and review

Run the narrowest relevant tests first, then the full test suite when the
change is ready.

Typical full-suite command:

~~~bash
python -m unittest discover -s tests -v
~~~

Useful checks, depending on the files changed:

~~~bash
python -m py_compile path/to/changed_module.py
node --check path/to/changed_script.js
git diff --check
git diff --stat
git status -sb
~~~

Review the complete diff for the affected paths. Confirm that unrelated
files and the protected script have not been changed.

Report test counts and failures accurately. Do not describe a feature as
deployed merely because its unit tests pass.

## 7. Database and runtime safety

The following actions require explicit user approval before execution:

- Applying a database migration.
- Modifying database records or financial data.
- Running seed, reset or cleanup scripts.
- Restarting or stopping `portfolio_flask.service`.
- Changing production configuration or credentials.
- Running a batch market-data refresh that writes to the database.

Before a schema or valuation change, inspect the actual live PostgreSQL
schema/function definitions as appropriate. Do not assume repository
migrations fully describe the current database.

A passing test suite does not authorize a migration, service restart or
production deployment.

## 8. Documentation expectations

After a feature or meaningful implementation change is completed:

- Update the relevant design document.
- Add a dated entry to `DEVELOPMENT_LOG.md`.
- Update `PROJECT_CONTEXT.md` if the current implementation checkpoint,
  architecture, operational instructions or handover state has changed.
- Keep implemented behaviour distinct from proposals and future work.
- Record tests, migration status, restart/deployment status and commit status.

Documentation should describe what has actually been verified. Do not mark
a proposed provider, endpoint, worker or UI behaviour as implemented.

## 9. Commit and push approval

Do not commit or push automatically.

When the implementation and documentation are ready:

1. Show the user the final diff and test results.
2. Show the exact list of paths proposed for staging.
3. Wait for explicit approval before staging/committing or pushing.
4. Stage only explicitly reviewed paths.
5. Never stage `reset_portfolio_data.sh`.
6. Never force-push.

A user request to implement or test a change is not, by itself, permission
to commit, push, migrate the database or restart the application.
