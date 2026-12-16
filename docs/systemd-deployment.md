# systemd deployment and rollback

This operator runbook does not assume or change a production unit name, checkout path, service user, virtual-environment path, or database path. Replace bracketed placeholders with values discovered from the existing service. Do not run regression tests against production storage.

## 1. Record the current deployment

Before preparing the candidate, create a deployment manifest outside the application checkout and record:

- current commit (`git rev-parse HEAD`);
- unit name and complete unit definition (`systemctl cat [unit-name]`);
- `User`, `Group`, `WorkingDirectory`, `ExecStart`, and environment-file paths;
- the exact Python executable and virtual-environment path used by `ExecStart`;
- the configured `DB_PATH`;
- owner, group, mode, and relevant parent-directory permissions for the checkout, virtual environment, database, and database directory.

Useful read-only commands include:

```bash
systemctl show [unit-name] --property=User,Group,WorkingDirectory,ExecStart,EnvironmentFiles
stat -c '%n %U:%G %a' [checkout] [venv] [database] [database-directory]
namei -l [database]
```

Keep this manifest with the pre-deployment backup. Do not place secrets or environment-file contents in it.

## 2. Validate from an isolated checkout while production is running

Create an isolated checkout and disposable validation directory that cannot resolve to the production `DB_PATH`. Check out the exact reviewed commit by SHA and verify `git rev-parse HEAD` matches it.

Create a disposable Python 3.14 virtual environment inside that validation area, install the pinned requirements, and run:

```bash
python -m pip check
python -m compileall -q morkbotted tests
python -m unittest discover -v
docker build --tag morkbotted:v2-candidate .
```

Run the documented container persistence smoke test only with a disposable bind mount or Docker volume. Ensure production environment variables are unset or overridden so neither tests nor containers can open production storage.

Python virtual environments are not portable: scripts and entry points contain absolute paths. A validation environment may prove the dependency set, but it must not be moved or copied into a different live path. Prepare the release environment at the final path that `ExecStart` will use, or recreate it at that exact path during the maintenance window. If the existing unit uses a stable symlink, validate the versioned target at its final path before changing the symlink.

Do not stop production until the isolated checkout, Python checks, tests, and Docker checks have all passed.

## 3. Stop production and create a verified database backup

Stop the service and confirm it is inactive. Record the database and directory metadata again. With no writer running, use SQLite's backup mechanism to create a timestamped pre-deployment backup rather than copying only the main file while WAL data may be outstanding.

```bash
sqlite3 [database] ".backup '[backup]'"
```

Verify both the source and backup with a read-only SQLite client:

```bash
sqlite3 -readonly [database] 'PRAGMA integrity_check; PRAGMA foreign_key_check;'
sqlite3 -readonly [backup] 'PRAGMA integrity_check; PRAGMA foreign_key_check;'
```

`integrity_check` must return `ok`; `foreign_key_check` must return no rows. Record the backup checksum, owner, group, and mode in the deployment manifest. Keep any original `-wal` and `-shm` files with the maintenance artifacts until deployment is accepted.

Never run the unit or integration test suite with `DB_PATH` pointing at the production database or its only backup.

## 4. Deploy the reviewed candidate

1. Put the exact reviewed commit in the existing application location without changing the unit, service user, environment file, network settings, or database path.
2. Install or recreate the Python 3.14 environment at the exact path used by `ExecStart`; do not relocate a previously created virtual environment.
3. Run only non-data-mutating environment checks such as `python -m pip check` and import/compilation checks. Regression tests have already run in isolation.
4. Restore the recorded ownership and permissions where replacement operations changed them.
5. Start the existing unit and inspect status and recent logs.
6. Verify command sync, `/mork sheet`, `/mork scvmbirth`, and a read-only Farewell to Arms command before accepting the release.

## 5. Default rollback procedure

Unless backward-write compatibility has been independently tested and approved, rollback means restoring the matching pre-deployment code, virtual environment, **and pre-deployment database** as one release set.

Before restoring the old database:

1. Stop the service.
2. Back up the current post-deployment database with SQLite's backup mechanism.
3. Verify that post-deployment backup with `integrity_check` and `foreign_key_check`, record its checksum and permissions, and retain it for reconciliation.
4. Identify gameplay changes made after deployment. Preserve the post-deployment backup even though the old release will not use it; reconcile those changes manually or with a separately reviewed migration after service restoration.
5. Restore the recorded pre-deployment commit and the matching virtual environment at its original absolute path.
6. Restore the verified pre-deployment database and its recorded owner, group, and mode. Do not mix the old code with the post-deployment database by default.
7. Start the old release and repeat the status, log, MÖRK BORG, and Farewell smoke checks.

Keeping the post-deployment backup is mandatory because restoring the earlier database removes post-deployment gameplay from the active database. Do not discard or overwrite either backup until reconciliation and release acceptance are complete.
