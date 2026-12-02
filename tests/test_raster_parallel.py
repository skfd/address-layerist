"""Tests for parallel tile rendering (see raster._render_columns).

The pool is only worth having if it is invisible in the output: the published
tiles must be the same bytes whether one process drew them or twenty.  These
render one synthetic neighbourhood both ways and compare every file.
"""

import os
import random
import tempfile

from PIL import ImageFont

from addresslayerist import raster
from addresslayerist.config import ENGINE_ASSETS_DIR, Config
from addresslayerist.tilemath import TILE_SIZE

_LABEL = os.path.join(ENGINE_ASSETS_DIR, "font", "DejaVuSans.ttf")
_STREET = os.path.join(ENGINE_ASSETS_DIR, "font", "DejaVuSans-Bold.ttf")


def _neighbourhood(seed=7, n=400, span=4):
    """Points scattered over ``span`` x ``span`` tiles, several streets each."""
    rnd = random.Random(seed)
    streets = ["MAPLE AVE", "OAK ST", "ELM CRES", "BIRCH RD", "PINE DR"]
    base = 1000 * TILE_SIZE
    return [(base + rnd.uniform(0, span * TILE_SIZE),
             base + rnd.uniform(0, span * TILE_SIZE),
             str(rnd.randint(1, 999)), rnd.choice(streets))
            for _ in range(n)]


def _render(out_dir, workers, monkeypatch):
    monkeypatch.setattr(raster, "POOL_MIN_TILES", 1)
    fonts = {s: ImageFont.truetype(_LABEL, s) for s in (11, 9, 8, 7)}
    street_font = ImageFont.truetype(_STREET, raster.STREET_FONT_SIZE)
    points = _neighbourhood()
    placements, _ = raster._place_labels(points, fonts)
    markers = {(1000, 1000): [(10.0, 10.0, 200.0, 10.0)]}
    return raster._render_tiles(points, placements, fonts, street_font, True,
                                markers, out_dir, workers=workers)


def _files(root):
    out = {}
    for dirpath, _dirs, names in os.walk(root):
        for name in names:
            path = os.path.join(dirpath, name)
            with open(path, "rb") as f:
                out[os.path.relpath(path, root)] = f.read()
    return out


def test_two_workers_write_the_same_bytes_as_one(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        serial = os.path.join(tmp, "serial")
        pooled = os.path.join(tmp, "pooled")
        n1 = _render(serial, 1, monkeypatch)
        n2 = _render(pooled, 2, monkeypatch)
        assert n1 == n2 > 4
        a, b = _files(serial), _files(pooled)
        assert sorted(a) == sorted(b)
        assert all(a[k] == b[k] for k in a)


def test_worker_count_defaults_to_one_fewer_than_the_cores(monkeypatch):
    monkeypatch.delenv("ADDRESSLAYERIST_WORKERS", raising=False)
    cfg = Config(slug="x", provider="y")
    assert cfg.worker_count == max(1, (os.cpu_count() or 2) - 1)
    cfg.workers = 3
    assert cfg.worker_count == 3
    monkeypatch.setenv("ADDRESSLAYERIST_WORKERS", "1")
    assert cfg.worker_count == 1


def test_the_pool_is_used_from_this_worktree():
    # A build run from a worktree imports whichever copy is first on the path;
    # the test is only meaningful if it exercises the code beside it.
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert os.path.abspath(raster.__file__).startswith(here)
