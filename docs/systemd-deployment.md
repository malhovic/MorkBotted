# systemd deployment and rollback

This is an operator runbook. It does not assume or modify a particular production unit name, checkout path, user, or database path. Replace bracketed placeholders with values from the server's existing configuration.

## Pre-deployment checks

1. Confirm the reviewed release commit and record the currently deployed commit:

   ```bash
   cd [application-checkout]
   git rev-parse HEAD
   git status --short
   ```

2. Read the existing unit and environment configuration without editing them:

   ```bash
   systemctl cat [unit-name]
   systemctl show [unit-name] --property=User,WorkingDirectory,EnvironmentFiles
   ```

3. Stop the service before copying SQLite data, then make a timestamped backup of the database and any `-wal`/`-shm` sidecars present at the configured `DB_PATH`.

4. Build a fresh Python 3.14 virtual environment outside the live environment, install `requirements.txt`, and run:

   ```bash
   python -m pip check
   python -m compileall -q morkbotted tests
   python -m unittest discover -v
   ```

## Deployment

1. Check out the reviewed release commit in the application checkout.
2. Atomically replace or repoint the service's virtual environment with the verified Python 3.14 environment.
3. Do not change the existing unit, environment file, user, working directory, or `DB_PATH` as part of the code release.
4. Start the existing unit and inspect both status and recent logs:

   ```bash
   sudo systemctl start [unit-name]
   systemctl status [unit-name] --no-pager
   journalctl -u [unit-name] --since "10 minutes ago" --no-pager
   ```

5. Verify Discord command sync, `/mork sheet`, `/mork scvmbirth`, and one read-only Farewell to Arms command before declaring the release healthy.

## Rollback

1. Stop the service.
2. Restore the previously recorded application commit and its matching virtual environment.
3. Normally retain the migrated database: v2's additions are backward-compatible columns/tables. If rollback validation fails, restore the pre-deployment SQLite backup, including matching WAL/SHM state, while the service remains stopped.
4. Start the old release and repeat the status, log, MÖRK BORG, and Farewell smoke checks.

Never copy a live SQLite database without coordinating WAL state, and never test migrations against the production file. Migration verification belongs on a copy or disposable fixture.
