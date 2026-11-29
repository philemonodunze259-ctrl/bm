# BibleMessage

Good tidings, gathered daily. A plain-text, black-and-white aggregator of Bible and Christian news. One category, no images, no accounts, no tracking.

## How it works

1. `feeds.json` lists the publishers (name, RSS url, optional `keywords` filter).
2. `scripts/fetch_news.py` reads them once a day (06:17 UTC, change the `cron` line to move it) (via `.github/workflows/news.yml`), removes duplicates, keeps only the newest 26 stories, and writes `news.json` and `feeds/bible.xml`.
3. `index.html` (HTML, CSS, JavaScript and the About page, all in one file) displays `news.json` as a time-stamped text ledger.

## Go live

1. Push this folder to a GitHub repository and turn on GitHub Pages (Settings, Pages, deploy from the main branch).
2. Open Actions, choose **Update news**, press **Run workflow**. Headlines appear about a minute later, then refresh daily.
3. Open the workflow log once. Any line starting with `WARN:` is a feed that failed. Fix its url in `feeds.json` or set `"enabled": false`.

## Daily digest (Cloudflare AI)

Each run takes the five newest stories, asks Cloudflare Workers AI for a short summary and a common theme, and has it pick one King James Bible reference that fits. The verse text itself is then fetched from bible-api.com, so the AI never writes the quotation. The result is stored under `"digest"` in `news.json` and shown at the top of the page.

Setup (free tier is enough):
1. In the Cloudflare dashboard open Workers AI, choose **Use REST API**, and create a Workers AI API token. Note your Account ID.
2. In GitHub: Settings, Secrets and variables, Actions, add `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`.
3. Run **Update news** once. The digest is only rebuilt when the five newest stories change.

Optional environment variables: `CF_AI_MODEL` (comma-separated model ids tried in order; check Cloudflare's model catalog, since models are retired over time) and `AI_ITEMS` (stories to summarise, minimum 5). Without the secrets the site works as before and simply shows no digest.

## Add a source

```json
{"name": "Example Ministry", "url": "https://example.com/feed/", "enabled": true}
```

For general religion publishers, add `"keywords": ["bible", "church", "christian"]` so only matching stories are kept.

## Run the collector locally

```bash
pip install feedparser
python scripts/fetch_news.py
python -m http.server 8000
```

## Branding

The logo is the BibleMessage wordmark with its paper plane, drawn as clean vector paths (traced from the master artwork).

| File | Use |
| --- | --- |
| `logo.svg` | Black logo, transparent background (light backgrounds) |
| `logo-white.svg` | White logo, transparent background (dark backgrounds) |
| `plane.svg` | The paper plane alone |
| `favicon.svg` | Plane on a black rounded square (browser tab) |
| `icons/` | PNG app icons: 32, 180 (Apple), 192, 512, 512 maskable |
| `biblemessage-social.png` | 1200x630 share image (white logo on black) |

Colors: pure black `#000`, white `#fff`, greys `#595959` / `#a8a8a8` for secondary text. Wordmark in the page header uses `currentColor`, so it flips automatically in dark mode. The paper plane marks stories sent in the last three hours. Body type is Archivo (Google Fonts), with Helvetica/Arial fallbacks. Keep clear space around the logo equal to the height of the letter "B", and do not stretch, recolor or add effects.

Headlines and excerpts belong to their publishers. Every story links to the original article.
