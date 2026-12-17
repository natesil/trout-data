# trout-data

Snapshots of Connecticut DEEP's trout stocking layers, saved each time DEEP updates them. DEEP's stocking map
shows only the most recent stocking date per site, so keeping a dated copy of every update builds up a history.

- `data/raw/YYYY-MM-DD/`: one pull per day DEEP edited the data (`streams.json`, `lakes.json`, `manifest.json`).
  The files are the ArcGIS query responses, unmodified apart from formatting. Geometry is not stored;
  sites can be joined to DEEP's current shapes on `STOCK_NO`. Each manifest records DEEP's
  `data_last_edit` time per layer. If DEEP edits twice in one day, the later pull replaces that day's folder.
  No folder for a day means DEEP made no edits that day.
- `scripts/ingest.py`: checks each layer's edit time and pulls only if it changed since the last snapshot
  (standard library only). Run it with `python scripts/ingest.py`; add `--force` to pull regardless,
  or `--include-geometry` to also store shapes (WGS84, about 15x larger).
- `data/reports/YYYY-MM-DD/`: DEEP's season stocking report (`report.pdf`, byte for byte, plus `manifest.json`),
  saved whenever its contents change. DEEP overwrites this PDF in place, so this archive is the only record of
  earlier versions. It lists every stocking date of the season, including ones the map layers have not caught up on.
- `scripts/ingest_report.py`: downloads the report and saves it if its SHA-256 differs from the newest saved copy.
- `.github/workflows/ingest.yml`: runs both scripts hourly at :23 and commits anything new.

Source: [Connecticut DEEP Inland Fisheries](https://experience.arcgis.com/experience/6c0723c5e1174e0c85197d0caee20bc7).
This is an unofficial project, not affiliated with CT DEEP. Check stocking information with DEEP before relying on it.
