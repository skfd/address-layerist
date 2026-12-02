# 2026-12-02 — Making the address-layer builds faster

Brief from task-beholder: kk-TorontoAddressLayer averaged ~56 min a day (worst
117). The Dec 1 run spent 0–26 min in WSL (tippecanoe ~11 min, then tile-join
explode plus copying 175,211 .pbf to /mnt/c ~14 min), 26–53 min rendering
raster tiles on exactly one core, and 53–55 min on the gh-pages push.

## Before/after, Toronto (same Dec 1 slim, 524,936 addresses)

Machine: 24 threads, Windows 11, WSL2 Ubuntu, tippecanoe 2.49.

| phase                         | before                      | after            |
|-------------------------------|-----------------------------|------------------|
| tippecanoe                    | ~11 min (writing to /mnt/c) | 25 s (WSL /tmp; includes copying slim in and the mbtiles out) |
| explode + get tiles to Windows | ~14 min (tile-join -e 100 s + cp -r over 9P ~12 min) + rmtree | 35 s (sqlite3 on Windows, 16 threads, overwrite + prune) |
| **vector total**              | **~26 min**                 | **61 s**         |
| raster placement z17/z18/z19  | ~1.5 min (serial)            | 44 s / 9.5 s / 4.8 s (still serial) |
| raster rendering z16–z20      | ~25 min (1 core)             | 2.1 min (23 workers) |
| **raster total**              | **~27 min** (beholder); 35m56s in a contended reference run here | **211 s** |
| site                          | ~1 s                         | 1 s              |
| **vector + raster + site**    | **~53 min**                  | **4 min 33 s**   |

The "after" row comes from one uncontended run (`vector`, `raster`, `site`,
in that order) in a scratch copy, writing over an existing tree, which is the
same overwrite case the scheduled run has. Publish (~2 min) and the vault pull
are unchanged and were not run.

Oakville (71k addresses): vector 14 s, raster 59 s. Guelph (56k): vector
10 s, raster 58 s (89 s before the pool threshold dropped from 2,000 to 500
tiles, when its z17 still rendered on one core in 21 s).

The live entry point, `python run.py build` (slim + vector + raster + site,
spawn workers re-importing run.py), took 267 s for Toronto from the Dec 1 vault
file. The slim it wrote is byte-identical to production's, and so are both
tile trees.

## Individual measurements behind the choices

- tippecanoe with input and output on WSL's own disk: 32.7 s. The same command
  writing to /mnt/c had written 23 MB of 66 MB after 11 min and was then
  stopped. Copying the slim in took 1.6 s and the mbtiles out 0.9 s.
- tile-join -e into WSL /tmp took 100 s. A tar of that tree onto /mnt/c took
  5.5 s, which shows it was the per-file cost of `cp -r` over 9P, not the
  volume.
- Windows-side explode of 175,211 tiles: 117 s on 1 thread, 46 s on 8 threads,
  43 s on 16. Overwriting an existing tree took 43 s, the same as writing a
  fresh one. Reading each file first to skip the unchanged ones took 225 s,
  slower than just writing. rmtree of the tree took 46 s, so it was dropped in
  favour of a scandir prune.
- Placement in isolation (main's code): z17 61 s, z19 8 s; reading the slim
  file takes ~2 s per zoom. Rendering was ~95% of the raster phase.

## Equivalence (the merge gate)

- tippecanoe is deterministic: the run on WSL's disk gave all 175,211 tile
  blobs identical to the Dec 1 mbtiles.
- Toronto raster: all 176,682 PNGs are byte-identical to production's Dec 1
  tree and to a fresh reference build from main. Both comparisons used the
  same file-name sets in both directions.
- Toronto vector: all 175,211 .pbf are byte-identical to production.
  `metadata.json` differs: it is now tippecanoe's metadata table, where it used
  to be tile-join's rewrite. tile-join recomputed `bounds` from tile extents,
  signed `generator` as itself, appended a `{}` to `strategies`, and recounted
  tilestats `count` (982,484 summed per tile, against tippecanoe's 524,936
  features). No engine, site or sibling repo reads this file.
- Oakville and Guelph: every raster and vector tile is byte-identical to their
  Dec 1 production trees. That covers complexes, a sparse z20 and Guelph's
  z21.
- toronto-hidden-z19.csv: identical.
- The site's only difference is "last checked", which is the build date.

## Decisions

- Placement stays serial and global, as the brief allowed. Columns of tiles go
  to a spawn pool, so each process owns whole directories, with the heaviest
  columns first. Fonts are reloaded in the workers from (path, size).
- `workers` in [layer], or `$ADDRESSLAYERIST_WORKERS`; 0 means cores − 1. The
  vector explode uses min(workers, 16) threads.
- The WSL stage directory is `/tmp/addresslayerist-<slug>-<pid>`, so a
  verification build cannot collide with a scheduled one. It is removed by
  trap, inside the same `wsl` invocation, because of the VM idle timeout.
- Skipping unchanged tiles is parked (TODO.md). After the pool it would save
  little, and it adds a way for a stale tile to survive.
- toronto-streets-layer/src/vector.py has its own copy of the old WSL code.
  It was noted and not changed, since that repo is the user's call.
