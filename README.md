# igcli

A command-line interface for Instagram, built on
[instagrapi](https://github.com/subzeroid/instagrapi) (private API) +
[Typer](https://typer.tiangolo.com) + [Rich](https://rich.readthedocs.io).

> ⚠️ This uses Instagram's private API — the same one the mobile app uses. It is
> against Instagram's ToS and heavy/aggressive use can get an account
> rate-limited or flagged. Prefer a secondary account, keep delays between bulk
> actions, and don't run it 24/7.

## Install

```bash
python3 -m venv .venv
./.venv/bin/pip install -e .
./.venv/bin/ig --help        # or: .venv/bin/python -m igcli

# optional: put `ig` on your PATH
ln -sf "$(pwd)/.venv/bin/ig" ~/.local/bin/ig
```

## Quick start

```bash
ig auth login                     # prompts for credentials, handles 2FA
ig auth login --web               # force the web login endpoint directly
ig auth login --totp-seed <base32># auto-generate authenticator-app codes (env: IGCLI_TOTP_SEED)
ig auth login --sessionid <id>    # import a browser session instead of password login
ig auth status                    # who's logged in

ig post photo sunset.jpg -c "golden hour #sky"
ig post reel clip.mp4 -c "new reel" --tag friend
ig post album a.jpg b.jpg c.mp4 -c "weekend"
ig post story pic.jpg --mention friend --link "https://example.com"

ig feed timeline -n 20
ig story view someone --no-seen
ig dm threads
ig dm send "hey" --to friend
ig media like https://instagram.com/p/SHORTCODE/
ig user info nasa
ig search hashtag travel --recent -n 30
```

## Command map

| Group | Commands |
|---|---|
| `auth` | `login`, `logout`, `status` |
| `account` | `info`, `edit` (--bio/--full-name/--url/--email/--phone), `picture`, `set-private`, `set-public`, `security` |
| `post` | `photo`, `video`, `reel`, `album`, `story`, `batch` |
| `feed` | `timeline`, `user`, `reels`, `liked`, `saved`, `collections` |
| `story` | `tray`, `list`, `view`, `download`, `viewers`, `like`, `unlike`, `delete` |
| `dm` | `threads`, `read`, `send`, `send-photo`, `send-video`, `pending`, `approve`, `search`, `seen` |
| `user` | `info`, `followers`, `following`, `follow`, `unfollow`, `block`, `unblock`, `remove-follower`, `requests`, `approve`, `decline`, `highlights`, `friendship` |
| `media` | `info`, `like`, `unlike`, `comment`, `comments`, `likers`, `save`, `unsave`, `archive`, `unarchive`, `edit`, `pin`, `unpin`, `delete`, `download` |
| `search` | `users`, `hashtags`, `top`, `places`, `hashtag`, `tag` |
| `activity` | `list` |

### Refs

- **Media** arguments accept a post **URL**, **shortcode**, or numeric **pk**.
- **User** arguments accept `@name`, `name`, a **user id**, or a profile URL.
- Most read commands take `--json` for raw output.

## For AI agents

This CLI is designed to be driven by agents with minimal token spend:

- **`ig --json <cmd>`** — global compact-JSON mode (env `IGCLI_JSON=1`).
  Read commands emit *slim* schemas (~10x smaller than raw model dumps):
  media → `{pk, code, url, type, user, caption, likes, comments, views, taken_at}` etc.
- **`ig --json --full <cmd>`** — full instagrapi model dumps (env `IGCLI_FULL=1`).
- **Errors** are machine-readable: `{"ok": false, "error": "..."}` on stderr + exit 1.
- **`ig agent-guide`** — prints a compact command reference suitable for
  pasting into an agent's system prompt.
- **Batch semantics**: `media like/save/archive` take multiple refs per call;
  `feed user|reels --download -o DIR` bulk-downloads and writes
  `_manifest.json`; `post batch manifest.json` posts many items;
  `dm blast` sends paced 1:1 DMs and logs sent users to
  `~/.config/igcli/dm_sent.json` so reruns are idempotent (`--resend` overrides).

```bash
IGCLI_JSON=1 ig feed user nasa -n 10   # agent-style: always JSON
```

### Posting options

- `--caption/-c` — caption text; `-` reads from stdin; `--caption-file` for files
- `--tag user` / `--tag user:x,y` — tag users at x,y in 0..1 (repeatable)
- `--location/-l` — place name or `lat,lng`
- `--at "YYYY-MM-DD HH:MM"` — schedule via Instagram's native scheduler
  (photos, videos, albums; not reels)

### Batch posting

```bash
ig post batch manifest.json --delay 10 --dry-run
```

```json
[
  {"type": "photo", "path": "a.jpg", "caption": "morning", "at": "2026-12-01 09:00"},
  {"type": "album", "paths": ["x.jpg", "y.mp4"], "caption": "dump"},
  {"type": "reel", "path": "r.mp4", "caption": "watch"},
  {"type": "story", "path": "s.jpg", "mention": ["friend"], "link": "https://x.io"}
]
```

Paths are relative to the manifest file.

## Session

Stored at `~/.config/igcli/` (`IGCLI_HOME` to override). `session.json` holds the
device fingerprint + cookies (mode `0600`, dir `0700`) and is reused until
Instagram expires it — just run `ig auth login` again if a command reports the
session expired.

Security notes:

- Prefer omitting `--password`/`--sessionid` and typing when prompted — CLI
  args are visible in shell history and process lists.
- Credentials are never written to disk; only Instagram's session artifacts are.
- `dm_sent.json` logs the users you've DMed (for blast idempotency) — delete
  it to reset, or pass `--resend`.

## Troubleshooting

### "Your version of Instagram is out of date…"

Instagram periodically bumps the minimum app version it accepts on the
password-login endpoint, and instagrapi's bundled app profile gets rejected
until the library ships a newer one. Workarounds, best first:

1. **Web login (automatic):** `ig auth login` falls back to instagram.com's
   web login endpoint (`/accounts/login/ajax/`) — the same one the website
   uses — when the app login is version-gated. It isn't version-gated and
   supports 2FA. Force it directly with `ig auth login --web`.

2. **Browser sessionid:** log in at instagram.com, copy the `sessionid`
   cookie (DevTools → Application → Cookies), then:
   ```bash
   ig auth login --sessionid <value>
   ```

3. **Older app profile / legacy endpoint:**
   ```bash
   ig auth login --app-version 448.0.0.0.20
   ig auth login --legacy
   ```

### 2FA asks for a code but none arrives

If your account's 2FA uses an **authenticator app**, Instagram never sends a
code — the prompt now tells you which methods are enabled. Enter the current
6-digit code from your authenticator app, or pass `--totp-seed <base32>` /
set `IGCLI_TOTP_SEED` to auto-generate it. An 8-digit backup code also works.
