"""Tests for exploding an .mbtiles on the Windows side (see vector.explode_mbtiles).

This replaced ``tile-join -e`` plus a ``cp -r`` out of WSL, so it has to write
what tile-join wrote: XYZ paths (rows are stored TMS), unpacked blobs, and no
tile left over from a build that had more of them.
"""

import gzip
import json
import os
import sqlite3
import tempfile

from addresslayerist import vector


def _mbtiles(path, tiles, metadata=(("name", "Test"), ("format", "pbf"))):
    """tiles: {(z, x, y_xyz): bytes}; stored gzipped and TMS, as tippecanoe does."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, "
                "tile_row INTEGER, tile_data BLOB)")
    con.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
    for (z, x, y), data in tiles.items():
        con.execute("INSERT INTO tiles VALUES (?, ?, ?, ?)",
                    (z, x, (1 << z) - 1 - y, gzip.compress(data)))
    con.executemany("INSERT INTO metadata VALUES (?, ?)", metadata)
    con.commit()
    con.close()


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def test_tiles_land_at_xyz_paths_unpacked():
    with tempfile.TemporaryDirectory() as tmp:
        mb = os.path.join(tmp, "t.mbtiles")
        out = os.path.join(tmp, "out")
        _mbtiles(mb, {(12, 1144, 1495): b"a", (13, 2289, 2991): b"bb"})
        written, stale = vector.explode_mbtiles(mb, out, threads=2)
        assert (written, stale) == (2, 0)
        assert _read(os.path.join(out, "12", "1144", "1495.pbf")) == b"a"
        assert _read(os.path.join(out, "13", "2289", "2991.pbf")) == b"bb"


def test_a_rebuild_overwrites_and_drops_tiles_it_no_longer_has():
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "out")
        first = os.path.join(tmp, "a.mbtiles")
        second = os.path.join(tmp, "b.mbtiles")
        _mbtiles(first, {(12, 1, 1): b"old", (12, 2, 2): b"gone", (13, 5, 5): b"gone"})
        _mbtiles(second, {(12, 1, 1): b"new"})
        vector.explode_mbtiles(first, out, threads=1)
        written, stale = vector.explode_mbtiles(second, out, threads=1)
        assert (written, stale) == (1, 2)
        assert _read(os.path.join(out, "12", "1", "1.pbf")) == b"new"
        assert not os.path.exists(os.path.join(out, "12", "2"))
        assert not os.path.exists(os.path.join(out, "13"))


def test_files_that_are_not_tiles_are_left_alone():
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "out")
        mb = os.path.join(tmp, "t.mbtiles")
        _mbtiles(mb, {(12, 1, 1): b"x"})
        os.makedirs(os.path.join(out, "12", "9"))
        with open(os.path.join(out, "12", "9", "README"), "w") as f:
            f.write("mine")
        vector.explode_mbtiles(mb, out, threads=1)
        assert os.path.exists(os.path.join(out, "12", "9", "README"))


def test_metadata_json_follows_tile_join_key_order():
    with tempfile.TemporaryDirectory() as tmp:
        mb = os.path.join(tmp, "t.mbtiles")
        out = os.path.join(tmp, "out")
        _mbtiles(mb, {(12, 1, 1): b"x"},
                 metadata=(("format", "pbf"), ("strategies", "[]"), ("name", "Ünï")))
        vector.explode_mbtiles(mb, out, threads=1)
        with open(os.path.join(out, "metadata.json"), encoding="utf-8") as f:
            text = f.read()
        assert json.loads(text) == {"name": "Ünï", "strategies": "[]", "format": "pbf"}
        assert text.splitlines()[1].startswith('"name"')
