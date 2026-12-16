#!/usr/bin/env python3
"""
Daily refresh for the MN Vapes Database.

Reads data.json, re-scrapes every store that has a supported scraper, and writes
data.json back. Designed so a broken scraper can never wipe out good data:

  * A store is only replaced when its scrape succeeds AND looks sane
    (see MIN_KEEP_RATIO). Otherwise the previous items are kept and the store's
    `last_error` is set, which the page shows as "last refresh failed".
  * Stores with no scraper are left untouched (and show as stale after 36h).

Usage:
  python3 scripts/update_data.py                 # refresh everything supported
  python3 scripts/update_data.py --only "Altitude Dispensary"
  python3 scripts/update_data.py --debug         # save raw HTML to debug/ for fixing parsers
  python3 scripts/update_data.py --dry-run       # don't write data.json

Standard library only (Python 3.9+).
"""
import argparse, json, re, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, urljoin

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data.json"
DEBUG_DIR = ROOT / "debug"
USER_AGENT = "MN-Vapes-Database/1.0 (personal price tracker; once-daily)"
DELAY_SECONDS = 2.0     # pause between stores
MIN_KEEP_RATIO = 0.4    # new scrape must have >= 40% of the previous item count
TIMEOUT = 30

# ---------------------------------------------------------------- helpers
def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode("utf-8", errors="replace")

def walk(node):
    """Yield every dict inside a JSON structure."""
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)

def first(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k]
    return None

def to_float(x):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    m = re.search(r"\d+(?:\.\d+)?", str(x).replace(",", ""))
    return float(m.group()) if m else None

# ---------------------------------------------------------------- classification
def classify(name, category_text=""):
    t = f"{name} {category_text}".lower()
    if not re.search(r"cart|vape|vaporizer|disposable|\bpod\b|\baio\b|all[- ]in[- ]one|510", t):
        return None  # not a vape
    fmt = "Disposable" if re.search(r"disposable|all[- ]in[- ]one|\baio\b|\bpod\b", t) else "510 Cartridge"
    if "live rosin" in t or "rosin" in t:
        extract = "Live Rosin"
    elif "live resin" in t:
        extract = "Live Resin"
    elif "liquid diamond" in t:
        extract = "Liquid Diamonds"
    elif "live terp" in t:
        extract = "Live Terps"
    elif "distillate" in t:
        extract = "Distillate"
    elif re.search(r"\bcbd\b|ratio|\b1:1\b", t):
        extract = "CBD / Ratio"
    else:
        extract = "Unspecified"
    strain = "Unspecified"
    for s in ("Indica", "Sativa", "Hybrid"):
        if s.lower() in t:
            strain = s
            break
    return fmt, extract, strain

def parse_size(text):
    """Return (label, grams). Matches the labels already used by the page."""
    m = re.search(r"(\d*\.?\d+)\s*(g|gram|mg)\b", text.lower())
    if not m:
        return "Unspecified", None
    v = float(m.group(1))
    grams = v / 1000 if m.group(2) == "mg" else v
    label = f"{grams:g}g"
    return label, grams

# ---------------------------------------------------------------- scraper: mncannabishub.com
def find_embedded_json(html):
    """Collect JSON blobs embedded directly or streamed by Next.js."""
    blobs = []
    for m in re.finditer(r"<script[^>]*type=[\"']application/(?:ld\+)?json[\"'][^>]*>(.*?)</script>", html, re.S | re.I):
        try:
            blobs.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            pass
    m = re.search(r"<script[^>]*id=[\"']__NEXT_DATA__[\"'][^>]*>(.*?)</script>", html, re.S)
    if m:
        try:
            blobs.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            pass
    for m in re.finditer(r"self\.__next_f\.push\((.*?)\)\s*</script>", html, re.S):
        try:
            payload = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], str):
            continue
        for row in payload[1].splitlines():
            row_match = re.match(r"^[0-9a-z]+:(.+)$", row, re.S)
            if not row_match:
                continue
            try:
                blob, _ = json.JSONDecoder().raw_decode(row_match.group(1))
            except json.JSONDecodeError:
                continue
            blobs.append(blob)
    return blobs

def debug_page(html, store):
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title_text = re.sub(r"\s+", " ", title.group(1)).strip() if title else "(missing)"
    print(f"DEBUG {store['name']}: {len(html)} bytes; title={title_text[:200]}")
    script_tags = re.findall(r"<script\b([^>]*)>", html, re.I)
    print(f"DEBUG script tags: {len(script_tags)}")
    for attrs in script_tags[:20]:
        details = []
        for attr in ("src", "type", "id"):
            match = re.search(rf"\b{attr}\s*=\s*['\"]([^'\"]*)['\"]", attrs, re.I)
            if match:
                details.append(f"{attr}={match.group(1)}")
        print("DEBUG script:", " ".join(details) or "(inline)")
    flight_payloads = []
    for match in re.finditer(r"self\.__next_f\.push\((.*?)\)\s*</script>", html, re.S):
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], str):
            continue
        flight_payloads.append(payload[1])
    print(f"DEBUG Next flight payloads: {len(flight_payloads)}")
    for flight in sorted(flight_payloads, key=len, reverse=True)[:5]:
        compact_flight = re.sub(r"\s+", " ", flight)
        print(f"DEBUG Next flight payload: {len(flight)} characters; {compact_flight[:700]}")
        for keyword in ("product", "price", "menu", "vape"):
            found = re.search(keyword, flight, re.I)
            if found:
                start = max(0, found.start() - 150)
                end = min(len(flight), found.end() + 250)
                print(f"DEBUG Next flight {keyword}: {flight[start:end]}")

def scrape_hub(store):
    """Best-effort parser for mncannabishub.com menu pages.

    Looks for product-like objects (a name plus a price) in the JSON embedded in the page.
    If the site renders its menu client-side only, this returns no items and the store is
    kept as-is with an error note. Run with --debug to save the HTML and adapt this function.
    """
    html = fetch(store["url"])
    if DEBUG_DIR.exists() or ARGS.debug:
        DEBUG_DIR.mkdir(exist_ok=True)
        (DEBUG_DIR / (re.sub(r"\W+", "_", store["name"]) + ".html")).write_text(html, encoding="utf-8")
    if ARGS.debug:
        debug_page(html, store)
    items, seen = [], set()
    for blob in find_embedded_json(html):
        for d in walk(blob):
            name = first(d, ["name", "productName", "title"])
            price = to_float(first(d, ["price", "priceRec", "recPrice", "unitPrice", "salePrice", "priceMin", "priceMax"]))
            if not isinstance(name, str) or price is None or price <= 0:
                continue
            cat = " ".join(str(first(d, [k]) or "") for k in ("category", "subcategory", "type", "productType"))
            cls = classify(name, cat)
            if not cls:
                continue
            size_src = " ".join([name, str(first(d, ["size", "weight", "amount", "unitSize", "unit"]) or "")])
            size_label, grams = parse_size(size_src)
            thc = to_float(first(d, ["thc", "thcPercent", "thcContent", "potencyThc", "thcMin", "thcMax"]))
            if thc is not None and thc <= 1:      # fraction -> percent
                thc *= 100
            if thc is not None and not (1 <= thc <= 100):
                thc = None
            url = first(d, ["url", "link", "productUrl", "sourceUrl"]) or store["url"]
            url = urljoin(store["url"], url) if isinstance(url, str) else store["url"]
            brand = first(d, ["brand", "brandName", "vendor"])
            if isinstance(brand, dict):
                brand = first(brand, ["name"])
            key = (name.strip().lower(), size_label, price)
            if key in seen:
                continue
            seen.add(key)
            items.append({
                "name": name.strip(), "brand": str(brand or "Unknown").strip(),
                "format": cls[0], "extract": cls[1], "strain": cls[2],
                "size": size_label, "grams": grams, "thc": thc, "price": price, "url": url,
            })
    return items

SCRAPERS = {"mncannabishub.com": scrape_hub}

# ---------------------------------------------------------------- merge
def item_key(v):
    return (v["dispensary"], v["name"].strip().lower(), v.get("size"), v.get("format"))

def stats_string(items):
    prices = [i["price"] for i in items]
    thcs = [i["thc"] for i in items if i.get("thc")]
    s = f"{len(items)} vapes (${min(prices):g}–${max(prices):g})"
    if thcs:
        s += f" • Avg {sum(thcs) / len(thcs):.1f}% THC"
    return s

def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    vapes, coverage = data["vapes"], data["coverage"]
    next_id = max((v["id"] for v in vapes), default=0) + 1
    ts = now_iso()
    report = {"ok": [], "failed": [], "skipped": []}

    for store in coverage:
        name = store["name"]
        if ARGS.only and name != ARGS.only:
            continue
        if "Loaded" not in store["status"]:
            continue
        host = urlparse(store["url"]).netloc.replace("www.", "")
        scraper = SCRAPERS.get(host)
        if not scraper:
            report["skipped"].append(name)
            continue

        store["last_attempt"] = ts
        old = [v for v in vapes if v["dispensary"] == name]
        try:
            new = scraper(store)
            if not new:
                raise RuntimeError("no vape items found in page (menu may be rendered client-side)")
            if len(old) >= 5 and len(new) < len(old) * MIN_KEEP_RATIO:
                raise RuntimeError(f"suspicious result: {len(new)} items vs {len(old)} previously")
        except (urllib.error.URLError, RuntimeError, TimeoutError, ValueError) as e:
            store["last_error"] = str(e)[:200]
            report["failed"].append(f"{name}: {e}")
            time.sleep(DELAY_SECONDS)
            continue

        old_ids = {item_key(v): v["id"] for v in old}
        replacement = []
        for it in new:
            rec = {**it, "dispensary": name, "city": store["city"], "distance": store["distance"], "last_seen": ts}
            k = item_key(rec)
            if k in old_ids:
                rec["id"] = old_ids[k]
            else:
                rec["id"] = next_id
                next_id += 1
            replacement.append(rec)
        vapes = [v for v in vapes if v["dispensary"] != name] + replacement
        store["stats"] = stats_string(replacement)
        store["last_updated"] = ts
        store["last_error"] = None
        report["ok"].append(f"{name}: {len(old)} -> {len(replacement)}")
        time.sleep(DELAY_SECONDS)

    vapes.sort(key=lambda v: (v["distance"], v["dispensary"], v["id"]))
    data["vapes"], data["coverage"] = vapes, coverage
    # generated_at only advances if at least one store actually refreshed,
    # so the page's staleness warning is honest.
    if report["ok"]:
        data["meta"]["generated_at"] = ts
        data["meta"]["note"] = f"{len(report['ok'])} menus refreshed, {len(report['failed'])} failed, {len(report['skipped'])} without a scraper"
    data["meta"]["last_run"] = ts

    print(f"OK {len(report['ok'])} | FAILED {len(report['failed'])} | NO SCRAPER {len(report['skipped'])}")
    for line in report["failed"][:25]:
        print("  FAILED", line)
    if not ARGS.dry_run:
        DATA.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    # Exit non-zero only if nothing worked, so the GitHub Action turns red when the scraper is fully broken.
    return 0 if report["ok"] or ARGS.only else 1

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--only")
    p.add_argument("--debug", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    ARGS = p.parse_args()
    sys.exit(main())
