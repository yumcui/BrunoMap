# Scraper Notes

The scraper now uses Brown's LiveWhale JSON and iCal feeds as its primary source.

Known limitation: the feeds currently expose roughly five weeks of future events, and the
endpoints are undocumented. Treat feed shape and feed volume as external dependencies and
watch for sudden drops or schema changes in `scrape_runs`.
