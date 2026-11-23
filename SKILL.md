---
name: igcli
description: Control Instagram from the command line — browse feeds, reels, stories and profiles, view/download media, post content, and send/blast DMs. Private-API based (instagrapi); use compact JSON mode to minimize output tokens.
---

# igcli — Instagram CLI for agents

`ig` is a Typer CLI over Instagram's private API (instagrapi). Session persists in
`~/.config/igcli/session.json` (override dir with `IGCLI_HOME`).

## Golden rules

- **Always use `ig --json <cmd>`** — output is compact slim JSON (pk, url, user,
  caption, counts). Add `--full` only when you need raw fields. Or `IGCLI_JSON=1`.
- Errors print `{"ok": false, "error": "..."}` on stderr, exit code 1.
- Most entities resolve flexibly: posts accept URL / shortcode / pk; users accept
  username (`me` = current account).
- `ig <group> <cmd> --help` shows options; `ig agent-guide` prints a one-page cheat
  sheet.

## Auth

```bash
ig auth login                 # interactive; auto-falls-back web endpoint on version-gate
ig auth status                # verify session is live
ig auth login --sessionid X   # import browser cookie (no password needed)
```

If login asks for a 2FA code and none arrives, check Instagram app approvals first;
`--2fa-method sms` forces SMS. Rate limits: a fresh login may need minutes before
write actions succeed.

## Cookbook

### Browse a user
```bash
ig --json feed user <username> -n 20       # posts (pk, url, caption, likes)
ig --json feed reels <username>            # reels only
ig --json story list <username>            # active stories
ig --json user info <username>             # profile + counts
ig --json user followers <username> -n 50  # lists: followers / following / likers via media likers
```

### View / download media
```bash
ig media view <ref>                        # ANSI image render in terminal (albums=all items)
ig media url <ref>                         # raw CDN URLs (no download) — pipe to mpv/browser
ig media download <ref> -o ./dl            # download photo/video/reel/album
ig feed user <u> --download -o ./dl        # bulk-download their grid + _manifest.json
ig story download <u> -o ./dl              # download active stories
```

### Discover & interact
```bash
ig --json feed explore -n 12               # explore page
ig --json feed reels-explore -n 10         # reels-tab feed
ig --json search reels "topic" -n 12       # reels keyword search
ig --json search users "name"              # find accounts
ig media like <ref>                        # like / unlike / save / unsave / archive / unarchive
ig media comment <ref> "text"              # comment
ig user follow <username>                  # follow / unfollow / block / unblock
ig story like <username>                   # like all their active stories
ig media share <ref> --to <user>           # share a post via DM
ig dm watch <post> -k link -k "send it" -m "msg {user}!" -r "check DMs" -r "sent it!" --dry-run
```

### Post
```bash
ig post photo img.jpg -c "caption"
ig post video v.mp4 -c "caption"
ig post reel r.mp4 -c "caption"
ig post album a.jpg b.jpg -c "caption"
ig post story s.jpg --mention user --link URL --hashtag tag --location "Paris" --poll "Q|A|B"
ig post reshare <ref> --background bg.jpg   # share a post to your story
ig post note "text" --music "song name"     # note / music note (inbox bubble)
ig post reel r.mp4 --music "song name"      # reel with a song attached
ig post batch manifest.json --delay 300    # JSON manifest, paced, --dry-run to validate
```

### DMs
```bash
ig --json dm threads -n 10                 # inbox
ig dm read <thread_id> -n 10               # messages (pk also works)
ig dm send "text" --to <user>              # single DM (--media img.jpg for photo)
ig dm send "text" --to a --to b            # group thread (NOT separate DMs)
ig dm blast "hey {user}!" --to a --to b --delay 90 --dry-run   # separate DMs each
ig dm blast "msg" --file users.txt --limit 20 --jitter 45      # from file, paced
```

`dm blast` is idempotent: sent users are logged in `~/.config/igcli/dm_sent.json`
and skipped on reruns (`--resend` overrides; `--dry-run` shows the plan).

## Safety

- Writes (post/comment/DM/blast) can trigger Instagram action-blocks. Keep blast
  `--limit` ≤ 50/day and `--delay` ≥ 60s. If `FeedbackRequired` appears, stop.
- Bulk-download is read-only; safe to use generously.
- `dm blast --dry-run` and `post batch --dry-run` validate without side effects.
- The private API is undocumented — a command failing with `needs_upgrade` or
  `challenge_required` means re-run `ig auth login`, not a code bug.
