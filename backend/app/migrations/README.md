# Database migrations

Every schema change after the 10 built-in migrations in `db.py` (`MIGRATIONS`, frozen) is one file here:

- Name: `YYYYMMDD_<feature>.sql`, lowercase, e.g. `20261210_calibration.sql`. Files run in name order.
- `db.migrate()` runs each new file once, in its own transaction, and records its name in the table
  `schema_migrations(name, applied_at)`. Never change a file once it is merged; add a new one instead.
- Foreign keys are off while migrations run, so a table can be rebuilt (e.g. to change a CHECK constraint)
  without `ON DELETE` firing. Afterwards `migrate()` logs any broken references.
- Plain SQL only, no `BEGIN`/`COMMIT` in the file.
