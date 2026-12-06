---
name: igcli
description: Control Instagram from the command line — browse feeds/reels/stories/profiles, view/download media, post photos/reels/albums/notes with captions/music/stickers, schedule posts via a local queue, and automate DMs (bulk sends, comment→DM triggers, inbox autoresponder). Private-API based (instagrapi); use --json to minimize output tokens.
---

# igcli — Instagram CLI for agents

`ig` is a Typer CLI over Instagram's private API (instagrapi). Session persists
in `~/.config/igcli/` (`IGCLI_HOME` overrides; `ig --profile NAME` isolates
accounts).

## Golden rules

- **Always use `ig --json <cmd>`** — compact slim JSON (pk, url, user, caption,
  counts). `--full` = raw model dumps. `IGCLI_JSON=1` also works.
- Errors: `{"ok": false, "error": "..."}` on stderr + exit 1.
- stdout in --json mode is newline-delimited JSON (NDJSON) — parse line-by-line.
- Refs: posts accept URL/shortcode/pk; users accept username (`me` = self).
- `--dry-run` exists on bulk automation ops (`dm blast`, `dm watch`, `dm auto`, `post batch`) — use it first.
- `ig <group> <cmd> --help` for options; `ig agent-guide` = one-page cheat sheet.

## Auth

```bash
ig auth login                 # interactive; 2FA accepts app/SMS/8-digit backup code
                              # or press Enter after approving "Was this you?" in-app
ig auth login --web           # force web endpoint (when app login is version-gated)
ig auth login --sessionid X   # import browser cookie
ig auth status                # verify session
```

## Cookbook

### Browse
```bash
ig --json feed user <u> -n 20            # grid
ig --json feed reels <u>                 # their reels
ig --json feed explore|reels-explore -n 12   # discovery (keyword media search is dead)
ig --json story list <u>                 # active stories
ig --json user info|followers|following <u>
```

### View / download
```bash
ig media view <ref> [--width N]          # terminal render (iTerm2/kitty = real pixels)
ig media url <ref> [--open]              # CDN URLs, no download
ig media download <ref> -o ./dl
ig feed user <u> --download -o ./dl      # bulk + _manifest.json
ig story download <u> -o ./dl
```

### Post
```bash
ig post photo pic.jpg -c "cap" --tag user:0.5,0.5 --location "Paris" --music "song"
ig post reel clip.mp4 -c "cap" --music "song"
ig post album a.jpg b.jpg -c "cap" --location "Paris" --music "song"
ig post story s.jpg -c "txt" --mention u --link URL --hashtag t --location "X" \
    --poll "Q|A|B" --music "song"
ig post reshare <ref>                    # share a post to your story
ig post note "text" --close-friends --music "song"
ig post note-delete
ig post batch manifest.json --delay 300 --dry-run
```

### Schedule (local queue — native --at is pro-accounts-only)
```bash
ig post queue-add -t photo -p f.jpg --at "2026-12-01 09:00" -c "cap"
ig post queue                            # list (waiting/DUE/done)
ig post queue-rm 0 | --all
ig post queue-run                        # fire due items; cron: */15 * * * * ig post queue-run
```

### Interact
```bash
ig media like|unlike|save|unsave|archive <refs>...
ig media comment <ref> "text" [--reply-to pk]
ig media comments <ref> | comment-pin|-unpin|-delete|-like
ig story like <user>                     # likes ALL active stories
ig story share <user> --to <friend>
ig media share <ref> --to <friend>       # share post via DM
ig user follow|unfollow <names>...
ig user restrict|mute <names>...         # block auto-falls-back to restrict
ig user unfollowers                      # who unfollowed (snapshot diff)
```

### DMs
```bash
ig --json dm threads -n 10               # inbox
ig dm read <tid> -n 10 | ig dm read --user <name>   # 1:1 thread lookup
ig dm send "text" --to <user>            # 1:1  (--to a --to b = group)
ig dm send-photo|send-video <file> --to <user>
ig dm blast "hi {user}!" --file users.txt --limit 10 --delay 90 --jitter 45 --dry-run
ig dm watch <post> -k link -k "send it" -m "msg {user}" \
    -r "check DMs" -r "sent it!" --poll 300 --dry-run   # comment→DM trigger
ig dm auto -k "price=$5" -m "fallback {user}" --poll 60 --dry-run  # inbox responder
```

`blast`/`watch`/`auto` are idempotent via `~/.config/igcli/{dm_sent,
dm_watch_sent,dm_auto_state}.json` — reruns skip processed users/messages;
`--resend` overrides.

## Safety

- Writes can trigger action-blocks: keep blast `--limit` ≤ 50/day,
  `--delay` ≥ 60s. `FeedbackRequired` = stop immediately.
- Downloads are read-only — safe at volume.
- `needs_upgrade`/`challenge_required`/`login_required` errors → re-run
  `ig auth login`, not a code bug.
- Known-broken upstream: hard block (→restrict fallback), keyword media
  search (→explore fallback), native --at scheduling (→local queue). The legacy
  web topsearch endpoint 404s; `search top`/`search places` are rerouted through
  fbsearch/mobile endpoints with web GraphQL fallbacks. `search top --json` is
  raw upstream payload, so shape depends on which replacement endpoint answered.
