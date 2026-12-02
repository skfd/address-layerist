"""Build vector (MVT) tiles by driving tippecanoe inside WSL.

tippecanoe has no native Windows build, so this shells out to ``wsl.exe``.
See wsl-setup.md for the one-time WSL + tippecanoe install.

Only one file crosses the WSL boundary: the .mbtiles.  It is exploded into the
``{z}/{x}/{y}.pbf`` tree on the Windows side, with sqlite3 and a few threads.
That replaced ``tile-join -e`` into WSL's /tmp followed by ``cp -r`` onto
/mnt/c, which moved Toronto's 175,211 small files over the 9P share one at a
time and took ~14 minutes; the explode now takes under a minute.  The tiles are
the very blobs tippecanoe stored, gunzipped -- byte for byte what tile-join
wrote.  Only ``metadata.json`` differs: tile-join recomputed ``bounds`` from
the tiles and signed ``generator`` as itself, whereas this copies tippecanoe's
metadata table as it stands.  Nothing reads that file; it is kept so the
published tree has the same names.
"""

import gzip
import json
import os
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

# NTFS file creation stops scaling past this many threads (Toronto: 1 thread
# 117 s, 8 threads 46 s, 16 threads 43 s).
MAX_WRITE_THREADS = 16
# tile-join's key order for metadata.json; anything else follows, as stored.
_METADATA_ORDER = (
    "name", "description", "version", "minzoom", "maxzoom", "center", "bounds",
    "antimeridian_adjusted_bounds", "type", "attribution", "strategies", "format",
    "generator", "generator_options", "json",
)


def build_vector(cfg):
    """Run tippecanoe, then explode -> build/site/tiles/vector/{z}/{x}/{y}.pbf.

    Returns the number of .pbf files produced.
    """
    slim_path = cfg.slim_path
    if not os.path.isfile(slim_path):
        raise RuntimeError(f"Slim GeoJSONL not found: {slim_path}. Run 'slim' first.")
    os.makedirs(cfg.build_dir, exist_ok=True)

    slim_wsl = win_to_wsl(slim_path)
    mbtiles_wsl = win_to_wsl(cfg.mbtiles_path)
    attribution = cfg.attribution or f"(c) {cfg.provider}"
    options = (
        f"-Z{cfg.vector_minzoom} -z{cfg.vector_maxzoom} "
        f"--no-tile-size-limit --no-feature-limit "
        f"-l {cfg.layer_name} -n '{cfg.title_or_default}' "
        f"-A '{attribution}' --force"
    )

    print("Running tippecanoe ...")
    started = time.perf_counter()
    if os.name == "nt":
        stderr = _wsl(cfg, _staged_tippecanoe(cfg, slim_wsl, mbtiles_wsl, options))
    else:
        stderr = _wsl(cfg, f"tippecanoe -o '{mbtiles_wsl}' {options} '{slim_wsl}'")
    print(f"tippecanoe: {time.perf_counter() - started:.1f}s")
    dropped = [ln for ln in stderr.splitlines() if "dropping" in ln.lower()]
    if dropped:
        print("WARNING: tippecanoe reported dropped features:")
        for line in dropped:
            print(f"  {line}")

    print("Exploding mbtiles to a pbf directory ...")
    started = time.perf_counter()
    pbf_count, stale = explode_mbtiles(cfg.mbtiles_path, cfg.vector_tile_dir,
                                       min(cfg.worker_count, MAX_WRITE_THREADS))
    print(f"Vector tiles: {pbf_count:,} .pbf files in {cfg.vector_tile_dir} "
          f"({time.perf_counter() - started:.1f}s)")
    if stale:
        print(f"Vector tiles: removed {stale:,} stale tiles an earlier build left behind")
    if pbf_count == 0:
        raise RuntimeError("tippecanoe produced no vector tiles.")
    return pbf_count


def _staged_tippecanoe(cfg, slim_wsl, mbtiles_wsl, options):
    """One WSL command: tippecanoe on WSL's own disk, then copy the result out.

    Reading the slim file and writing sqlite pages across the 9P share is the
    slow part of running tippecanoe on /mnt/c, so both ends are staged in /tmp
    and only the two big files cross.  It is one invocation because /tmp lives
    in the WSL2 VM, which shuts down after ~60 s idle and takes /tmp with it.
    The staging directory is per process, so a verification build cannot trip
    over a scheduled one for the same city.
    """
    stage = f"/tmp/addresslayerist-{cfg.slug}-{os.getpid()}"
    return (
        f"set -e; rm -rf '{stage}'; mkdir -p '{stage}'; "
        f"trap \"rm -rf '{stage}'\" EXIT; "
        f"cp '{slim_wsl}' '{stage}/slim.geojsonl'; "
        f"tippecanoe -o '{stage}/out.mbtiles' {options} '{stage}/slim.geojsonl'; "
        f"cp '{stage}/out.mbtiles' '{mbtiles_wsl}'"
    )


def explode_mbtiles(mbtiles_path, out_dir, threads=8):
    """Write every tile of an .mbtiles as ``out_dir/{z}/{x}/{y}.pbf``.

    Rows are TMS, so y is flipped to the XYZ scheme the site serves; gzipped
    blobs are unpacked, as ``tile-join --no-tile-compression`` did.  Existing
    files are overwritten in place and only the tiles this .mbtiles no longer
    has are deleted afterwards -- clearing the tree first cost Toronto another
    ~46 s of deleting 175k files that were about to be written again.

    Returns (tiles written, stale tiles removed).
    """
    con = sqlite3.connect(f"file:{mbtiles_path}?mode=ro", uri=True)
    try:
        columns = {}
        for z, x, y, data in con.execute(
                "SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles"):
            columns.setdefault((z, x), []).append(((1 << z) - 1 - y, data))
        metadata = con.execute("SELECT name, value FROM metadata").fetchall()
    finally:
        con.close()

    def write(item):
        (z, x), tiles = item
        tdir = os.path.join(out_dir, str(z), str(x))
        os.makedirs(tdir, exist_ok=True)
        for y, data in tiles:
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            with open(os.path.join(tdir, f"{y}.pbf"), "wb") as f:
                f.write(data)
        return len(tiles)

    os.makedirs(out_dir, exist_ok=True)
    if threads > 1:
        with ThreadPoolExecutor(threads) as pool:
            written = sum(pool.map(write, columns.items()))
    else:
        written = sum(map(write, columns.items()))
    _write_metadata(os.path.join(out_dir, "metadata.json"), metadata)
    keep = {(z, x, y) for (z, x), tiles in columns.items() for y, _ in tiles}
    return written, _prune_pbf(out_dir, keep)


def _write_metadata(path, rows):
    """metadata.json in tile-join's shape: one key per line, its key order."""
    meta = dict(rows)
    keys = [k for k in _METADATA_ORDER if k in meta]
    keys += [k for k, _ in rows if k not in _METADATA_ORDER]
    body = ",\n".join(f"{json.dumps(k)}: {json.dumps(meta[k], ensure_ascii=False)}"
                      for k in keys)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("{\n" + body + "\n}\n")


def _prune_pbf(out_dir, keep):
    """Delete ``{z}/{x}/{y}.pbf`` files not in ``keep``; return the count.

    Anything that is not a tile is left alone, and a column or zoom directory
    is removed only once nothing at all is left in it.
    """
    removed = 0
    with os.scandir(out_dir) as zooms:
        for zd in zooms:
            if not (zd.name.isdigit() and zd.is_dir()):
                continue
            z = int(zd.name)
            with os.scandir(zd.path) as xs:
                for xd in xs:
                    if not (xd.name.isdigit() and xd.is_dir()):
                        continue
                    x = int(xd.name)
                    with os.scandir(xd.path) as files:
                        for tile in files:
                            stem, ext = os.path.splitext(tile.name)
                            if (ext == ".pbf" and stem.isdigit() and tile.is_file()
                                    and (z, x, int(stem)) not in keep):
                                os.remove(tile.path)
                                removed += 1
                    if not os.listdir(xd.path):
                        os.rmdir(xd.path)
            if not os.listdir(zd.path):
                os.rmdir(zd.path)
    return removed


def win_to_wsl(path):
    """Convert a Windows path to its /mnt/<drive> WSL equivalent.

    Off Windows there is no WSL in between, and the path is returned as is.
    """
    if os.name != "nt":
        return os.path.abspath(path)
    drive, rest = os.path.splitdrive(os.path.abspath(path))
    return f"/mnt/{drive.rstrip(':').lower()}{rest.replace(chr(92), '/')}"


def _wsl(cfg, command):
    """Run a bash command inside WSL (or directly, off Windows).

    Returns stderr; raises on failure.
    """
    prefix = ["wsl", "-d", cfg.wsl_distro] if os.name == "nt" else []
    result = subprocess.run(
        [*prefix, "bash", "-lc", command],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.stdout:
        print(result.stdout.rstrip())
    if result.returncode != 0:
        print(result.stderr.rstrip())
        raise RuntimeError(
            f"WSL command failed (exit {result.returncode}). "
            f"Is WSL + tippecanoe set up? See wsl-setup.md."
        )
    return result.stderr or ""
