# Security note: `CredentialRef` secrets in run history and emitted events (PIR-888)

`CredentialRef` (`pirn.security.credential_ref.CredentialRef`) holds an API key,
token or DSN so it can travel through a tapestry without entering a hash or an
audit record. Its audit view is the constant `"<CredentialRef:redacted>"`, and
its `repr` hides the secret.

Some writers did not use that audit view. A `CredentialRef` in an `Any`-typed
position was expanded field by field to `{"secret": "<the raw secret>"}` and
written in plaintext. `Any`-typed positions include `RunResult.outputs`,
`KnotLineage.extra`, `StatusEvent.extra`, a user model's `Any` field, and a plain
dataclass. This page covers what was affected, how to find leaked secrets, and
how to remove them.

!!! warning "Not only credentials: every opaque value's hidden fields leaked"
    The cause was not specific to `CredentialRef`. Every `PirnOpaqueValue` that
    is a dataclass or a pydantic model was expanded the same way, so whatever
    its audit view deliberately leaves out was written too. That includes
    pirn-health's `ClinicalRecord`, `GenomicsRecord` and `ClinicalTrialRecord`,
    whose audit views drop `patient_id`, which therefore reached the same
    histories and emitter sinks.

    The fixes cover every opaque type: the histories since `f00b724b` (#401),
    and the emitters, including `OpenTelemetryEmitter`, since PIR-888. The scrub
    tool, however, recognises only the `CredentialRef` shape. **A clean scan
    does NOT mean a history holds no PHI or other private fields.** If
    pirn-health records (or your own opaque types with hidden fields) went
    through a history or emitter in the affected range, treat that history and
    its sinks as containing PHI. A type-aware scrub is tracked in **PIR-889**.

## What was affected

| Writer | Wrote the raw secret | Fixed in |
|---|---|---|
| `SQLiteHistory`: `runs.payload_json`, `lineage.payload_json` | yes (`dataclasses.asdict`) | `f00b724b` (#401) |
| `DuckDBHistory`: the same two columns | yes (`model_dump_json()`) | `f00b724b` (#401) |
| `PostgresHistory`: the same two `JSONB` columns | yes (`model_dump_json()`) | `f00b724b` (#401) |
| `LogEmitter(with_payload=True)`: `pirn_payload`; `pirn_extra` held the live value | yes | PIR-888 |
| `KafkaEmitter`, `ValKeyEmitter`, `WebhookEmitter`: every message and body | yes (`model_dump_json()`) | PIR-888 |
| `pirn-explore` HTML (`ExplorerHtmlGenerator`) | it re-renders lineage `extra` from a SQLite history, so it shows whatever that file holds; `pirn_explorer.html` files already written keep it | scrub the history, then delete or regenerate every `pirn_explorer.html` |
| `OpenTelemetryEmitter` | not a `CredentialRef` (its `repr` is redacted), but `str()` of a status `extra` value showed every field of any other opaque dataclass, such as a `ClinicalRecord`'s `patient_id` | PIR-888 |
| `SQLiteStore`, `PostgresStore`, `ValKeyStore` (`knots.config_json`) | no: `KnotConfig` has no field a credential can sit in; literal config values are only hashed | — |
| A field typed `CredentialRef` (`cred: CredentialRef`) | no: pydantic uses its audit view there | — |
| `DataStore`s | they hold the real value by design, so replay can serve it; sign them (`Signer`) and protect them like any secret store | — |

**Versions.** `CredentialRef` was added in `c6d6bc21` (2026-07-08). Every build of
`main` from that commit until `f00b724b` (2026-12-11) has the history leak. Every
build before the PIR-888 fix has the emitter leak. No release on PyPI is
affected: the newest published `pirn-core` and `pirn-agents` are 0.10.0
(2026-07-05), which predate `CredentialRef`. **TestPyPI is a different
matter:** it carries public development builds of pull requests
(`0.11.<PR>.devN`, up to `0.11.405.dev717`) built from code across the affected
range. Treat any of those as affected unless it was built from a branch that
already had both fixes. You are affected if you installed from source, a `main`
wheel or a TestPyPI dev build in that window, and a run's outputs, a lineage
`extra` or an emitted status `extra` held a `CredentialRef` or another opaque
value with hidden fields.

**Data written after the fix is clean, but data written before it is not.**
History databases, Kafka topics, log archives and webhook receivers keep the
secrets until you remove them. Rotate any credential that passed through a
recorded run, whether or not you scrub.

## How to detect

Do a dry run of `pirn-scrub-history`, which ships with `pirn-core`. It reads the
database, lists every row and JSON path it would change, and writes nothing. It
exits with `1` when it finds something, so it also works as a check in a script:

```bash
pirn-scrub-history sqlite pirn.db
pirn-scrub-history duckdb lineage.duckdb
PIRN_SCRUB_POSTGRES_DSN='postgresql://…' pirn-scrub-history postgres -
```

```text
sqlite: DRY RUN
  would redact runs[run-a] $.outputs.direct
  would redact runs[run-a] $.lineage[0].extra.cred
  would redact lineage[run-a, fetch] $.extra.cred
  runs: 3 rows scanned, 2 rows would redact, 12 values
  lineage: 2 rows scanned, 2 rows would redact, 2 values
  total: 4 rows, 14 values would redact (re-run with --apply to write)
  NOTE: this finds leaked CredentialRef secrets only. Before PIR-878 every opaque
  value's hidden fields were written too (e.g. pirn-health ClinicalRecord.patient_id).
  A clean result does NOT mean this history holds no PHI or other private fields.
  See docs/guides/credential-history-scrub.md (type-aware scrub: PIR-889).
```

The report never prints a secret, and every report ends with that note. A dry
run takes no locks: SQLite opens the file `mode=ro`, DuckDB `read_only=True`,
and Postgres reads in a `READ ONLY` transaction with plain `SELECT`s. For
Postgres, `-` reads the DSN from `PIRN_SCRUB_POSTGRES_DSN`, which keeps it out
of shell history and the process list.

Exit codes:

- `0` means clean, or `--apply` finished.
- `1` means a dry run found leaked values, and nothing else.
- `2` means the target is not a pirn history, could not be opened or locked, or
  a database driver reported an error. The message never contains the DSN or a
  password.

To audit by hand, these queries apply the same rule. Each one lists where a
leaked value sits, not the value itself. Run the same query against `lineage`
for the per-knot rows.

```sql
-- SQLite
SELECT r.run_id, t.fullkey
FROM runs AS r, json_tree(r.payload_json) AS t
WHERE t.type = 'object'
  AND json_type(t.value, '$.secret') = 'text'
  AND (SELECT count(*) FROM json_each(t.value)) = 1;

-- DuckDB
SELECT r.run_id, t.fullkey
FROM runs AS r, json_tree(r.payload_json) AS t
WHERE t.type = 'OBJECT'
  AND json_type(t.value, '$.secret') = 'VARCHAR'
  AND len(json_keys(t.value)) = 1;

-- Postgres
SELECT r.run_id, count(*) AS leaked_values
FROM runs AS r,
     jsonb_path_query(r.payload_json, 'strict $.** ? (@.secret.type() == "string")') AS m(hit)
WHERE (SELECT count(*) FROM jsonb_object_keys(m.hit)) = 1
GROUP BY r.run_id;
```

For an emitter sink (a Kafka topic, a log archive, a webhook receiver's store, a
trace backend), search the stored messages for `"secret":`. pirn cannot rewrite
those sinks. Delete or re-ingest them using the sink's own tools.

`pirn-explore` writes `pirn_explorer.html` into the folder it scans, by default.
An explorer page generated from a history before it was scrubbed still holds
whatever that history held. Delete every such file, or regenerate it after the
scrub.

## How to scrub

Stop every process that has the history open, then:

```bash
pirn-scrub-history sqlite pirn.db --apply
```

The same works for `duckdb` and `postgres`. You can also call the scrubber from
Python. Each backend's class has a `run(apply=...)` method that returns a
`HistoryScrubReport`:

```python
import asyncio

from pirn.security.history_scrub.sqlite_history_secret_scrubber import (
    SQLiteHistorySecretScrubber,
)

report = asyncio.run(SQLiteHistorySecretScrubber(path="pirn.db").run(apply=False))
print(report.render())
```

The DuckDB class is
`pirn.security.history_scrub.duckdb_history_secret_scrubber.DuckDBHistorySecretScrubber`.
The Postgres class is
`pirn.security.history_scrub.postgres_history_secret_scrubber.PostgresHistorySecretScrubber`,
which takes `pool=` or `dsn=`.

**The rule.** A raw JSON object cannot be told apart from a credential with
certainty, so the rule is narrow and every match is reported:

- It matches an object whose only key is `"secret"` and whose value is a string.
  That is exactly how a `CredentialRef` was expanded. Reproduced on `17b3cad1`,
  SQLite, DuckDB and Postgres all wrote `{"secret": "<raw>"}`, directly and
  nested in models, dataclasses and containers.
- It leaves alone an object with any other key, a non-string `secret`, or
  `"secret"` beside other keys.
- It can also match a user's own value that is literally `{"secret": "<str>"}`.
  That value is a secret by name, so redacting it is the safe outcome. Review
  the dry-run list if that matters to you.

**What `--apply` does:**

- It replaces each match with what pirn writes for a `CredentialRef` today:
  `{"__pirn_audit__": "pirn.security.credential_ref.CredentialRef", "view": "<CredentialRef:redacted>"}`.
  A scrubbed row therefore reads back exactly like a row recorded after the fix.
- It rewrites only rows that hold a match, as compact UTF-8 JSON. Every other
  value in those rows is unchanged. Rows without a match are not touched at all.
- It is **transactional**. The scan and every update run in one transaction per
  database: `BEGIN EXCLUSIVE` on SQLite, a transaction on DuckDB, and
  `SELECT … FOR UPDATE` in one transaction on Postgres. If any update fails,
  nothing is written.
- On SQLite it **enforces exclusive use**. It sets `PRAGMA locking_mode=EXCLUSIVE`
  and refuses with exit code `2` while any other connection has the file open,
  a reader holding a snapshot included. Before this check, a reader's snapshot
  made the WAL checkpoint come back busy, and the old bytes stayed in the file
  while the tool reported success.
- On DuckDB it **resolves symlinks** and rewrites the real file, and it refuses a
  file with more than one hard link, because the other names would keep the old
  bytes.
- It is **idempotent**. The replacement does not match the rule, so a second run
  finds nothing and writes nothing.
- It reports rows whose `payload_json` is not valid JSON and leaves them alone.

**Removing the old bytes from the database file.** An `UPDATE` alone does not
remove the secret from the database file:

- **SQLite:** the scrubber sets `secure_delete`, then runs `VACUUM` and a
  truncating WAL checkpoint. It checks the checkpoint's
  `(busy, log, checkpointed)` result and fails if the checkpoint did not
  complete, so a success means the file no longer contains the secret.
- **DuckDB:** DuckDB does not overwrite freed blocks. So the scrubber:
  - copies the database into a fresh file beside the real one, using
    `ATTACH` + `COPY FROM DATABASE`, which keeps tables, keys and indexes;
  - gives the new file the original's mode, and its owner and group where the
    process is allowed to (root is);
  - `fsync`s the new file, renames it over the original, and `fsync`s the
    directory.
- **Postgres:** the old row versions remain until they are vacuumed. Run
  `VACUUM (FULL) runs, lineage;` afterwards. It takes an exclusive lock, so do
  it in a maintenance window. The WAL, replicas, backups and `pg_dump` files
  taken before the scrub still hold the secret: expire them, or treat them as
  secret.
- **Out of scope for all three backends:**
  - the replaced DuckDB file's unlinked inode, until the filesystem reuses its
    blocks;
  - filesystem and SSD remanence;
  - copies of the database taken before the scrub: backups, snapshots, files
    someone copied.

  The scrub removes the secret from the database file, not from the disk.
  Rotate the credential.
