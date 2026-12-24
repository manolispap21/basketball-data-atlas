# Synthetic demo

[Back to the project overview](../README.md)

The demo is generated locally from original simulation code. No actual
basketball data, player identities, team brands, logos or source game payloads
are copied. The generator makes a provider-compatible schema so the normal
processing and analytics engine can be exercised without a network connection.
The FLS statistic-system tag represents a schema/coordinate convention, not a
claim that the events came from that provider.

## Launch

Install the dashboard requirements as described in [Getting started](GETTING_STARTED.md).
On Windows, double-click `Start_Basketball_Data_Atlas_Demo.cmd` from the project root.
The first launch generates the dataset and runs the normal reconstruction,
routine analytics and catalog publication. Subsequent launches reuse the
completed dataset. Open http://127.0.0.1:8051 if the browser does not open.

Alternatively, from the project root with the installed environment active:

```powershell
python -m scripts.demo.generate
python -m dashboard --data-dir demo_data --port 8051
```

On Linux the same Python commands work with the appropriate environment
interpreter. The ordinary `data/` directory and the port 8050 dashboard are
separate. Demo mode is read-only: do not enable updates or run remote
collection against its fictional competition IDs.

## What is generated?

- One fictional invitational tournament, four fictional teams and 48 players.
- A complete single round robin of six games, with one overtime in the default
  seed (20261235).
- Box scores, period scores, play-by-play, shot locations and substitutions
  generated from the same simulated event ledger.
- Persistent player and team tendencies, varied playing time, assists, rebounds,
  turnovers, steals, blocks, fouls and free throws.
- The usual reconstruction, routine competition analytics, and global catalog.

The generator independently checks parsed event scoring, individual and team
box counts, period scores, minutes, plus/minus and reconstructed possession
counts. `demo_data/demo_manifest.json` records the synthetic ground truth,
seed, processing statuses and catalog coverage. It is written only after
successful publication.

The simulator is deliberately simplified: it is not calibrated to a real
league or player, and it does not model every possible event, foul-out,
injury or rotation pattern. The default sample is intended to explore the
dashboard and test data consistency, not support real-world scouting or
establish statistical reliability. Explicit RAPM refits and cross-competition
history are not bundled with the automatic demo generation.

## Regeneration and safety

`demo_data/` is excluded from Git. Only source, docs and tests need to be
distributed. The generator refuses to overwrite an existing output directory
or generate inside the real project `data/` directory.

If generation fails or you want a new version, stop the demo dashboard and
rename the existing `demo_data` directory before launching again. Alternatively
choose a new output directory explicitly:

```powershell
python -m scripts.demo.generate --output demo_data_alternate --seed 12345
python -m dashboard --data-dir demo_data_alternate --port 8051
```

Custom output paths are not automatically ignored by Git; do not stage their
contents. Other seeds may not include overtime. The simulation requires the
installed project dependencies, but no external data.

Run the dedicated regression checks with:

```powershell
python -m unittest discover -s tests -p test_demo_data.py
```
