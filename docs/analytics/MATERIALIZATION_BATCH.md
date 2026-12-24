# Part 4.7B2: parallel production and portable checkpoints

This subpackage orchestrates the existing competition executor. It does not
alter the statistical engine, registry, fingerprint algorithm or receipt schema.
The original single-process executor remains available on Windows and Linux.

## Windows preflight

From the project directory, with collection, reconstruction and materialization
stopped:

```powershell
python -m unittest discover -s tests -p test_materialization_batch.py -v
python -m analytics.materialization.batch identity
python -m analytics.materialization.batch paths
python -m analytics.materialization.batch preview --plan "$HOME\Downloads\FIBA_benchmark_plan.json" --all-eligible
```

The Linux-only fork tests are skipped on Windows. The path command defaults to
verification only; no SQLite pointer is changed. The preview excludes competitions
without local source data and competitions without completed games. It refuses
invalid inventory or a different engine identity. It compares current inventory
counts against the saved plan, ignoring prior attempts. This comparison is not a
content checksum: the existing executor verifies actual source fingerprints before
and after each job. Keep source files frozen throughout production.

## Linux setup and transfer

Copy the complete stopped `data/materialized` directory (including SQLite state
and all referenced immutable versions) and all relevant source directories as a
single consistent backup. Do not copy a live SQLite database. Preserve source
code bytes (including CRLF/LF), source data bytes and the exact Python patch version
and fingerprinted package versions. The plan's engine identity must match the
Linux environment. Do not rewrite receipts or change fingerprints to force a
match. If exact dependency versions cannot be installed on Linux, stop and decide
on an explicitly validated migration strategy. Do not silently use a new plan to
bypass the mismatch.

On the transferred copy, with no readers or writers running:

```bash
python -m analytics.materialization.batch identity
python -m analytics.materialization.batch paths
python -m analytics.materialization.batch paths --apply
python -m analytics.materialization.batch preview --plan /path/to/FIBA_benchmark_plan.json --all-eligible
```

`paths --apply` verifies every current/last-good receipt and table SHA-256, accepts
only the exact expected relative path layout, and changes only the native path
separator in SQLite in a single transaction if ALL pointers verify. It does not
change receipt contents, fingerprints or job status. Repeat the command after
copying the completed materialized directory back to Windows. Rebuild the global
catalog after successful transfer. A catalog from before the run is only a snapshot.

## Production on a Linux VM

Run the test suite with real PyArrow first. Use a small pilot with two cold,
eligible competition IDs from the saved plan (choose after reviewing RAM and
resource limits):

```bash
python -m analytics.materialization.batch run \
  --plan /path/to/FIBA_benchmark_plan.json \
  --competition ID1 --competition ID2 \
  --workers 2 --report-dir /path/to/new-pilot-report
```

For full production, after confirming the pilot and testing the intended worker
count:

```bash
python -m analytics.materialization.batch run \
  --plan /path/to/FIBA_benchmark_plan.json --all-eligible \
  --workers 4 --report-dir /path/to/new-production-report
```

These are examples, not a measured recommended VM size or an instruction to
start full production before preflight. The CLI constrains native thread pools
to one thread per process and supports 1–8 workers. The parent acquires the same
exclusive Linux flock as the existing executor, and forked children inherit it.
Each child handles exactly one competition using independent SQLite connections
and distinct competition output paths. SQLite serializes short state transactions.
The scheduler starts larger workloads first, bounds simultaneous processes, and
waits for all workers before releasing the lock. A parent crash leaves the lock
held by surviving finite worker processes until they exit. On normal interruption,
children are terminated and joined before unlocking. No independent executor,
reader with exclusive lock, prune, collection or reconstruction may run at the
same time. Use local VM filesystem, not a network filesystem with uncertain lock
semantics. The CLI should run in a fresh process, not inside a notebook that has
already initialized scientific-library thread pools.

Reports contain per-competition logs, job statuses, exit codes, wall time and
Linux maximum worker RSS. `batch.json` is updated atomically after each completed
worker. The report directory must be new for every invocation. It does not replace
SQLite as the durable execution state. Existing checkpoints are reused normally;
rerun with a new report directory to resume, and use `--retry-failed` explicitly
for unchanged failed jobs. Missing worker reports, failed or blocked jobs and
incomplete status sets are flagged for review, not silently counted as success.
An expected blocked dependency from missing input can make the final command exit
nonzero even when no compute failure occurred. The review report must be assessed
before declaring the dataset ready. Catalog/read API source freshness remains
NOT_CHECKED; dependency-failure propagation to previous publications still needs
an integration check before release. This runner does not run selective RAPM.

## Tests and limitations

Synthetic tests cover path portability and corruption rejection, preserved
fingerprints, scope validation, lock compatibility, concurrent independent
competitions, reuse and abrupt worker exit/recovery. The three fork tests require
Linux; all other tests run on Windows. When PyArrow is absent, only the tests
substitute pickle for serialization; production requires real Parquet. Real
parallel throughput and memory must be measured on the VM. Per-worker maximum
RSS is not simultaneous aggregate RAM; use system monitoring for sizing.
