#!/usr/bin/env python3
"""Builds the offline King James Bible used by the Bible tab.

It downloads each chapter from bible-api.com (the same source the daily passages use),
paced under the API's rate limit, and writes one file per book:

    bible/1.json ... bible/66.json      (1 = Genesis ... 66 = Revelation)

Each file looks like {"b": "John", "c": [["verse 1", "verse 2", ...], ["chapter 2 ..."], ...]}.
A book that is already complete is skipped, so the script can be run again to finish
what a previous run could not. Run it from the Actions tab (Build the Bible) or locally:

    python scripts/build_bible.py [--out bible] [--pause 2.5] [--only John]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import post_verse as pv  # noqa: E402  (reuses its paced, retrying API client)

TRANSLATION = "kjv"


def load_book(path, name, chapters):
    """Return the saved book if it is complete, else None."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    c = data.get("c") if isinstance(data, dict) else None
    if data.get("b") == name and isinstance(c, list) and len(c) == chapters and all(c):
        return data
    return None


def chapter_verses(pairs):
    """[(n, text), ...] -> ['text of 1', 'text of 2', ...]; refuses gaps so no verse goes missing."""
    by_num = dict(pairs)
    top = max(by_num)
    missing = [n for n in range(1, top + 1) if n not in by_num]
    if missing:
        raise RuntimeError(f"verses missing: {missing[:5]}")
    return [by_num[n] for n in range(1, top + 1)]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Download the KJV into bible/*.json")
    ap.add_argument("--out", default="bible")
    ap.add_argument("--pause", type=float, default=2.5, help="seconds between API requests")
    ap.add_argument("--only", help="build just this book (for example John)")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    failed = []
    for number, (name, chapters) in enumerate(pv.CHAPTERS.items(), 1):
        if args.only and args.only.lower() != name.lower():
            continue
        path = out / f"{number}.json"
        if load_book(path, name, chapters):
            print(f"{number:2d} {name}: already complete")
            continue
        book, bad = [], []
        for ch in range(1, chapters + 1):
            try:
                book.append(chapter_verses(pv.fetch_chapter(name, ch, TRANSLATION, pause=args.pause)))
            except RuntimeError as err:
                bad.append(f"{name} {ch} ({err})")
                book.append([])
        if bad:
            failed.extend(bad)
            print(f"{number:2d} {name}: NOT saved, {len(bad)} chapter(s) failed")
            continue
        path.write_text(json.dumps({"b": name, "c": book}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{number:2d} {name}: saved {chapters} chapters, {sum(len(c) for c in book)} verses")

    if failed:
        print("\nFailed (run again to retry):\n  " + "\n  ".join(failed[:40]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
