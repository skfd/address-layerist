"""Tests for the source-snapshot date the site quotes.

The date has to come from the file that was actually slimmed. The input lives
in the vault directory, outside the city repo, so a repo-local data/ holding
older dumps must not be able to date the page.
"""

import json
import os
import tempfile
from types import SimpleNamespace

from addresslayerist.site import _data_date
from addresslayerist.slim import _source_date, slim


def _cfg(tmp, slug="oakville"):
    return SimpleNamespace(slug=slug, data_dir=tmp)


def test_source_date_reads_the_input_filename():
    assert _source_date(r"C:\vault\oakville-2026-08-12.geojson") == "2026-08-12"
    assert _source_date("/vault/oakville-2026-08-12.geojson") == "2026-08-12"


def test_source_date_of_an_undated_input_is_empty():
    assert _source_date("/tmp/export.geojson") == ""


def test_slim_records_the_input_date_in_meta():
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "oakville-2026-08-12.geojson")
        with open(src, "w", encoding="utf-8") as f:
            json.dump({"type": "FeatureCollection", "features": [{
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-79.7, 43.4]},
                "properties": {"STREET_NUM": "335"},
            }]}, f)
        cfg = SimpleNamespace(
            fields={"number": "STREET_NUM"}, mvt_extra={}, expected_min=0,
            data_dir=tmp,
            slim_path=os.path.join(tmp, "out.geojsonl"),
            meta_path=os.path.join(tmp, "meta.json"),
        )
        slim(cfg, src)
        with open(cfg.meta_path, encoding="utf-8") as f:
            assert json.load(f)["data_date"] == "2026-08-12"


def test_meta_date_wins_over_stale_dumps_left_in_the_city_repo():
    with tempfile.TemporaryDirectory() as tmp:
        open(os.path.join(tmp, "oakville-2026-06-24.geojson"), "w").close()
        assert _data_date(_cfg(tmp), {"data_date": "2026-08-12"},
                          "2026-08-13") == "2026-08-12"


def test_directory_scan_is_the_fallback_for_meta_without_a_date():
    with tempfile.TemporaryDirectory() as tmp:
        open(os.path.join(tmp, "oakville-2026-06-24.geojson"), "w").close()
        assert _data_date(_cfg(tmp), {}, "2026-08-13") == "2026-06-24"


def test_build_date_is_the_last_resort():
    with tempfile.TemporaryDirectory() as tmp:
        assert _data_date(_cfg(tmp), {}, "2026-08-13") == "2026-08-13"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("All data-date tests passed.")
