# trout-data

Daily snapshots of Connecticut DEEP's trout stocking layers. DEEP only publishes the most recent
stocking date per site, so keeping a dated copy each day is what makes a stocking history possible.

- `data/raw/YYYY-MM-DD/`: one pull per day (`streams.json`, `lakes.json`, `manifest.json`).
  The files are the ArcGIS query responses, unmodified apart from formatting. Geometry is not stored;
  sites can be joined to DEEP's current shapes on `STOCK_NO`.
- `scripts/ingest.py`: does the pull (standard library only). Run it with `python scripts/ingest.py`;
  add `--include-geometry` to also store shapes (WGS84, about 15x larger).
- `.github/workflows/ingest.yml`: runs the script daily at 23:00 UTC and commits the result.

Source: [Connecticut DEEP Inland Fisheries](https://experience.arcgis.com/experience/6c0723c5e1174e0c85197d0caee20bc7).
This is an unofficial project, not affiliated with CT DEEP. Check stocking information with DEEP before relying on it.
