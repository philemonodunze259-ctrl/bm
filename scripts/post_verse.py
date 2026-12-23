#!/usr/bin/env python3
"""BibleMessage scripture poster.

Run by GitHub Actions every hour. Each run checks which posting slots
(see scripture-config.json) have come due and have not been posted yet, picks a
verse for each one, fetches the text from bible-api.com, and writes:

  scripture.json          what the website reads (newest first)
  scripture-history.json  compact log of every verse ever posted (drives no-repeat)
  scripture-state.json    where each reading track will continue from
  verse-cache.json        verse text already fetched, so repeats never hit the API
  images/, image-cache.json   a free photo for each post (see scripts/verse_images.py)
  chapter-cache.json      the chapters the reading tracks are currently in
  feeds/scripture.xml     RSS feed people can subscribe to

Two kinds of post alternate through the day:
  * Curated verses: themed and seasonal, drawn from verses.json (see below).
  * Readings: the next few verses in order, walking through the WHOLE Bible in five
    tracks (Gospels, Wisdom & Poetry, Law & History, Prophets, Acts & Epistles).
    Each track remembers where it stopped (scripture-state.json), so every book
    gets covered over time. Slots listed in `canon.hours` are readings.

How a curated verse is chosen (all deterministic, so a re-run gives the same answer):
  1. Season: Advent, Christmas, Lent, Holy Week and Easter have their own pools.
     The `season_hours` slots use the season pool; on peak days (Christmas Day,
     Good Friday, Easter Sunday) the `peak_season_hours` slots do.
  2. Otherwise the slot role picks a theme: morning follows the weekday, evening
     alternates peace, comfort, gratitude and hope, and every other hour steps
     through all the themes in turn.
  3. Inside the theme, verses used in the last `min_gap_days` are skipped, never-used
     verses come first, and the same Bible book is not repeated back to back.
  4. If a fetch fails, the next candidate is tried. If all fail, the slot stays
     due and the next hourly run tries again.

Usage:
  python scripts/post_verse.py                run normally
  python scripts/post_verse.py --verify       fetch every verse in verses.json and report problems
  python scripts/post_verse.py --dry-run      show what would be posted, write nothing
  python scripts/post_verse.py --now 2026-12-25T07:00:00Z   pretend it is this time
"""
import argparse, hashlib, html, json, os, re, sys, time
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "BibleMessage/2.0 (+scripture poster; respectful polling)"
API = "https://bible-api.com/"
MAX_HISTORY = 5000

_last_request = [0.0]

# Every book in canonical order, with its number of chapters (66 books, 1189 chapters).
CHAPTERS = {
    "Genesis": 50, "Exodus": 40, "Leviticus": 27, "Numbers": 36, "Deuteronomy": 34, "Joshua": 24,
    "Judges": 21, "Ruth": 4, "1 Samuel": 31, "2 Samuel": 24, "1 Kings": 22, "2 Kings": 25,
    "1 Chronicles": 29, "2 Chronicles": 36, "Ezra": 10, "Nehemiah": 13, "Esther": 10, "Job": 42,
    "Psalm": 150, "Proverbs": 31, "Ecclesiastes": 12, "Song of Solomon": 8, "Isaiah": 66,
    "Jeremiah": 52, "Lamentations": 5, "Ezekiel": 48, "Daniel": 12, "Hosea": 14, "Joel": 3,
    "Amos": 9, "Obadiah": 1, "Jonah": 4, "Micah": 7, "Nahum": 3, "Habakkuk": 3, "Zephaniah": 3,
    "Haggai": 2, "Zechariah": 14, "Malachi": 4, "Matthew": 28, "Mark": 16, "Luke": 24, "John": 21,
    "Acts": 28, "Romans": 16, "1 Corinthians": 16, "2 Corinthians": 13, "Galatians": 6,
    "Ephesians": 6, "Philippians": 4, "Colossians": 4, "1 Thessalonians": 5, "2 Thessalonians": 3,
    "1 Timothy": 6, "2 Timothy": 4, "Titus": 3, "Philemon": 1, "Hebrews": 13, "James": 5,
    "1 Peter": 5, "2 Peter": 3, "1 John": 5, "2 John": 1, "3 John": 1, "Jude": 1, "Revelation": 22,
}


# ---------------------------------------------------------------- helpers
def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path, data, indent=1):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")


def parse_time(text):
    text = text.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso_z(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def book_of(ref):
    """'1 John 4:8' -> '1 john'; 'Psalm 23:1-3' -> 'psalm'."""
    return re.sub(r"\s+\d+:.*$", "", ref.strip()).lower()


def pick_index(seed, size):
    return int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16) % size


# ---------------------------------------------------------------- church calendar
def easter(year):
    """Western (Gregorian) Easter Sunday."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def season_for(d):
    """Return (season_name, is_peak_day) or (None, False)."""
    if d >= date(d.year, 12, 25) or d <= date(d.year, 1, 6):
        return "christmas", d == date(d.year, 12, 25)
    dec24 = date(d.year, 12, 24)
    advent4 = dec24 - timedelta(days=(dec24.weekday() + 1) % 7)   # Sunday on or before Dec 24
    if advent4 - timedelta(days=21) <= d <= dec24:
        return "advent", False
    e = easter(d.year)
    if e - timedelta(days=7) <= d <= e - timedelta(days=1):
        return "holyweek", d == e - timedelta(days=2)             # Good Friday
    if e - timedelta(days=46) <= d <= e - timedelta(days=8):      # Ash Wednesday to Palm Saturday
        return "lent", False
    if e <= d <= e + timedelta(days=49):                          # Easter Day to Pentecost
        return "easter", d == e
    return None, False


# ---------------------------------------------------------------- theme rules
def morning_theme(cfg, d):
    options = cfg["weekday_themes"][str(d.weekday())]
    return options[(d.toordinal() // 7) % len(options)]


def midday_theme(cfg, d):
    options = cfg["midday_themes"]
    start, today = d.toordinal() % len(options), morning_theme(cfg, d)
    for step in range(len(options)):
        choice = options[(start + step) % len(options)]
        if choice != today:
            return choice
    return options[start]


def evening_theme(cfg, d):
    options = cfg["evening_themes"]
    return options[d.toordinal() % len(options)]


def hourly_theme(cfg, d, hour):
    """Walk through every theme in turn, one per hour, so neighbouring posts differ."""
    options = cfg["midday_themes"]
    return options[(d.toordinal() * 24 + hour) % len(options)]


def theme_for(cfg, d, role, hour=12):
    if role == "morning":
        return morning_theme(cfg, d)
    if role == "evening":
        return evening_theme(cfg, d)
    if role == "hourly":
        return hourly_theme(cfg, d, hour)
    return midday_theme(cfg, d)


# ---------------------------------------------------------------- choosing a verse
def choose(candidates, last_used, recent_books, seed, today, min_gap_days, exclude=()):
    """Pick one reference from candidates using the no-repeat and variety rules."""
    candidates = [r for r in candidates if r not in exclude]
    if not candidates:
        return None
    fresh = [r for r in candidates
             if r not in last_used or (today - last_used[r]).days >= min_gap_days]
    if fresh:
        pool = fresh
    else:                                   # everything used recently: reuse the least recent third
        ranked = sorted(candidates, key=lambda r: (last_used[r], r))
        pool = ranked[:max(1, len(ranked) // 3)]
    varied = [r for r in pool if book_of(r) not in recent_books] or pool
    never = [r for r in varied if r not in last_used]
    final = sorted(never or varied)
    return final[pick_index(seed, len(final))]


# ---------------------------------------------------------------- bible-api.com
def http_json(url, pause=2.5, timeout=25):
    """GET a JSON document, paced under the API rate limit (15 requests per 30 seconds)."""
    label = url.split("bible-api.com/")[-1][:60]
    for attempt in range(3):
        wait = pause - (time.time() - _last_request[0])
        if wait > 0:
            time.sleep(wait)
        _last_request[0] = time.time()
        try:
            req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            if err.code == 429 and attempt < 2:
                time.sleep(35)
                continue
            raise RuntimeError(f"HTTP {err.code} for {label}")
        except (URLError, TimeoutError, json.JSONDecodeError) as err:
            if attempt < 2:
                time.sleep(5)
                continue
            raise RuntimeError(f"{type(err).__name__} for {label}")
    raise RuntimeError(f"gave up on {label}")


def fetch_verse(ref, translation, pause=2.5, timeout=25):
    """Return the verse text for ref, or raise RuntimeError."""
    data = http_json(f"{API}{quote(ref, safe=':-,')}?translation={quote(translation)}", pause, timeout)
    if data.get("error"):
        raise RuntimeError(f"API error for {ref}: {data['error']}")
    text = " ".join(str(data.get("text", "")).split())
    if len(text) < 8:
        raise RuntimeError(f"empty text for {ref}")
    return text


def fetch_chapter(book, chapter, translation, pause=2.5, timeout=25):
    """Return [(verse_number, text), ...] for one whole chapter, or raise RuntimeError."""
    url = (f"{API}{quote(f'{book} {chapter}')}?translation={quote(translation)}"
           "&single_chapter_book_matching=indifferent")
    data = http_json(url, pause, timeout)
    if data.get("error"):
        raise RuntimeError(f"API error for {book} {chapter}: {data['error']}")
    out = []
    for v in data.get("verses") or []:
        try:
            num, text = int(v["verse"]), " ".join(str(v["text"]).split())
        except (KeyError, TypeError, ValueError):
            continue
        if text:
            out.append((num, text))
    if not out:
        raise RuntimeError(f"no verses returned for {book} {chapter}")
    return out


def get_text(ref, translation, cache, pause):
    key = f"{translation}|{ref}"
    if key in cache:
        return cache[key], False
    text = fetch_verse(ref, translation, pause=pause)
    cache[key] = text
    return text, True


# ---------------------------------------------------------------- readings through the whole Bible
def next_reading(track, ptr, canon, translation, chapter_cache, pause):
    """Return (reference, text, new_pointer) for the next passage in a track. Changes nothing on failure."""
    books = track["books"]
    max_verses, min_chars, max_chars = canon.get("max_verses", 5), canon.get("min_chars", 150), canon.get("max_chars", 420)
    ptr = dict(ptr)
    for _ in range(3):                                   # skip forward if the pointer is past a chapter's end
        book, chapter = books[ptr["i"]], ptr["c"]
        key = f"{translation}|{book}|{chapter}"
        if key not in chapter_cache:
            chapter_cache[key] = [list(v) for v in fetch_chapter(book, chapter, translation, pause=pause)]
        verses = [(int(n), t) for n, t in chapter_cache[key]]
        todo = [(n, t) for n, t in verses if n >= ptr["v"]]
        if todo:
            break
        ptr = {"i": ptr["i"], "c": ptr["c"] + 1, "v": 1}
        if ptr["c"] > CHAPTERS[book]:
            ptr = {"i": (ptr["i"] + 1) % len(books), "c": 1, "v": 1}
    else:
        raise RuntimeError("could not find the next verse")
    chosen, size = [], 0
    for n, t in todo:
        if chosen and (len(chosen) >= max_verses or size + len(t) > max_chars):
            break
        chosen.append((n, t))
        size += len(t) + 1
        if size >= min_chars and t.rstrip()[-1:] in ".!?\u201d\"":
            break
    first, last = chosen[0][0], chosen[-1][0]
    ref = f"{book} {chapter}:{first}" if first == last else f"{book} {chapter}:{first}-{last}"
    text = " ".join(t for _, t in chosen)
    if last < verses[-1][0]:
        new_ptr = {"i": ptr["i"], "c": chapter, "v": last + 1}
    else:
        c, i = chapter + 1, ptr["i"]
        if c > CHAPTERS[book]:
            c, i = 1, (i + 1) % len(books)
        new_ptr = {"i": i, "c": c, "v": 1}
    return ref, text, new_ptr


# ---------------------------------------------------------------- RSS
def site_url():
    # A custom domain (the CNAME file) wins over the github.io address.
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "CNAME"), encoding="utf-8") as f:
            host = f.read().strip()
        if host:
            return f"https://{host}/"
    except OSError:
        pass
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner}.github.io/{name}/"
    return "https://example.com/"


SEASON_NAMES = {"advent": "Advent", "christmas": "Christmas", "lent": "Lent", "holyweek": "Holy Week", "easter": "Easter"}


def item_label(x):
    """Human label for a post: 'Reading · Gospels', 'Advent', 'Hope' ..."""
    if x.get("label"):
        return x["label"]
    if x.get("season"):
        return SEASON_NAMES.get(x["season"], x["season"].title())
    return str(x.get("theme", "")).title()


def make_rss(items, label):
    base = site_url()
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<rss version="2.0"><channel>',
           "<title>BibleMessage</title>", f"<link>{html.escape(base)}</link>",
           f"<description>Scripture, sent daily ({html.escape(label)}).</description>"]
    for x in items[:50]:
        when = format_datetime(parse_time(x["date"]))
        out.append("<item><title>{}</title><link>{}</link><guid isPermaLink=\"false\">{}</guid>"
                   "<pubDate>{}</pubDate><category>{}</category><description>{}</description></item>".format(
                       html.escape(x["reference"] + " (" + x["translation"] + ")"), html.escape(base + "#post=" + quote(x["id"], safe="")),
                       html.escape(x["id"]), when, html.escape(item_label(x)), html.escape(x["text"])))
    out.append("</channel></rss>")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the run
def validate(cfg, pool):
    problems = []
    names = set(pool["themes"]) | set(pool["seasons"])
    used = set(cfg["midday_themes"]) | set(cfg["evening_themes"])
    for lst in cfg["weekday_themes"].values():
        used |= set(lst)
    for t in used:
        if t not in pool["themes"]:
            problems.append(f"theme '{t}' in scripture-config.json has no verses in verses.json")
    for s in ("advent", "christmas", "lent", "holyweek", "easter"):
        if s not in pool["seasons"]:
            problems.append(f"season '{s}' missing from verses.json")
    pattern = re.compile(r"^(?:[1-3] )?[A-Za-z]+(?: [A-Za-z]+){0,3} \d{1,3}:\d{1,3}(?:-\d{1,3})?(?:,\d{1,3})?$")
    for group in (pool["themes"], pool["seasons"]):
        for name, refs in group.items():
            for r in refs:
                if not pattern.match(r):
                    problems.append(f"bad reference format: '{r}' in '{name}'")
    canon = cfg.get("canon") or {}
    if canon.get("enabled"):
        seen = []
        for key in canon.get("order", []):
            track = canon.get("tracks", {}).get(key)
            if not track:
                problems.append(f"canon order lists '{key}' but it is not defined under canon.tracks")
                continue
            for b in track.get("books", []):
                seen.append(b)
                if b not in CHAPTERS:
                    problems.append(f"unknown book '{b}' in canon track '{key}'")
        if len(seen) != len(set(seen)):
            problems.append("a book appears in more than one canon track")
    return problems


def due_slots(cfg, now, have_ids, first_run):
    window = timedelta(days=cfg.get("backfill_days", 2)) if first_run else timedelta(hours=24)
    slots = sorted(cfg["slots"], key=lambda s: s["time"])
    out, day = [], (now - window).date()
    while day <= now.date():
        for index, slot in enumerate(slots):
            hh, mm = (int(p) for p in slot["time"].split(":"))
            dt = datetime(day.year, day.month, day.day, hh, mm, tzinfo=timezone.utc)
            sid = iso_z(dt)
            if now - window <= dt <= now and sid not in have_ids:
                out.append({"id": sid, "dt": dt, "role": slot.get("role", "midday"), "first": index == 0})
        day += timedelta(days=1)
    return sorted(out, key=lambda s: s["dt"])


def run(args):
    root = Path(args.out) if args.out else ROOT
    cfg = read_json(ROOT / "scripture-config.json", None)
    pool = read_json(ROOT / "verses.json", None)
    if not cfg or not pool:
        print("ERROR: scripture-config.json or verses.json is missing or invalid.")
        return 1
    problems = validate(cfg, pool)
    if problems:
        for p in problems:
            print("ERROR:", p)
        return 1

    translation, label = cfg["translation"], cfg.get("translation_label", cfg["translation"].upper())
    pause = float(cfg.get("request_pause_seconds", 2.5))
    cache = read_json(root / "verse-cache.json", {})
    cache_before = dict(cache)
    canon = cfg.get("canon") or {}
    canon_on = bool(canon.get("enabled"))
    order = canon.get("order", [])
    state = read_json(root / "scripture-state.json", {"cursor": 0, "tracks": {}})
    state.setdefault("cursor", 0)
    state.setdefault("tracks", {})
    for key in order:
        state["tracks"].setdefault(key, {"i": 0, "c": 1, "v": 1})
    state_before = json.dumps(state, sort_keys=True)
    chapter_cache = read_json(root / "chapter-cache.json", {})
    chapters_before = json.dumps(chapter_cache, sort_keys=True)

    if args.verify:
        refs = sorted({r for g in (pool["themes"], pool["seasons"]) for lst in g.values() for r in lst})
        bad = 0
        print(f"Checking {len(refs)} verses ({translation}). This takes about {int(len(refs) * pause / 60) + 1} minutes.")
        for ref in refs:
            try:
                text, _ = get_text(ref, translation, cache, pause)
                print(f"ok    {ref}: {text[:70]}")
            except RuntimeError as err:
                bad += 1
                print(f"FAIL  {err}")
        if canon_on:
            print("Checking the reading tracks (one chapter from each):")
            for key in order:
                book = canon["tracks"][key]["books"][0]
                try:
                    verses = fetch_chapter(book, 1, translation, pause=pause)
                    print(f"ok    {key}: {book} 1 has {len(verses)} verses; first: {verses[0][1][:60]}")
                except RuntimeError as err:
                    bad += 1
                    print(f"FAIL  {key}: {err}")
        if cache != cache_before and not args.dry_run:
            write_json(root / "verse-cache.json", cache, indent=None)
        print(f"{bad} problem(s) found." if bad else "All verses and reading tracks are working.")
        return 1 if bad else 0

    now = parse_time(args.now) if args.now else datetime.now(timezone.utc)
    feed = read_json(root / "scripture.json", {"items": []})
    history = read_json(root / "scripture-history.json", [])
    items = feed.get("items", [])
    for index, h in enumerate(history):                      # serial number = position in the log
        h.setdefault("n", index + 1)
    next_n = max([h["n"] for h in history] + [0]) + 1
    serial = {h["id"]: h["n"] for h in history}
    for it in items:
        if it["id"] in serial:
            it["n"] = serial[it["id"]]
    have_ids = {h["id"] for h in history} | {i["id"] for i in items}
    last_used = {}
    for h in history:
        d = date.fromisoformat(h["date"])
        if h["ref"] not in last_used or d > last_used[h["ref"]]:
            last_used[h["ref"]] = d
    recent_books = [book_of(h["ref"]) for h in history][-cfg.get("avoid_same_book_last", 3):]

    due = due_slots(cfg, now, have_ids, first_run=not history and not items)
    if not due:
        print("Nothing due.")
    posted = failed = 0
    for slot in due:
        day = slot["dt"].date()
        season, peak = season_for(day) if cfg.get("seasons_enabled", True) else (None, False)
        hours = cfg.get("peak_season_hours") if peak else cfg.get("season_hours")
        in_season_slot = slot["dt"].hour in hours if hours is not None else (slot["first"] or peak)
        use_season = season is not None and in_season_slot
        passage = None
        if canon_on and not use_season and slot["dt"].hour in canon.get("hours", []):
            key = order[state["cursor"] % len(order)]
            track = canon["tracks"][key]
            try:
                ref, text, new_ptr = next_reading(track, state["tracks"][key], canon, translation, chapter_cache, pause)
                passage = (key, track, ref, text, new_ptr)
            except RuntimeError as err:
                print(f"WARN: reading track '{key}' failed ({err}); using a themed verse instead.")
        if passage:
            key, track, ref, text, new_ptr = passage
            state["tracks"][key] = new_ptr
            state["cursor"] += 1
            items.append({"id": slot["id"], "reference": ref, "text": text, "theme": "reading", "season": None,
                          "label": "Reading \u00b7 " + track.get("label", key), "date": slot["id"],
                          "translation": label, "n": next_n})
            history.append({"id": slot["id"], "ref": ref, "date": day.isoformat(), "theme": "reading", "n": next_n})
            next_n += 1
            last_used[ref] = day
            recent_books = (recent_books + [book_of(ref)])[-cfg.get("avoid_same_book_last", 3):]
            posted += 1
            print(f"POST #{next_n - 1} {slot['id']}  [reading/{key}]  {ref}")
            continue
        if use_season:
            theme, candidates = season, pool["seasons"][season]
        else:
            theme = theme_for(cfg, day, slot["role"], slot["dt"].hour)
            candidates = pool["themes"][theme]
        tried, chosen = set(), None
        for _ in range(4):
            ref = choose(candidates, last_used, recent_books, f"{slot['id']}|{theme}|{len(tried)}",
                         day, cfg.get("min_gap_days", 120), exclude=tried)
            if ref is None:
                break
            tried.add(ref)
            try:
                text, live = get_text(ref, translation, cache, pause)
                chosen = (ref, text)
                break
            except RuntimeError as err:
                print("WARN:", err)
        if not chosen:
            failed += 1
            print(f"WARN: could not post slot {slot['id']}; it will be retried on the next run.")
            continue
        ref, text = chosen
        items.append({"id": slot["id"], "reference": ref, "text": text, "theme": theme,
                      "season": season if use_season else None, "date": slot["id"], "translation": label, "n": next_n})
        history.append({"id": slot["id"], "ref": ref, "date": day.isoformat(), "theme": theme, "n": next_n})
        next_n += 1
        last_used[ref] = day
        recent_books = (recent_books + [book_of(ref)])[-cfg.get("avoid_same_book_last", 3):]
        posted += 1
        print(f"POST #{next_n - 1} {slot['id']}  [{theme}]  {ref}")

    items.sort(key=lambda x: x["date"], reverse=True)
    items = items[:cfg.get("keep_posts", 150)]
    img_cfg = read_json(ROOT / "scripture-images.json", {})
    if img_cfg.get("enabled") and not args.dry_run:
        # A photo for each post. Best effort: any problem here must never stop a verse posting.
        try:
            import verse_images
            n_ok, n_bad = verse_images.attach(items, root, img_cfg, now)
            print(f"Photos: {n_ok} added, {n_bad} could not be fetched (will retry).")
        except Exception as err:                                   # noqa: BLE001
            print(f"WARN: photos skipped ({type(err).__name__}: {err})")
    payload = {"generated": iso_z(now), "translation": label, "count": len(items), "items": items}
    if args.dry_run:
        print(f"Dry run: {posted} would be posted, nothing written.")
    else:
        write_json(root / "scripture.json", payload)
        write_json(root / "scripture-history.json", history[-MAX_HISTORY:], indent=None)
        (root / "feeds").mkdir(parents=True, exist_ok=True)
        (root / "feeds" / "scripture.xml").write_text(make_rss(items, label), encoding="utf-8")
        if cache != cache_before:
            write_json(root / "verse-cache.json", cache, indent=None)
        if json.dumps(state, sort_keys=True) != state_before:
            write_json(root / "scripture-state.json", state)
        keep = {f"{translation}|{canon['tracks'][k]['books'][state['tracks'][k]['i']]}|{state['tracks'][k]['c']}" for k in order} if canon_on else set()
        chapter_cache = {k: v for k, v in chapter_cache.items() if k in keep}   # only the chapters still in use
        if json.dumps(chapter_cache, sort_keys=True) != chapters_before:
            write_json(root / "chapter-cache.json", chapter_cache, indent=None)
    print(f"{posted} posted, {failed} failed, {len(items)} kept.")
    return 1 if (failed and not posted) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="BibleMessage scripture poster")
    ap.add_argument("--verify", action="store_true", help="fetch every verse in verses.json and report problems")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen, write nothing")
    ap.add_argument("--now", help="pretend the current time is this (ISO 8601, UTC)")
    ap.add_argument("--out", help="write output files to this folder instead of the project root")
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
