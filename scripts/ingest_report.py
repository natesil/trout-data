"""Save DEEP's current stocking report PDF when its contents change.

DEEP overwrites one PDF in place all season, so a copy not saved on the day is
gone. This keeps every distinct version under data/reports/YYYY-MM-DD/
(report.pdf plus manifest.json). The date is the America/New_York calendar date
of the download. If the report changes twice in one day, the later download
replaces that day's folder, matching the map snapshots in data/raw/.

A download is saved only if it is a PDF and its SHA-256 differs from the newest
saved copy. The file is stored byte for byte; nothing is parsed here.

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
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

URL = "https://portal.ct.gov/-/media/deep/fishing/weekly_reports/currentstockingreport.pdf"
USER_AGENT = "trout-data-ingest/1.0"
MIN_BYTES = 10_000  # the report has been 400–650 KB; anything tiny is an error page
ROOT = Path(__file__).resolve().parent.parent


def download(url: str, attempts: int = 4) -> tuple[bytes, dict[str, str]]:
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read()
                headers = {k.lower(): v for k, v in resp.headers.items()}
            # The CMS answers missing files with an HTML page and HTTP 200, so check the bytes.
            if not body.startswith(b"%PDF-"):
                raise RuntimeError(f"not a PDF (content-type {headers.get('content-type')!r})")
            if len(body) < MIN_BYTES:
                raise RuntimeError(f"PDF is only {len(body)} bytes")
            return body, headers
        except Exception as exc:
            if attempt == attempts:
                raise
            wait = 2**attempt
            print(f"  attempt {attempt} failed ({exc}); retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise AssertionError("unreachable")


def previous_sha(out: Path) -> str | None:
    manifests = sorted(out.glob("*/manifest.json"))
    if not manifests:
        return None
    return json.loads(manifests[-1].read_text(encoding="utf-8"))["sha256"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "reports", help="report archive root")
    args = parser.parse_args()

    body, headers = download(URL)
    sha = hashlib.sha256(body).hexdigest()
    print(f"report: {len(body)} bytes, Last-Modified {headers.get('last-modified')}, sha256 {sha[:12]}")
    if sha == previous_sha(args.out):
        print("Report unchanged since the last saved copy; nothing to save.")
        return 0

    fetched_at = datetime.now(timezone.utc)
    day = fetched_at.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    manifest = {
        "date": day,
        "fetched_at": fetched_at.isoformat(timespec="seconds"),
        "source": URL,
        "last_modified": headers.get("last-modified"),
        "bytes": len(body),
        "sha256": sha,
    }
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        (staging / "report.pdf").write_bytes(body)
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
        target = args.out / day
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staging, target)

    print(f"wrote {target.relative_to(ROOT) if target.is_relative_to(ROOT) else target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
