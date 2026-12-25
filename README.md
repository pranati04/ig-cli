# igcli

A command-line interface for Instagram — browse feeds and stories, download and
view media, post photos/reels/albums/notes, automate DMs, and manage your
account. Built on [instagrapi](https://github.com/subzeroid/instagrapi)
(private API) + [Typer](https://typer.tiangolo.com) + [Rich](https://rich.readthedocs.io).

Designed for humans *and* AI agents: compact JSON output, idempotent bulk
operations, and a `SKILL.md`/`agent-guide` reference small enough for a system
prompt.

> ⚠️ Uses Instagram's private API — unofficial and against Instagram's ToS.
> Aggressive use can get an account action-blocked or flagged. Prefer a
> secondary account, keep delays between bulk actions, don't run it 24/7.

## Install

```bash
# from source (until it's on PyPI)
git clone https://github.com/pranati04/ig-cli.git && cd ig-cli
python3 -m venv .venv && ./.venv/bin/pip install -e .
ln -sf "$(pwd)/.venv/bin/ig" ~/.local/bin/ig     # put `ig` on PATH
ig --help
```

Or with [pipx](https://pipx.pypa.io)/[uv](https://docs.astral.sh/uv/):

```bash
pipx install git+https://github.com/pranati04/ig-cli.git
# uv tool install git+https://github.com/pranati04/ig-cli.git
```

**Music features** (`--music`) need extra video deps. Because moviepy's
conservative `pillow<12` pin conflicts with instagrapi's `pillow>=13`
requirement, install it the way instagrapi itself recommends:

```bash
pip install "igcli[music]" && pip install --no-deps "moviepy==2.2.1"
```

(Verified working — moviepy never touches the conflicting Pillow APIs.)

## Logging in

```bash
ig auth login                       # prompts for credentials + 2FA
ig auth status                      # verify session
ig auth list                        # every saved account
ig auth logout
ig doctor --online                  # something wrong? check the whole setup
```

At the 2FA prompt you can enter: an authenticator-app code, an SMS code, an
8-digit **backup/recovery code**, or just press **Enter** if Instagram is asking
you to approve "Was this you?" in the app.

Fallback paths when Instagram rejects the app login ("version out of date"):

```bash
ig auth login                       # auto-falls back to the web endpoint
ig auth login --web                 # force web login
ig auth login --sessionid -         # import browser sessionid (asks for it)
ig auth login --2fa-method sms      # force SMS delivery
ig auth login --totp-seed <base32>  # auto-generate TOTP codes
```

Sessions persist in `~/.config/igcli/` (`0700`, session file `0600`).
Override the dir with `IGCLI_HOME`.

> `--password`/`--sessionid` as CLI args are visible in shell history and
> `ps` — the bare `ig auth login` prompt and `--sessionid -` avoid that.

`--proxy URL` (or `IGCLI_PROXY`) is saved with the login, so every later command
uses the same proxy. A password in the URL is stored in `~/.config/igcli/` too
(file mode `0600`).

## Global flags

```
ig --json <cmd>        slim structured output (agent mode; IGCLI_JSON=1)
ig --full <cmd>        raw instagrapi model JSON
ig --fields a,b.c      keep only these JSON fields, e.g. url,likes,user.username
ig --read-only <cmd>   refuse every command that changes something (IGCLI_READ_ONLY=1)
ig --profile NAME      separate session per account (multi-account; IGCLI_PROFILE)
ig agent-guide         one-page command reference sized for LLM context
ig schema [GROUP]      every command and option as JSON
```

Entity refs are flexible everywhere: posts accept **URL / shortcode / pk**;
users accept **username** (`me` = current account).

## Command reference

### `ig auth`
```
login  logout  status  list
```

### `ig post`
```
photo {file}          -c cap --tag user:x,y --location "place" --at "when" --music "song"
video {file}          -c cap --thumbnail img --tag/--location/--at
reel {file}           -c cap --thumbnail img --location --music "song"
album {files}...      -c cap --location --at --music "song"
story {file}          -c text --mention u --link URL --hashtag t --location p
                      --poll "Q|A|B" --music "song" --duration 15
reshare {ref}         share a post to your story [--background img] [-c text]
note "text"           [--close-friends] [--music "song"]
note-delete           remove your active note [--yes]
batch manifest.json   JSON manifest posting [--delay SEC] [--dry-run]
                      exits 1 if an item failed
queue-add             -t photo|video|reel|album|story -p file --at "YYYY-MM-DD HH:MM"
                      [-c cap --location --tag --mention --link --hashtag
                       --poll "Q|A|B" --music "song"]   # poll/music = story+music types
queue                 list queued items [--clear-done]
queue-rm {idx}...     remove queued items [--all]
queue-retry {idx}...  put failed or interrupted items back in the queue
queue-run             post everything due (idempotent; cron-friendly) [--all]
```
If a `queue-run` dies during an upload, that item becomes `interrupted` and is not
posted again by itself, because it may already be live. Check your profile, then
run `ig post queue-retry 0` to post item 0 again or `ig post queue-rm 0` to drop it.
A block, rate limit or expired login stops the run at once.

### `ig feed`
```
timeline [-n N]  user [name] [-n N --download -o DIR]
reels [name] [-n N --download -o DIR]
liked  saved  collections  explore [-n N]  reels-explore [-n N]
```
`--download` bulk-saves media and writes a `_manifest.json`.

### `ig story`
```
tray  list {user}  view {user} [--no-seen --inline --width N]
download {user|pk} -o DIR  viewers {pk}
like {user|--pk id}  unlike  share {user|--pk id} --to u [--all]  delete {pk}
```
`story like <user>` likes **all** their active stories; `--pk` targets one.

### `ig dm`
```
threads [-n N]  read {tid | --user name}  send "t" --to u [--to u2 = group]
send-photo/-video {file} --to u  pending  approve {tid}  search "q"  seen {tid} {mid}
blast "msg {user}" --to u...|--file users.txt [--limit N --delay 60 --jitter 30
    --daily-limit 50 --resend --log F --dry-run]                      # individual 1:1 DMs, idempotent
watch {post-ref} -k trigger... -m "msg" [--exact] [-r "comment reply"]...
    [--poll SEC --scan N --limit N --resend --dry-run] # comment→DM automation
auto [-k "trigger=reply"]... [-m "fallback"] [--threads N --poll SEC --dry-run]
                                                     # inbox autoresponder
```
`blast` and `watch` keep sent logs — reruns skip already-messaged users.

**Daily limit.** `blast` and `watch` stop when the profile has sent 50 automated DMs
in the last 24 hours, whichever command sent them. Change it with `--daily-limit N`;
`0` turns it off. `auto` counts its replies too, but has no limit unless you set one.
With `--poll`, `watch` and `auto` wait out network problems and rate limits. They stop
if Instagram blocks the account or ends the login.

### `ig user`
```
info [u]  followers [u] [-n N]  following [u]  follow  unfollow
block (→ restrict fallback)  unblock  restrict  unrestrict
remove-follower  requests  approve  decline  highlights  friendship
mute [--posts --stories]  unmute  pinned [u]  unfollowers (snapshot+diff)
```
Commands that take several targets (`user follow a b c`, `media like ...`) wait about
2 seconds between them (`--delay`). A bad target is skipped; a block, rate limit or
expired login stops the run and lists the targets that are left. The exit code is 1
if any target failed.

### `ig media` — `ref` = URL / shortcode / pk
```
info  url [--open]  view [--width N]        # view renders image in terminal
like  unlike  likers  comment [--reply-to]  comments
comment-pin  comment-unpin  comment-delete  comment-like
save  unsave  archive  unarchive  edit  pin  unpin  delete  download  share --to u
```

### `ig search` / `ig account` / `ig activity`
```
search users|hashtags|top|places {q}   search hashtag|tag {name}   search reels {q}
account info|edit [--name --bio --url --email --phone]|picture {img}|set-private|set-public|security
activity list [-n N]
```

## MCP server

`ig-mcp` runs the CLI as an MCP server (stdio): typed tools for
feed/media/story/user/dm/search plus a generic `ig` tool for everything else.
It only reads by default, because text an agent reads on Instagram can try to
make it act (prompt injection). Set `IGCLI_MCP_ALLOW_WRITES=1` to add the 10 tools
that send, like, comment, follow, share or download, and to let `ig` run write
commands. Shares the CLI's session; configure a client with:

```json
{"mcpServers": {"igcli": {"command": "ig-mcp"}}}
```

To allow writes:

```json
{"mcpServers": {"igcli": {"command": "ig-mcp", "env": {"IGCLI_MCP_ALLOW_WRITES": "1"}}}}
```

(use the absolute path to the venv's `ig-mcp` if it's not on the client's
PATH — e.g. `"command": "/home/you/ig-cli/.venv/bin/ig-mcp"`)

Agents can also run the CLI directly — `ig --json` output is
newline-delimited JSON (one compact object per line/result).

## Development

```bash
pip install -e ".[dev]"
pytest          # offline test suite (mocked client — no IG account needed)
ruff check      # lint
mypy            # types
```

CI runs `pip check`, `ruff check`, `mypy`, and `pytest --cov` on Python 3.11, 3.12, and 3.13.

## Agent features

- **`--json` everywhere** — slim schemas (~10× smaller than raw models)
- **Machine errors** — `{"ok": false, "error": "...", "code": "...", "retryable": false}`
  on stderr. Exit 1 = failed, exit 2 = wrong usage. Codes: `usage`, `auth_required`,
  `challenge_required`, `client_outdated`, `rate_limited`, `action_blocked`, `not_found`,
  `network`, `busy`, `incomplete_data`, `daily_limit`, `read_only`, `instagram_error`, `error`
- **Read-only mode** — `--read-only` / `IGCLI_READ_ONLY=1`, checked on the parsed command
- **Idempotency** — `dm blast`/`dm watch`/`dm auto`/`queue-run` all track state
  and skip already-processed items
- **Manifests** — `post batch`, feed `--download` writes `_manifest.json`
- **Dry-run** — `blast`, `watch`, `auto`, `batch` preview side-effect-free
- **State files** (`~/.config/igcli/`): `post_queue.json`, `dm_sent.json`,
  `dm_watch_sent.json`, `dm_auto_state.json`, `dm_daily.json`, `followers_<u>.json`

## Known limitations (upstream, not bugs)

Instagram periodically kills private-API endpoints. Currently:

| Feature | Status | Workaround in place |
|---|---|---|
| Password login on app endpoint | version-gated | `--web` / `--sessionid` / auto-fallback |
| Hard `block` | endpoint removed | auto-falls back to `restrict` |
| Keyword reel/media search | returns empty | `explore`/`reels-explore` fallback |
| Legacy blended topsearch endpoint | removed (404) | `fbsearch/top_serp` → `fbsearch/topsearch_flat` → web GraphQL |
| Place-name lookup via legacy topsearch | removed (404) | `fbsearch/places` with OSM lat/lng bias → web GraphQL → lat/lng venues |
| Native `--at` scheduling | pro accounts only | local `queue-add`/`queue-run` |
| `restrict`/`unrestrict` | uses live endpoint, unverified long-term | — |

`search top --json` returns the raw payload of whichever replacement endpoint
answered (mobile SERP, flat mobile search, or web GraphQL), so its exact shape is
upstream-dependent rather than a stable igcli schema.

Not possible at all: private accounts without following, others' DMs,
deleted content, question/countdown/quiz story stickers (payload shape not in
instagrapi yet).
