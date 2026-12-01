"""Pull CT DEEP trout stocking layers and save them as a dated raw snapshot.

Writes data/raw/YYYY-MM-DD/{streams,lakes}.json plus manifest.json. The date is
the America/New_York calendar date of the pull. Re-running on the same day
replaces that day's folder, so the job is idempotent per day.

Pulls only when DEEP has edited the data. Each layer's metadata reports
editingInfo.dataLastEditDate; if every layer's value matches the newest
manifest, the run exits without pulling. --force pulls regardless.

A pull is validated before anything is written: if a layer returns zero
features or fewer than the service's own count, or DEEP edits a layer while it
is being pulled, the run fails and the existing data is left untouched.

Standard library only, so the GitHub Action needs no install step.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = "https://services1.arcgis.com/FjPcSmEFuDYlIdKC/arcgis/rest/services"
LAYERS = {
    "streams": f"{BASE}/Connecticut_Stocked_Streams/FeatureServer/0",
    "lakes": f"{BASE}/Connecticut_Stocked_Lakes/FeatureServer/0",
}
PAGE_SIZE = 1000
USER_AGENT = "trout-data-ingest/1.0"
ROOT = Path(__file__).resolve().parent.parent


def get_json(url: str, params: dict, attempts: int = 4) -> dict:
    full = f"{url}?{urllib.parse.urlencode(params)}"
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.load(resp)
            # ArcGIS reports errors with HTTP 200 and an "error" key.
            if "error" in body:
                raise RuntimeError(f"ArcGIS error: {body['error']}")
            return body
        except Exception as exc:
            if attempt == attempts:
                raise
            wait = 2**attempt
            print(f"  attempt {attempt} failed ({exc}); retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise AssertionError("unreachable")


def pull_layer(url: str, include_geometry: bool = False) -> dict:
    expected = get_json(f"{url}/query", {"where": "1=1", "returnCountOnly": "true", "f": "json"})["count"]

    features: list[dict] = []
    first_page: dict | None = None
    offset = 0
    while True:
        page = get_json(
            f"{url}/query",
            {
                "where": "1=1",
                "outFields": "*",
                # Geometry is ~95% of the payload and rarely changes, so it is off by default;
                # attributes can be joined to shapes on STOCK_NO later.
                "returnGeometry": "true" if include_geometry else "false",
                **({"outSR": "4326"} if include_geometry else {}),
                "orderByFields": "OBJECTID",
                "resultOffset": offset,
                "resultRecordCount": PAGE_SIZE,
                "f": "json",
            },
        )
        first_page = first_page or page
        features.extend(page.get("features", []))
        if not page.get("exceededTransferLimit"):
            break
        offset += PAGE_SIZE

    if not features:
        raise RuntimeError(f"{url} returned no features")
    if len(features) < expected:
        raise RuntimeError(f"{url} returned {len(features)} features, service reports {expected}")

    # Keep the response envelope (fields, geometryType, spatialReference) with all pages merged.
    result = {k: v for k, v in first_page.items() if k not in ("features", "exceededTransferLimit")}
    result["features"] = features
    return result


def last_edits() -> dict[str, str]:
    """When DEEP last changed each layer's data, as UTC ISO timestamps."""
    edits = {}
    for name, url in LAYERS.items():
        ms = get_json(url, {"f": "json"}).get("editingInfo", {}).get("dataLastEditDate")
        if not ms:
            raise RuntimeError(f"{url} metadata has no editingInfo.dataLastEditDate")
        edits[name] = datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds")
    return edits


def previous_edits(out: Path) -> dict[str, str]:
    """Edit timestamps recorded by the newest snapshot ({} if none recorded them)."""
    manifests = sorted(out.glob("*/manifest.json"))
    if not manifests:
        return {}
    layers = json.loads(manifests[-1].read_text(encoding="utf-8")).get("layers", {})
    return {name: info["data_last_edit"] for name, info in layers.items() if "data_last_edit" in info}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "raw", help="raw snapshot root")
    parser.add_argument(
        "--include-geometry",
        action="store_true",
        help="also store feature shapes (WGS84); about 15x larger per pull",
    )
    parser.add_argument("--force", action="store_true", help="pull even if DEEP has not edited the data")
    args = parser.parse_args()

    edits = last_edits()
    print("DEEP last edited: " + ", ".join(f"{n} {t}" for n, t in edits.items()))
    if not args.force and edits == previous_edits(args.out):
        print("No edits since the last snapshot; nothing to pull.")
        return 0

    fetched_at = datetime.now(timezone.utc)
    day = fetched_at.astimezone(ZoneInfo("America/New_York")).date().isoformat()

    manifest = {
        "date": day,
        "fetched_at": fetched_at.isoformat(timespec="seconds"),
        "geometry": args.include_geometry,
        "layers": {},
    }
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        for name, url in LAYERS.items():
            print(f"pulling {name}…")
            data = pull_layer(url, include_geometry=args.include_geometry)
            # Pretty-printed with stable key order so git stores small deltas between days.
            text = json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
            (staging / f"{name}.json").write_text(text, encoding="utf-8")
            manifest["layers"][name] = {
                "source": url,
                "data_last_edit": edits[name],
                "features": len(data["features"]),
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            }
            print(f"  {len(data['features'])} features")

        # DEEP replaces whole layers when it publishes. If that happened mid-pull,
        # the rows may mix old and new data, so keep nothing and let the next run retry.
        if last_edits() != edits:
            raise RuntimeError("DEEP edited a layer during the pull; not saving a possibly mixed snapshot")
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")

        # Only replace the day's folder once every layer pulled and validated.
        target = args.out / day
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staging, target)

    print(f"wrote {target.relative_to(ROOT) if target.is_relative_to(ROOT) else target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
