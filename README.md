# BibleMessage

One plain page of Scripture: a Bible verse every hour, chosen by theme and by the church calendar, listed in serial order with its date and time. No images, no tracking, and no account needed (signing in with Google is optional).

## How it works

1. `scripts/post_verse.py` runs every hour (`.github/workflows/scripture.yml`). It checks which daily posting slots have come due and not been posted yet, picks a verse for each, fetches the text from [bible-api.com](https://bible-api.com), and writes `scripture.json`, `scripture-history.json`, `verse-cache.json` and `feeds/scripture.xml`.
2. `index.html` displays `scripture.json`. It also holds the display limits (`MAX_POSTS`, `MAX_AGE_DAYS`) at the top of its script.

## Go live

1. Push this folder to a GitHub repository and turn on GitHub Pages (Settings, Pages, deploy from the main branch).
2. In Settings, Actions, General, Workflow permissions, choose **Read and write permissions**.
3. Open Actions, choose **Post scripture**, press **Run workflow**. The first run posts the last two days of slots so the page is not empty. Verses appear about a minute later, then arrive on schedule.
4. Optional but recommended: run **Post scripture** once with **verify** ticked. It checks every verse in `verses.json` against the API (about 20 minutes) and lists any that fail.

## How verses are chosen

All choices are deterministic, so a re-run gives the same answer.

- **Slots** (`scripture-config.json`): one every hour, on the hour (00:00 to 23:00 UTC). Each post gets a serial number (No. 1, 2, 3 ...). Add, remove or move slots there. Each slot has a role: `morning`, `hourly` or `evening`.
- **Season**: Advent, Christmas (to Jan 6), Lent, Holy Week and Easter (to Pentecost) have their own pools. Slots at the hours in `season_hours` (06, 12, 18) use the season pool; on Christmas Day, Good Friday and Easter Sunday the `peak_season_hours` slots do. Set `"seasons_enabled": false` to turn this off.
- **Theme**: the 06:00 slot follows the weekday (`weekday_themes`), 18:00 rotates through `evening_themes`, and every other hour steps through `midday_themes` in turn.
- **No early repeats**: verses used in the last `min_gap_days` are skipped, never-used verses come first, and the same Bible book is avoided back to back (`avoid_same_book_last`). When a theme is used up, the least recently used verses return first.
- **Failures**: if a verse cannot be fetched, the next candidate is tried. If all fail, the slot stays due and the next hourly run retries.

## Edit the verses

`verses.json` has two groups: `themes` and `seasons`. Each is a list of references.

```json
{"themes": {"hope": ["Romans 8:28", "Psalm 42:11"]}}
```

Use the format `Book Chapter:Verse` or `Book Chapter:Verse-Verse`, for example `1 John 4:8` or `Psalm 23:1-3`. Keep ranges short. A new theme must also be listed in `scripture-config.json` to be used. More verses means longer before anything repeats. The starter pool has about 470 verses and the page gets 24 a day, so verses begin to return after roughly three weeks (least recently used first). Add more references to stretch that out.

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

## Sidebar, sign-in and saved chats

`index.html` has a left sidebar (always open on screens wider than 900px, a slide-in drawer with a menu button on phones). It links to Passages and About, and has Refresh, Ask AI and RSS tools. The **Account** section holds the Google sign-in button.

Reading never needs an account, but **Ask AI is for signed-in readers only**. A visitor who opens Ask AI without signing in sees a Google sign-in prompt instead of the chat. Signed-in readers' **chats are saved to their account** and follow them to every device, and only they can see them. Signed in, the Ask AI window gains a **New chat** button and a **Your chats** list (open or delete any chat). Signing out clears the window on that device.

### Set it up (one time)

You need a free Cloudflare account. From the `worker/` folder:

1. `npx wrangler d1 create biblemessage` and copy the `database_id` it prints into `worker/wrangler.toml`.
2. `npx wrangler d1 execute biblemessage --remote --file=schema.sql` creates the tables.
3. In `worker/wrangler.toml` set `SITE_ORIGIN` to your site (for example `https://YOUR-NAME.github.io`, no trailing slash). `GOOGLE_CLIENT_ID` is already filled in.
4. `npx wrangler secret put SESSION_SECRET` and paste a long random string (for example the output of `openssl rand -base64 48`).
5. `npx wrangler deploy`. It prints the Worker address, like `https://biblemessage-account.YOUR-NAME.workers.dev`.
6. In `index.html`, set `ACCOUNT_URL` (in the sign-in script) to that address and publish the site.

In Google Cloud Console (APIs & Services, Credentials), the OAuth client must list your site address under **Authorized JavaScript origins**.

### How it works

- The Google login is sent to the Worker (`/auth/google`), which checks Google's signature, the client ID and the expiry, then returns a BibleMessage session token that lasts 30 days and renews itself whenever the reader returns after 5 days.
- Each question and answer is saved to D1 (`conversations` and `messages` tables) under the reader's Google account id. Every route only ever reads or writes the signed-in reader's own rows.
- Limits: 200 chats per reader (the oldest are removed), 400 messages per chat, 8,000 characters per message.
- `DELETE /account` on the Worker removes all of a reader's chats (not wired to a button yet).
- If `ACCOUNT_URL` is empty, sign-in still works but nothing is saved, and the chat history buttons stay hidden.
- Other code can read `window.bmAuth.profile()` and listen for the `bm:auth-changed` event on `document`.


## Ask AI assistant Worker

`assistant-worker/worker.js` is the Worker behind the Ask AI window. It answers with Cloudflare Workers AI, using the passages in `feeds/scripture.xml` as its main source. Only signed-in readers can use it.

In the Cloudflare dashboard, on the Worker:

1. **Bindings:** add Workers AI with the variable name `AI`.
2. **Variables:** `SITE_ORIGIN` (your site, no trailing slash) and, if the site lives at a sub-path, `SITE_PATH` (for example `/bm-main`). Optional: `FEED_URLS`, `AI_MODEL`.
3. **Secret (optional, recommended):** `SESSION_SECRET`, the **same value** as on the account Worker. With it, the Worker answers 401 to anyone without a valid sign-in session, so nobody can use it (or your AI quota) by calling it directly. Without it, the assistant works as before and only the website asks readers to sign in. The Worker's status page shows `signInRequired` true or false.

Then put the Worker address in `ASSISTANT_URL` in `index.html`. Opening the Worker address in a browser shows a small "online" status page (that check stays public).

This is separate from the account Worker in `worker/`, which verifies Google sign-in and stores saved chats.

## Notifications (push Worker)

The bell in the header (and the sidebar's Notifications item) subscribes the device with one tap. A cron job checks `feeds/scripture.xml` every 10 minutes; each new passage is sent as a notification whose link is `#post=<id>`, so tapping it opens that exact post. Signed-in readers have their device tied to their account, and **Notification history** lists what was sent.

Worker `biblemessage-push` (`push-worker/worker.js`):
- Binding: D1 `DB`. Cron: `*/10 * * * *`.
- Variables: `SITE_ORIGIN`, `SITE_PATH` = `/bm`, `NEWS_FEED_URL` = `https://biblemessage.com.ng/feeds/scripture.xml`, `VAPID_PUBLIC_KEY`.
- Secrets: `VAPID_PRIVATE_JWK`, `VAPID_SUBJECT` = `mailto:odunzephilemon0@gmail.com`. Optional: `PUSH_ADMIN_TOKEN` to protect `/send`.
- Check `/feed-check` and `/diagnostics` on the Worker's address.

## Likes and comments

Each passage has a heart and a comment button. Anyone can read the counts and comments; liking and commenting need a Google sign-in. Readers can delete their own comments.

This lives in the **account Worker** (`worker/worker.js`), in the same D1 database as the saved chats. The tables (`post_likes`, `post_comments`) are created automatically. Paste the new `worker.js` over the old one and deploy. No new bindings are needed.

Optional variable: `ADMIN_EMAILS` (comma-separated Google emails, e.g. `odunzephilemon0@gmail.com`) lets those accounts delete any comment.
Limits: 600 characters per comment, one comment every 8 seconds, 100 comments per reader per day.

## Photos on the passages

Each passage card can show a free photo above the verse. The hourly job (`scripts/verse_images.py`) picks it from [Openverse](https://openverse.org), a public search of openly licensed images. No account or key is needed. Only photos licensed CC0, public domain or CC BY are used, and the photographer's name, licence and a link to the original are saved with the post and shown on the photo.

- **How it matches the passage:** words in the verse ("shepherd", "mountain", "light", "sea", ...) choose the search first; otherwise the theme (love, hope, ...), season or reading track does. Edit the `rules`, `themes` and `seasons` lists in `scripture-images.json` to change what is searched.
- **Where photos live:** a small copy of each chosen photo is saved in `images/` and served from your own site, so readers never wait on Openverse. Photos no post uses any more are deleted automatically. Search results are kept in `image-cache.json`, so the job makes only a handful of requests a day.
- **Older posts:** up to 30 existing posts get a photo on each hourly run (newest first) until all have one.
- **Turn it off:** set `"enabled": false` in `scripture-images.json`. Verses always post even if Openverse is down; the photo is simply added on a later run.
- These are atmospheric photos that fit the passage's imagery or theme. They are not depictions of Bible events.

## Open Room (one chat for everyone)

**Open Room** in the sidebar opens a single group chat that every reader shares, like a WhatsApp group. Anyone can read it; sending needs the Google sign-in. People can type messages or tap the microphone to record a voice note (up to 60 seconds), then tap send. New messages appear within a few seconds. Android's back button closes the room.

It uses the same account Worker and D1 database as the likes and comments, so there is nothing new to create: deploy the updated `worker/worker.js` and the tables (`room_messages`, `room_audio`) are made automatically. Voice notes are stored in D1 (small compressed recordings), so no extra service is needed.

- Limits per reader: 1000 characters per message, one message every 1.2 seconds, 400 messages and 60 voice notes a day.
- The room keeps the newest 1500 messages; older ones (and their voice notes) are removed automatically.
- Readers can delete their own messages. Add `ADMIN_EMAILS` (comma-separated Google emails) to the Worker's variables to let moderators delete any message or comment.
- Voice recording needs the microphone permission and a secure (https) address. It works in current Chrome, Edge, Firefox and Safari.

## Play Verse

Reads the passages aloud, one after another, until paused, and goes back to the first passage after the last. Each card has a play button that starts from that passage. The sidebar has a "Play Verse" item, and a player bar (previous, play/pause, next, speed, close) appears at the bottom while it plays. It uses the device's built-in voices, so there is nothing to set up. The last passage played is remembered.

Ask AI answers and lessons also have a **Listen** button that reads the answer aloud with the same voice and speed. Only one voice plays at a time, and it stops when Ask AI is closed.
