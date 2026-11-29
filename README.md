# BibleMessage

Good tidings, gathered daily. One plain page of Scripture: three Bible verses a day, chosen by theme and by the church calendar. No images, no accounts, no tracking.

## How it works

1. `scripts/post_verse.py` runs every hour (`.github/workflows/scripture.yml`). It checks which daily posting slots have come due and not been posted yet, picks a verse for each, fetches the text from [bible-api.com](https://bible-api.com), and writes `scripture.json`, `scripture-history.json`, `verse-cache.json` and `feeds/scripture.xml`.
2. `index.html` displays `scripture.json`. It also holds the display limits (`MAX_POSTS`, `MAX_AGE_DAYS`) at the top of its script.

## Go live

1. Push this folder to a GitHub repository and turn on GitHub Pages (Settings, Pages, deploy from the main branch).
2. In Settings, Actions, General, Workflow permissions, choose **Read and write permissions**.
3. Open Actions, choose **Post scripture**, press **Run workflow**. The first run posts the last two days of slots so the page is not empty. Verses appear about a minute later, then arrive on schedule.
4. Optional but recommended: run **Post scripture** once with **verify** ticked. It checks every verse in `verses.json` against the API (about 12 minutes) and lists any that fail.

## How verses are chosen

All choices are deterministic, so a re-run gives the same answer.

- **Slots** (`scripture-config.json`): 06:00, 12:00 and 18:00 UTC. Add, remove or move slots there. Each slot has a role: `morning`, `midday` or `evening`.
- **Season**: Advent, Christmas (to Jan 6), Lent, Holy Week and Easter (to Pentecost) have their own pools. The first slot of the day uses the season pool. On Christmas Day, Good Friday and Easter Sunday, every slot does. Set `"seasons_enabled": false` to turn this off.
- **Theme**: the morning slot follows the weekday (`weekday_themes`), midday rotates through `midday_themes`, evening rotates through `evening_themes`.
- **No early repeats**: verses used in the last `min_gap_days` are skipped, never-used verses come first, and the same Bible book is avoided back to back (`avoid_same_book_last`). When a theme is used up, the least recently used verses return first.
- **Failures**: if a verse cannot be fetched, the next candidate is tried. If all fail, the slot stays due and the next hourly run retries.

## Edit the verses

`verses.json` has two groups: `themes` and `seasons`. Each is a list of references.

```json
{"themes": {"hope": ["Romans 8:28", "Psalm 42:11"]}}
```

Use the format `Book Chapter:Verse` or `Book Chapter:Verse-Verse`, for example `1 John 4:8` or `Psalm 23:1-3`. Keep ranges short. A new theme must also be listed in `scripture-config.json` to be used. More verses means longer before anything repeats: the starter pool has about 290 verses, which at three a day is a few months.

## Translation

`scripture-config.json` sets `translation` (default `kjv`) and `translation_label` (shown on the page). bible-api.com serves public-domain and freely licensed translations only, so NIV and ESV are not available. Rate limit: 15 requests per 30 seconds; the script paces itself and caches every verse it fetches.

## Run it locally

```bash
python scripts/post_verse.py --dry-run                         # show what would post
python scripts/post_verse.py --now 2026-12-25T07:00:00Z --dry-run   # pretend it is Christmas morning
python -m http.server 8000
```

No packages to install: the script uses only the Python standard library.

## Branding

| File | Use |
| --- | --- |
| `logo.svg` | Black logo, transparent background (light backgrounds) |
| `logo-white.svg` | White logo, transparent background (dark backgrounds) |
| `plane.svg` | The paper plane alone |
| `favicon.svg` | Plane on a black rounded square (browser tab) |
| `icons/` | PNG app icons: 32, 180 (Apple), 192, 512, 512 maskable |
| `biblemessage-social.png` | 1200x630 share image (white logo on black) |

Colors: pure black `#000`, white `#fff`, greys `#595959` / `#a8a8a8` for secondary text. The paper plane marks verses sent in the last three hours. Body type is Archivo (Google Fonts), with Helvetica/Arial fallbacks.

Scripture is quoted from the King James Version, public domain in the United States.
