"""Picks a free photo to go with each passage (used by post_verse.py).

Photos come from Openverse (https://openverse.org), a public search of openly licensed
images. No account or API key is needed. Only photos licensed CC0, public domain or CC BY
are used, and the photographer's credit and licence are saved with every post so the page
can show them.

How a photo is chosen for a passage:
  1. Words in the passage text ("shepherd", "mountain", "light", ...) are matched against
     the `rules` in scripture-images.json. The first rule that matches decides the search.
  2. Otherwise the passage's theme (love, hope, ...), season or reading track decides it.
  3. The search results are cached in image-cache.json (one search per phrase, reused for
     weeks), so the hourly run makes very few requests.
  4. A photo not used in the last few dozen posts is picked, downloaded as a small thumbnail
     into images/, and recorded on the post as item["image"].

It runs as its own step in the workflow, after post_verse.py:  python scripts/verse_images.py
(it reads scripture.json, adds photos, and writes scripture.json back).

Everything here is best effort: if Openverse is slow or down, the posts simply go out
without a photo and the next hourly run tries again. Nothing here can stop a verse posting.
"""
import hashlib, json, re, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://api.openverse.org/v1/images/"
USER_AGENT = "BibleMessage/2.0 (+scripture poster; respectful polling; https://biblemessage.com.ng)"
POOL_MAX_AGE_DAYS = 60
_last = [0.0]


class ImageError(RuntimeError):
    pass


def _pace(pause):
    wait = pause - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()


def _get(url, pause, timeout=30, accept="application/json"):
    for attempt in range(3):
        _pace(pause)
        try:
            req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
            with urlopen(req, timeout=timeout) as resp:
                return resp.read(), resp.headers.get("Content-Type", "")
        except HTTPError as err:
            if err.code == 429 and attempt < 2:
                time.sleep(30)
                continue
            raise ImageError(f"HTTP {err.code} for {url[:90]}")
        except (URLError, TimeoutError) as err:
            if attempt < 2:
                time.sleep(4)
                continue
            raise ImageError(f"{type(err).__name__} for {url[:90]}")
    raise ImageError("gave up on " + url[:90])


def _seed(text):
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


# ---------------------------------------------------------------- which search
def pick_query(item, cfg):
    words = set(re.findall(r"[a-z']+", str(item.get("text", "")).lower()))
    for rule in cfg.get("rules", []):
        if words & set(rule.get("words", [])):
            return rule["query"]
    theme, season = item.get("theme"), item.get("season")
    options = None
    if season and season in cfg.get("seasons", {}):
        options = cfg["seasons"][season]
    elif theme == "reading":
        options = cfg.get("reading")
    elif theme in cfg.get("themes", {}):
        options = cfg["themes"][theme]
    options = options or cfg.get("default") or ["sunrise sky clouds"]
    if isinstance(options, str):
        options = [options]
    return options[_seed(str(item.get("id", "")) + "|q") % len(options)]


# ---------------------------------------------------------------- search + cache
def _entry(r):
    """Reduce one Openverse result to what we keep. Returns None if it is unusable."""
    if not isinstance(r, dict):
        return None
    ident = str(r.get("id") or "").strip()
    thumb = r.get("thumbnail") or (f"{API}{ident}/thumb/" if ident else "")
    if not ident or not re.fullmatch(r"[0-9a-fA-F-]{8,40}", ident) or not (str(thumb).startswith("https://") or str(thumb).startswith(API)):
        return None
    w, h = r.get("width") or 0, r.get("height") or 0
    if w and h and (w < h or w < 600):
        return None
    lic = str(r.get("license") or "").lower()
    if lic not in ("cc0", "pdm", "by"):
        return None
    return {"id": ident, "w": w, "h": h, "thumb": thumb, "url": r.get("url") or "", "title": str(r.get("title") or "")[:120],
            "creator": str(r.get("creator") or "")[:80], "license": lic, "version": str(r.get("license_version") or ""),
            "landing": str(r.get("foreign_landing_url") or "")}


def usable(e, cfg):
    """Scenery, not objects on white backgrounds: skip small or squarish photos and unwanted title words."""
    w, h = e.get("w") or 0, e.get("h") or 0
    if w and h and (w < int(cfg.get("min_width", 0)) or w / h < float(cfg.get("min_ratio", 0))):
        return False
    title = e.get("title", "").lower()
    return not any(re.search(r"\b" + re.escape(bad.strip()) + r"\b", title) for bad in cfg.get("reject_title_words", []))


def search(query, cfg):
    pause = float(cfg.get("pause_seconds", 1.5))
    size = min(20, int(cfg.get("pool_size", 20)))           # anonymous requests can ask for at most 20
    base = {"q": query, "license": cfg.get("licenses", "cc0,pdm,by"), "page_size": size, "mature": "false"}
    attempts = [dict(base, category="photograph", aspect_ratio="wide", extension="jpg"),
                dict(base, category="photograph"), base]       # loosen the filters if Openverse rejects one
    last_err = None
    for params in attempts:
        try:
            raw, _ = _get(API + "?" + urlencode(params), pause)
            data = json.loads(raw.decode("utf-8"))
        except (ImageError, ValueError) as err:
            last_err = err
            continue
        found = [e for e in (_entry(r) for r in data.get("results") or []) if e and usable(e, cfg)]
        if found:
            return found
    if last_err:
        raise ImageError(f"search failed for '{query}': {last_err}")
    return []


def get_pool(query, cache, cfg, now):
    got = cache.get(query)
    if got:
        age = (now - datetime.fromisoformat(got["t"].replace("Z", "+00:00"))).days
        if age < POOL_MAX_AGE_DAYS and got.get("e") and got.get("v") == cfg.get("version", 1):
            return [e for e in got["e"] if usable(e, cfg)]
    entries = search(query, cfg)
    cache[query] = {"t": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "v": cfg.get("version", 1), "e": entries}
    return entries


# ---------------------------------------------------------------- download
def _kind(blob):
    if blob[:3] == b"\xff\xd8\xff":
        return "jpg"
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        return "webp"
    return None


def download(entry, folder, cfg):
    """Save the thumbnail and return its file name, or raise ImageError."""
    folder.mkdir(parents=True, exist_ok=True)
    for ext in ("jpg", "png", "webp"):
        if (folder / f"{entry['id']}.{ext}").exists():
            return f"{entry['id']}.{ext}"
    cap = int(cfg.get("max_image_kb", 700)) * 1024
    last = None
    for url in [entry["thumb"]]:
        try:
            blob, _ = _get(url, float(cfg.get("pause_seconds", 1.5)), accept="image/*")
        except ImageError as err:
            last = err
            continue
        ext = _kind(blob)
        if not ext or len(blob) < 2000 or len(blob) > cap:
            last = ImageError(f"unusable image ({len(blob)} bytes)")
            continue
        name = f"{entry['id']}.{ext}"
        (folder / name).write_bytes(blob)
        return name
    raise last or ImageError("no image")


def _licence_label(e):
    if e["license"] == "cc0":
        return "CC0"
    if e["license"] == "pdm":
        return "Public Domain"
    return "CC BY" + (" " + e["version"] if e["version"] else "")


def _alt(item, query):
    return f"Photo to go with {item.get('reference', 'this passage')}: {query}"


# ---------------------------------------------------------------- main entry
def attach(items, root, cfg, now, log=print):
    """Give each post (newest first) that has no `image` key a photo. Changes items in place."""
    root = Path(root)
    cache_path = root / "image-cache.json"
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        cache = {}
    before = json.dumps(cache, sort_keys=True)
    folder = root / "images"
    recent = [(i.get("image") or {}).get("src", "") for i in items[:int(cfg.get("avoid_repeat_last", 60))]
              if (i.get("image") or {}).get("v", 1) >= int(cfg.get("version", 1))]
    used = {Path(s).stem for s in recent if s}
    budget = int(cfg.get("backfill_per_run", 30))
    done = failed = 0
    try:
        for item in items:
            have = item.get("image")
            if done >= budget or ("image" in item and (have is None or have.get("v", 1) >= int(cfg.get("version", 1)))):
                continue
            query = pick_query(item, cfg)
            pool = get_pool(query, cache, cfg, now)
            if not pool:
                item["image"] = None                      # nothing found for this search: stop retrying this post
                continue
            order = sorted(range(len(pool)), key=lambda k: (pool[k]["id"] in used, (_seed(str(item["id"])) + k * 7919) % len(pool)))
            chosen = None
            for k in order[:5]:
                e = pool[k]
                if e.get("bad"):
                    continue
                try:
                    name = download(e, folder, cfg)
                except ImageError as err:
                    e["bad"] = 1                           # skip this photo from now on
                    log(f"  image skipped ({err})")
                    continue
                chosen = (e, name)
                break
            if not chosen:
                failed += 1
                continue
            e, name = chosen
            used.add(e["id"])
            item["image"] = {"src": "images/" + name, "credit": e["creator"] or "Unknown", "license": _licence_label(e),
                             "link": e["landing"] if e["landing"].startswith("https://") else "", "alt": _alt(item, query),
                             "v": int(cfg.get("version", 1))}
            done += 1
            log(f"  image for {item.get('reference')}: {query} ({name})")
    finally:
        if json.dumps(cache, sort_keys=True) != before:
            cache_path.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
        # tidy: delete photos that no post uses any more
        keep = {Path((i.get("image") or {}).get("src", "")).name for i in items if i.get("image")}
        if folder.exists():
            for f in folder.iterdir():
                if f.is_file() and f.name != ".gitkeep" and f.name not in keep:
                    f.unlink()
    return done, failed


def main():
    """Command line: add photos to the posts in scripture.json. Never fails the workflow for a photo problem."""
    import sys
    root = Path(__file__).resolve().parent.parent
    try:
        cfg = json.loads((root / "scripture-images.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        print("No scripture-images.json: photos are off.")
        return 0
    if not cfg.get("enabled"):
        print("Photos are switched off in scripture-images.json.")
        return 0
    path = root / "scripture.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        items = payload["items"]
    except (FileNotFoundError, ValueError, KeyError):
        print("scripture.json is not ready yet; nothing to do.")
        return 0
    before = json.dumps(items, sort_keys=True)
    try:
        added, failed = attach(items, root, cfg, datetime.now(timezone.utc))
        print(f"Photos: {added} added, {failed} could not be fetched (will retry).")
    except Exception as err:                                   # noqa: BLE001
        print(f"WARN: photos stopped early ({type(err).__name__}: {err}). The next run continues.")
    if json.dumps(items, sort_keys=True) != before:
        path.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
