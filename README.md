# MN Vapes Database — daily-updating version

Files
- `index.html`  the page (loads `data.json` on open; "Refresh Listings" re-fetches it)
- `data.json`   all products + dispensary coverage + freshness timestamps
- `scripts/update_data.py`  the scraper that rewrites `data.json`
- `.github/workflows/daily-update.yml`  runs the scraper every day at 11:00 UTC

Setup (about 5 minutes)
1. Create a GitHub repo and upload everything in this folder (keep the folder structure).
2. Settings → Pages → Deploy from branch → `main` / root. Your page is then at `https://<you>.github.io/<repo>/`.
3. Actions tab → "Daily menu update" → Run workflow, to test it once by hand. Optionally enter an exact store name for a dry-run, or enable debug to print page diagnostics and save the raw HTML.
4. If it reports failures, run locally with `python3 scripts/update_data.py --debug --only "Store Name"`,
   open the saved file in `debug/`, and adjust `scrape_hub()` to match how the site embeds its menu.

What to expect
- Only mncannabishub.com menus have a scraper (109 of 119 live menus). The other ten (Green Goods, RISE, MN Roots) keep their
  Dec 13 data and are labeled as older on the Coverage tab. Each additional platform is one small function added to `SCRAPERS`.
- A store is only overwritten if its scrape succeeds and returns at least 40% of its previous item count. Otherwise the old data stays
  and the store is flagged "last refresh failed".
- The page shows "Data as of …", an amber banner when some menus failed, and a red banner when nothing has updated for 36+ hours.
- The "Not Yet Open" / "No Connected Menu" stores are not re-checked; new openings still need a manual edit of `data.json`.
- Check each site's terms of use before scraping. The script is once-daily with a 2-second delay and an identifying User-Agent.
- GitHub may pause scheduled workflows in repos with no activity for ~60 days; the red banner will tell you if that happens.
