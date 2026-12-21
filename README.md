# SlateOS Status

The page at https://status.slateinside.com.

`check.py` checks every SlateOS service; GitHub Actions runs it every 5 minutes
(`.github/workflows/check.yml`) and commits the results to `data/status.json`,
which `index.html` reads. It runs on GitHub, so it keeps working when SlateOS's
own servers are down.

To add a service, add a line to `SERVICES` in `check.py`.
