"""Shared helpers: ref resolution, option parsing."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import typer

from .client import session_meta
from .errors import CliError
from .output import warn

if TYPE_CHECKING:
    from instagrapi.types import Usertag

    from .igclient import IgClient


def resolve_user_id(cl: IgClient, username: str) -> int:
    """Accept @username, a user id, an instagram.com profile URL, or 'me' (self)."""
    name = (username or "").strip().lstrip("@")
    m = re.search(r"instagram\.com/([A-Za-z0-9_.]+)", name)
    if m:
        name = m.group(1)
    if not name or name.casefold() == "me":
        return self_user_id(cl)
    if name.isdigit():
        return int(name)
    return int(cl.user_id_from_username(name))


def self_user_id(cl: IgClient) -> int:
    uid = cl.user_id or session_meta().get("user_id")
    if not uid:
        raise CliError("Could not determine your user id. Run `ig auth login`.", "auth_required")
    return int(uid)


def resolve_media_pk(cl: IgClient, ref: str) -> str:
    """Accept a media URL, shortcode, or numeric pk."""
    ref = ref.strip()
    if ref.isdigit():
        return ref
    if "instagram.com" in ref or "/" in ref:
        return str(cl.media_pk_from_url(ref))
    return str(cl.media_pk_from_code(ref))  # bare shortcode


def resolve_media_id(cl: IgClient, ref: str) -> str:
    return str(cl.media_id(resolve_media_pk(cl, ref)))


def parse_usertags(cl: IgClient, tags: list[str]) -> list[Usertag]:
    """`--tag user` or `--tag user:0.4,0.6` → Usertag list (x,y in 0..1)."""
    from instagrapi.types import UserShort, Usertag

    usertags: list[Usertag] = []
    for spec in tags:
        name, x, y = spec, 0.5, 0.5
        if ":" in spec:
            name, pos = spec.rsplit(":", 1)
            try:
                x, y = (float(p) for p in pos.split(","))
            except ValueError:
                raise CliError(f"Invalid tag position in {spec!r}. Use `--tag user:x,y` (0..1).", "usage")
        uid = resolve_user_id(cl, name)
        usertags.append(Usertag(user=UserShort(pk=uid, username=name.lstrip("@")), x=x, y=y))
    return usertags


def geocode_place(name: str):
    """Place name → (lat, lng) via OpenStreetMap Nominatim (no key needed)."""
    import requests

    resp = requests.get(
        "https://nominatim.openstreetmap.org/search",
        params={"q": name, "format": "json", "limit": "1"},
        headers={"User-Agent": "igcli/0.1"},
        timeout=15,
    )
    resp.raise_for_status()
    results = resp.json()
    if not results:
        return None
    return float(results[0]["lat"]), float(results[0]["lon"])


def resolve_location(cl: IgClient, name: str):
    """Place name / 'lat,lng' / place pk → Location.

    IG's legacy name-search endpoint is removed, so names use the mobile
    places endpoint first and then geocode via OSM + the lat/lng endpoint.
    """
    if re.fullmatch(r"\s*-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?\s*", name):
        lat, lng = (float(p) for p in name.split(","))
        found = cl.location_search(lat, lng)
    elif name.isdigit():
        found = [cl.location_search_pk(int(name))]
    else:
        try:
            places_search = getattr(cl, "fbsearch_places", None)
            found = places_search(name) if places_search is not None else cl.location_search_name(name)
        except Exception:
            found = []
        if not found:
            geo = geocode_place(name)
            if geo is None:
                raise CliError(f"No location found for {name!r} (geocode failed).", "not_found")
            found = cl.location_search(*geo)
            if found:
                # prefer candidates whose name fuzzy-matches the query
                q = name.casefold()
                scored = sorted(
                    found,
                    key=lambda loc: (0 if q.split()[0] in (loc.name or "").casefold() else 1),
                )
                found = scored
    if not found:
        raise CliError(f"No location found for {name!r}.", "not_found")
    if len(found) > 1:
        names = ", ".join(f"{loc.name} ({loc.city or '?'})" for loc in found[:5])
        warn(f"Multiple locations match; using {found[0].name}. Others: {names}")
    return found[0]


def read_caption(caption: str, caption_file: Optional[Path]) -> str:
    if caption_file:
        return caption_file.read_text().strip()
    if caption == "-":  # read from stdin
        return typer.get_text_stream("stdin").read().strip()
    return caption or ""


def parse_datetime(value: str) -> datetime:
    """Accept 'YYYY-MM-DD HH:MM', 'YYYY-MM-DDTHH:MM', or a unix timestamp."""
    value = value.strip()
    if value.isdigit():
        return datetime.fromtimestamp(int(value))
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise CliError(f"Could not parse datetime {value!r}. Use 'YYYY-MM-DD HH:MM' or a unix timestamp.", "usage")


IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm"}


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTS


def download_media(cl: IgClient, m, out: Path) -> list[Path]:
    """Download a Media object (photo, video, reel or album) into `out`.

    The object already holds the CDN URLs. Using them avoids one extra API call
    per post, which matters for bulk downloads because API calls are what
    Instagram rate-limits. A missing URL falls back to a lookup by pk.
    """
    out.mkdir(parents=True, exist_ok=True)
    owner = m.user.username
    if m.media_type == 8:
        parts = getattr(m, "resources", None) or []
        if not parts or not all(r.video_url if r.media_type == 2 else r.thumbnail_url for r in parts):
            return list(cl.album_download(m.pk, folder=out))
        return [
            cl.video_download_by_url(str(r.video_url), f"{owner}_{r.pk}", out)
            if r.media_type == 2
            else cl.photo_download_by_url(str(r.thumbnail_url), f"{owner}_{r.pk}", out)
            for r in parts
        ]
    if m.media_type == 2:
        if m.video_url:
            return [Path(cl.video_download_by_url(str(m.video_url), f"{owner}_{m.pk}", out))]
        return [Path(cl.video_download(int(m.pk), folder=out))]
    if m.thumbnail_url:
        return [cl.photo_download_by_url(str(m.thumbnail_url), f"{owner}_{m.pk}", out)]
    return [cl.photo_download(m.pk, folder=out)]


def media_urls(m) -> list[str]:
    """Direct CDN URLs for a Media object (one per resource for albums)."""
    urls = []
    resources = getattr(m, "resources", None) or []
    for r in resources:
        u = getattr(r, "video_url", None) or getattr(r, "thumbnail_url", None)
        if u:
            urls.append(str(u))
    if not urls:
        u = getattr(m, "video_url", None) or getattr(m, "thumbnail_url", None)
        if u:
            urls.append(str(u))
    return urls


def extract_medias(obj, out=None, depth=0) -> list:
    """Pull Media objects out of nested explore/search responses."""
    from instagrapi.extractors import extract_media_v1

    if out is None:
        out = []
    if depth > 10:
        return out
    if isinstance(obj, dict):
        if "media_or_ad" in obj or ("pk" in obj and "image_versions2" in obj):
            try:
                out.append(extract_media_v1(obj.get("media_or_ad") or obj))
                return out
            except Exception:
                pass
        for v in obj.values():
            extract_medias(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            extract_medias(v, out, depth + 1)
    return out


def find_direct_thread(cl: IgClient, user_id: int) -> Optional[int]:
    """Find the 1:1 DM thread with a user (None if there isn't one yet)."""
    for t in cl.direct_threads(amount=100):
        pks = [int(u.pk) for u in getattr(t, "users", [])]
        if len(pks) == 1 and int(user_id) in pks:
            return int(t.id)
    return None
