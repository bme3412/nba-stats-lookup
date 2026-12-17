"""Download bulk play-by-play from github.com/shufinskiy/nba_data, once.

Files are kept exactly as published, compressed:
data/raw/<source>/<season>/<source>[_po]_<startyear>.tar.xz (one CSV inside). Readers use
`open_csv`, which streams the CSV out of the archive. Existing files are never re-downloaded
or modified.

Usage: uv run python -m src.etl.download [--sources cdnnba pbpstats] [--seasons 2021-22 ...]
"""
from __future__ import annotations

import argparse
import io
import tarfile
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
URL = "https://github.com/shufinskiy/nba_data/raw/main/datasets/{name}.tar.xz"

# Seasons read from the cdn.nba.com format (nba_data cdnnba starts at 2020-21).
CDN_SEASONS = ["2020-21", "2021-22", "2022-23", "2023-24", "2024-25", "2025-26"]
PAST_SEASONS = CDN_SEASONS  # kept for older callers
# pbpstats stops at 2024-25 in nba_data.
# 1996-97 (the start of NBA play-by-play) to 2025-26.
V3_SEASONS = [f"{y}-{str(y + 1)[2:]}" for y in range(1996, 2026)]
# Seasons before the cdn format: play-by-play from nbastatsv3, shot zones from shotdetail.
HIST_SEASONS = [s for s in V3_SEASONS if s < CDN_SEASONS[0]]
AVAILABLE = {
    "cdnnba": CDN_SEASONS,
    "pbpstats": ["2021-22", "2022-23", "2023-24", "2024-25"],
    "shotdetail": V3_SEASONS,
    # stats.nba.com PlayByPlayV3: the only nba_data source back to 1996-97; read through
    # src/etl/v3_adapter.py
    "nbastatsv3": V3_SEASONS,
}


def start_year(season: str) -> int:
    return int(season[:4])


def archive_path(source: str, season: str, playoffs: bool) -> Path:
    name = f"{source}_{'po_' if playoffs else ''}{start_year(season)}"
    return RAW / source / season / f"{name}.tar.xz"


def open_csv(source: str, season: str, playoffs: bool):
    """Binary file object for the CSV inside a raw archive, or None if not downloaded."""
    path = archive_path(source, season, playoffs)
    if not path.exists():
        return None
    with tarfile.open(path, mode="r:xz") as tf:
        member = next(m for m in tf.getmembers() if m.name.endswith(".csv"))
        return io.BytesIO(tf.extractfile(member).read())


def fetch(source: str, season: str, playoffs: bool, retries: int = 4) -> Path:
    out = archive_path(source, season, playoffs)
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    url = URL.format(name=out.name.removesuffix(".tar.xz"))
    for attempt in range(retries):
        try:
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            break
        except requests.RequestException as e:
            if attempt == retries - 1:
                raise
            wait = 2 ** (attempt + 1)
            print(f"  retry {out.name} in {wait}s ({e})")
            time.sleep(wait)
    with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:xz") as tf:  # check it opens
        assert any(m.name.endswith(".csv") for m in tf.getmembers()), "no CSV in archive"
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(r.content)
    tmp.rename(out)
    # Earlier layout kept the extracted CSV; the archive replaces it.
    old_csv = out.parent / out.name.replace(".tar.xz", ".csv")
    if old_csv.exists():
        old_csv.unlink()
    print(f"  {out.name}: {len(r.content) / 1e6:.1f} MB")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", nargs="*", default=list(AVAILABLE))
    ap.add_argument("--seasons", nargs="*", default=V3_SEASONS)
    a = ap.parse_args()
    for src in a.sources:
        for season in a.seasons:
            if season not in AVAILABLE[src]:
                continue
            for po in (False, True):
                fetch(src, season, po)
                time.sleep(1)


if __name__ == "__main__":
    main()
