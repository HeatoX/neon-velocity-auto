"""Neon Velocity (@NeonVelocityFM) — Autonomous $0 Mainstage EDM / Tomorrowland Cloud Runner.

- `--mode long`: Produces a 30-min Mainstage EDM / Future Rave Festival Set (YuE 2 / ACE-Step),
  renders 1080p Tomorrowland festival visuals, uploads to YouTube, caches the exact track audio
  in GitHub Releases (`neon-songs-audio`), and packages a lossless FLAC single for RouteNote.
- `--mode short`: Checks LIVE via YouTube Data API v3 which full long videos (>= 90s) are 100%
  PUBLIC on @NeonVelocityFM, restores that exact track's cached audio from the cloud, extracts
  an explosive 42s festival drop, and publishes a Promo Short linking directly to the full video.
  (If zero public long videos exist yet, automatically switches to `--mode long` to debut first!)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import subprocess
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from sessions_catalog import NEON_SESSIONS
from synthwave_engine import (
    _extract_best_drop_segment,
    fetch_cyberpunk_cinema_clips,
    generate_neon_thumbnail,
    produce_neon_audio_master,
    produce_neon_dj_set_master,
    produce_neon_single_master,
    render_neon_cinema_video,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger("NeonVelocity.Runner")

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "brain" / "state.json"
TOKEN_FILE = ROOT / "brain" / "youtube_token.json"


def _load_state() -> Dict[str, Any]:
    if STATE_FILE.is_file():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"used_titles": [], "promo_counts": {}, "published_song_urls": {}, "total_published": 0}


def _save_state(state: Dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _slugify(title: str) -> str:
    clean = unicodedata.normalize("NFKD", title or "track").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9]+", "_", clean).strip("_")[:48] or "Neon_Track"


def _norm_title(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower()).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"\b(30\s*min|mainstage|edm|tomorrowland|neon\s*velocity|shorts?|mix|anthem|drop)\b", "", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _matches_title(catalog_title: str, yt_title: str) -> bool:
    a, b = _norm_title(catalog_title), _norm_title(yt_title)
    if not a or not b:
        return False
    short_a = a.split()[0] if len(a.split()) == 1 else " ".join(a.split()[:2])
    return a == b or (len(short_a) >= 5 and short_a in b)


def _fetch_live_public_long_videos() -> Dict[str, str]:
    """Queries @NeonVelocityFM LIVE via YouTube Data API v3 for 100% PUBLIC long videos (>= 90s)."""
    if not TOKEN_FILE.is_file() or TOKEN_FILE.stat().st_size < 20:
        return {}
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        yt = build("youtube", "v3", credentials=creds)
        ch = yt.channels().list(part="contentDetails", mine=True).execute()
        pl = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        items = yt.playlistItems().list(part="contentDetails", playlistId=pl, maxResults=50).execute().get("items", [])
        vids = [it["contentDetails"]["videoId"] for it in items]
        if not vids:
            return {}
        vdata = yt.videos().list(part="snippet,contentDetails,status", id=",".join(vids)).execute().get("items", [])
        live_map: Dict[str, str] = {}
        for v in vdata:
            if (v.get("status") or {}).get("privacyStatus") != "public":
                continue
            m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", (v.get("contentDetails") or {}).get("duration", ""))
            secs = (int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)) if m else 0
            if secs >= 90:
                t = (v.get("snippet") or {}).get("title", "").strip()
                if t:
                    live_map[t] = f"https://youtu.be/{v['id']}"
        logger.info("📺 [YouTube Live] Long Mainstage sets PUBLIC on @NeonVelocityFM: %d", len(live_map))
        return live_map
    except Exception as exc:
        logger.warning("YouTube live check skipped: %s", exc)
        return {}


def _cache_track_audio_cloud(slug: str, src_m4a: Path) -> None:
    """Stores a 180s MP3 sample of the published Mainstage track in GitHub Releases (`neon-songs-audio`)
    so future Promo Shorts use the EXACT same melody & drop as the full video."""
    try:
        tok = os.getenv("GITHUB_TOKEN", "").strip()
        repo = os.getenv("GITHUB_REPOSITORY", "").strip() or "HeatoX/neon-velocity-auto"
        if not tok or not src_m4a.is_file():
            return
        mp3_tmp = src_m4a.parent / f"track_{slug}.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src_m4a), "-t", "180", "-vn", "-acodec", "libmp3lame", "-b:a", "192k", str(mp3_tmp)],
            check=True, timeout=120,
        )
        hdrs = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
        r = requests.get(f"https://api.github.com/repos/{repo}/releases/tags/neon-songs-audio", headers=hdrs, timeout=25)
        rel = r.json() if r.status_code == 200 else requests.post(
            f"https://api.github.com/repos/{repo}/releases", headers=hdrs,
            json={"tag_name": "neon-songs-audio", "name": "Neon Velocity Track Audio Cache", "draft": False, "prerelease": False}, timeout=25
        ).json()
        up_base = rel["upload_url"].split("{")[0]
        with open(mp3_tmp, "rb") as fh:
            requests.post(f"{up_base}?name={mp3_tmp.name}", headers={**hdrs, "Content-Type": "audio/mpeg"}, data=fh, timeout=180)
        logger.info("☁️ Cached exact track audio '%s' for future Promo Shorts.", mp3_tmp.name)
    except Exception as exc:
        logger.warning("Cloud audio cache skipped: %s", exc)


def _restore_cached_track_audio(slug: str, out_wav: Path) -> bool:
    """Downloads the EXACT published track audio from GitHub Releases if cached."""
    try:
        repo = os.getenv("GITHUB_REPOSITORY", "").strip() or "HeatoX/neon-velocity-auto"
        r = requests.get(f"https://github.com/{repo}/releases/download/neon-songs-audio/track_{slug}.mp3", timeout=45)
        if r.status_code != 200 or len(r.content) < 50_000:
            return False
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        mp3_tmp = out_wav.parent / f"track_{slug}.mp3"
        mp3_tmp.write_bytes(r.content)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3_tmp), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)], check=True, timeout=120)
        logger.info("🎵 Restored EXACT published track audio from cloud cache: %s", mp3_tmp.name)
        return out_wav.is_file() and out_wav.stat().st_size > 200_000
    except Exception:
        return False


def _generate_infinite_edm_session_with_gemini(used_titles: List[str]) -> Optional[Dict[str, Any]]:
    """Infinite Gemini EDM Songwriter: invents brand-new DJ Tiesto / Tomorrowland Mainstage anthems when catalog finishes."""
    keys = [os.getenv(k, "").strip() for k in ("GEMINI_API_KEY", "GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3")]
    keys = [k for k in dict.fromkeys(keys) if k]
    if not keys:
        return None
    avoid = used_titles[-25:]
    prompt = (
        f"You are a platinum Mainstage EDM songwriter for 'Neon Velocity' (style: DJ Tiesto, Martin Garrix, David Guetta, Tomorrowland Mainstage).\n"
        f"Invent 1 brand-new original Mainstage EDM / Future Rave festival anthem NOT similar to {avoid}.\n"
        f"Return ONLY valid JSON:\n"
        f'{{"vibe": "mainstage_anthem", "bpm": 128, "key": "Fm", "title": "Track Name — Tomorrowland Mainstage EDM Anthem", '
        f'"short_hl": "2-3 WORD TITLE", '
        f'"style": "mainstage edm, festival progressive house, dj tiesto tomorrowland style, 128 bpm, euphoric vocal chorus, snare roll build up, explosive big room drop, club mastered", '
        f'"lyrics": "[verse]\\n4 energetic lines\\n\\n[chorus]\\n4 massive anthemic lines\\n\\n[outro]\\n2 lines", '
        f'"queries": ["music festival stage lasers crowd", "dj concert lights night", "festival fireworks crowd hands", "nightclub laser show dancing"]}}'
    )
    for model_id in ("gemini-flash-lite-latest", "gemini-flash-latest"):
        for key in keys:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={key}"
                r = requests.post(
                    url,
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"}},
                    timeout=35,
                )
                if r.status_code == 200:
                    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip(), flags=re.I)
                    data = json.loads(txt)
                    if data.get("title") and data.get("lyrics") and data.get("style"):
                        data.setdefault("short_hl", data["title"].split("—")[0].strip().upper()[:22])
                        data.setdefault("bpm", 128)
                        data.setdefault("key", "Fm")
                        data.setdefault("queries", ["music festival stage lasers crowd", "dj concert lights night", "festival fireworks crowd hands", "nightclub laser show dancing"])
                        logger.info("🎛️ [Gemini Infinite EDM Songwriter] Composed brand-new anthem: %s", data["title"])
                        return data
                else:
                    logger.warning("Gemini EDM songwriter (%s) HTTP %s", model_id, r.status_code)
                    if r.status_code == 404:
                        break
            except Exception as exc:
                logger.warning("Gemini EDM songwriter (%s) error: %s", model_id, str(exc)[:90])
    return None


def _pick_session(state: Dict[str, Any], forced: str = "") -> Dict[str, Any]:
    if forced:
        for s in NEON_SESSIONS:
            if s["title"].lower().strip() == forced.lower().strip():
                return s
        return {**NEON_SESSIONS[0], "title": forced, "short_hl": forced[:24]}
    used = {u.lower().strip() for u in state.get("used_titles", [])}
    fresh = [s for s in NEON_SESSIONS if s["title"].lower().strip() not in used]
    if fresh:
        return random.choice(fresh)
    gen = _generate_infinite_edm_session_with_gemini(list(used))
    if gen:
        return gen
    return random.choice(NEON_SESSIONS)


def _pick_published_session_for_promo(state: Dict[str, Any], forced: str = "") -> Optional[Dict[str, Any]]:
    """Selects ONLY a session whose full long video is verified 100% PUBLIC on @NeonVelocityFM."""
    if forced:
        for s in NEON_SESSIONS:
            if s["title"].lower().strip() == forced.lower().strip():
                return s
    live_public = _fetch_live_public_long_videos()
    if not live_public:
        return None
    url_map = state.setdefault("published_song_urls", {})
    published = []
    for s in NEON_SESSIONS:
        for yt_t, yt_u in live_public.items():
            if _matches_title(s["title"], yt_t) or _matches_title(s["short_hl"], yt_t):
                url_map[s["title"]] = yt_u
                published.append(s)
                break
    if not published:
        return None
    pc = state.get("promo_counts") or {}
    min_c = min(int(pc.get(s["title"], 0)) for s in published)
    chosen = random.choice([s for s in published if int(pc.get(s["title"], 0)) == min_c])
    logger.info("🎬 [Promo Short] Promoting verified PUBLIC set: '%s' -> %s", chosen["title"], url_map.get(chosen["title"], ""))
    return chosen


def _upload_to_youtube(video_path: Path, title: str, description: str, tags: List[str], thumbnail_path: Optional[Path] = None, privacy: str = "public", is_short: bool = False) -> str:
    if not TOKEN_FILE.is_file() or TOKEN_FILE.stat().st_size < 20:
        logger.info("No OAuth token found (%s); skipping YouTube upload.", TOKEN_FILE.name)
        return ""
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    yt = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": title[:98],
            "description": description[:4900],
            "tags": tags[:25],
            "categoryId": "10",
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False, "embeddable": True},
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp, fails = None, 0
    while resp is None:
        try:
            _, resp = req.next_chunk()
        except Exception as exc:
            fails += 1
            if fails > 6:
                raise
            logger.warning("Upload retry %d: %s", fails, str(exc)[:100])
            time.sleep(5 * fails)

    vid = resp["id"]
    url = f"https://youtube.com/shorts/{vid}" if is_short else f"https://youtu.be/{vid}"
    logger.info("✅ Uploaded to YouTube: %s", url)
    if thumbnail_path and thumbnail_path.is_file():
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg")).execute()
            logger.info("🖼️ Thumbnail applied.")
        except Exception as exc:
            logger.warning("Thumbnail skipped: %s", exc)
    return url


def _notify_telegram(title: str, url: str, mode: str, dur_min: float) -> None:
    tok, cid = os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not cid:
        return
    tag = "🎛️🔥 NEON VELOCITY — Tomorrowland Mainstage Set" if mode == "long" else "🎛️⚡ NEON VELOCITY — Promo Short"
    msg = f"{tag}\n\n🎵 {title}\n⏱️ Duración: {dur_min:.1f} min\n" + (f"🔗 {url}" if url else "")
    try:
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": cid, "text": msg}, timeout=25)
    except Exception as exc:
        logger.warning("Telegram error: %s", exc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Neon Velocity — $0 Autonomous Mainstage EDM Studio")
    parser.add_argument("--mode", choices=["long", "single", "djset", "short"], default="short")
    parser.add_argument("--title", type=str, default="")
    parser.add_argument("--upload-youtube", action="store_true")
    parser.add_argument("--privacy", type=str, default=os.getenv("YOUTUBE_PRIVACY", "public"))
    args = parser.parse_args()

    t0 = time.time()
    state = _load_state()
    mode = args.mode

    if mode == "short":
        sess = _pick_published_session_for_promo(state, forced=args.title)
        if sess is None:
            logger.info("No public long Mainstage videos yet on @NeonVelocityFM -> switching to --mode single to debut first!")
            mode = "single"
            sess = _pick_session(state, forced=args.title)
    else:
        if mode == "long":
            # Auto-alternate 1 Single (3 min) -> 1 Real 4-Track DJ Set (~11 min) -> 1 Single -> ...
            mode = "djset" if state.get("last_long_type") == "single" else "single"
            logger.info("🔄 Auto-alternating long format -> %s (previous=%s)", mode.upper(), state.get("last_long_type", "none"))
        sess = _pick_session(state, forced=args.title)

    out_dir = ROOT / "output" / f"{mode}_{int(t0)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    seed = int(t0) % 100000
    bpm = int(sess.get("bpm", 128))
    slug = _slugify(sess["title"])

    ai_ht = ""
    gb_p = ROOT / "brain" / "growth_brain.json"
    if gb_p.is_file():
        try:
            rec_ht = (json.loads(gb_p.read_text(encoding="utf-8")).get("ai_recommendations") or {}).get("recommended_hashtags") or []
            ai_ht = " " + " ".join(h if str(h).startswith("#") else f"#{h}" for h in rec_ht[:4])
        except Exception:
            pass

    if mode == "single":
        audio_m4a, dur = produce_neon_single_master(out_dir / "neon_single.m4a", sess, seed)
        clips, new_clip_ids = fetch_cyberpunk_cinema_clips(sess["queries"], out_dir / "clips", 1920, 1080, count=10, exclude_ids=state.get("used_clip_ids", [])[-100:])
        state["used_clip_ids"] = (state.get("used_clip_ids", []) + new_clip_ids)[-120:]
        video_mp4, thumb_bg = render_neon_cinema_video(clips, audio_m4a, dur, out_dir / "neon_velocity_single.mp4", sess["short_hl"], 1920, 1080)
        thumb_jpg = generate_neon_thumbnail(thumb_bg, sess["short_hl"], out_dir / "thumb.jpg", mins=max(2, round(dur / 60.0)))

        yt_title = f"Neon Velocity — {sess['short_hl'].title()} (Official Mainstage EDM) 🎛️🔥"
        yt_desc = (
            f"🎛️🔥 {sess['title']} — Official Mainstage EDM Single by Neon Velocity.\n\n"
            f"100% original Tomorrowland / Big Room / Future Rave festival anthem mastered at -14 LUFS.\n\n"
            f"🎧 Studio & DJ headphones for EDM bass (eBay): https://www.ebay.com/sch/i.html?_nkw=dj+studio+headphones&mkcid=1&mkrid=711-53200-19255-0&siteid=0&campid=5338932253&customid=neon-velocity&toolid=10001&mkevt=1\n\n"
            f"🔥 Subscribe to @NeonVelocityFM for original EDM Singles & Live Festival DJ Sets.\n\n"
            f"Disclosure: When you click on links to eBay in this description and make a purchase, this channel may earn a commission through the eBay Partner Network (at no extra cost to you).\n\n"
            f"#EDM #Tomorrowland #MainstageEDM #FestivalMusic #FutureRave #NeonVelocity{ai_ht}"
        )
        tags = ["edm", "tomorrowland", "mainstage edm", "festival music", "dj tiesto style", "future rave", "big room house", "progressive house", "party music", "gym edm", "neon velocity"]
        yt_url = _upload_to_youtube(video_mp4, yt_title, yt_desc, tags, thumb_jpg, privacy=args.privacy, is_short=False) if args.upload_youtube else ""
        if args.upload_youtube and TOKEN_FILE.is_file() and not yt_url:
            raise RuntimeError("Failed uploading Mainstage EDM Single.")
        _notify_telegram(yt_title, yt_url, "long", dur / 60.0)
        _cache_track_audio_cloud(slug, audio_m4a)
        if yt_url:
            state.setdefault("published_song_urls", {})[sess["title"]] = yt_url
        try:
            from music_release_packager import publish_music_release_pack
            publish_music_release_pack(
                root_dir=ROOT, source_media=audio_m4a, title=sess["title"], artist="Neon Velocity",
                genre="Electronic", secondary_genre="EDM / Progressive House", language="English",
                instrumental=False, bpm=bpm, musical_key=str(sess.get("key", "Fm")),
                cover_source=thumb_jpg if thumb_jpg.is_file() else None,
                fallback_logo=ROOT / "assets" / "neon_cover.jpg", github_repo="HeatoX/neon-velocity-auto", max_duration_sec=200,
            )
        except Exception as _me:
            logger.warning("Music pack skipped: %s", _me)
        if sess["title"] not in state.setdefault("used_titles", []):
            state["used_titles"].append(sess["title"])
        state["last_long_type"] = "single"
    elif mode == "djset":
        # Pick 4 distinct tracks for a REAL mixed Tomorrowland DJ Set (0% loop!)
        others = [s for s in NEON_SESSIONS if s["title"] != sess["title"]]
        random.shuffle(others)
        set_tracks = [sess] + others[:3]
        audio_m4a, dur, chapters = produce_neon_dj_set_master(out_dir / "neon_djset.m4a", set_tracks, seed)
        clips, new_clip_ids = fetch_cyberpunk_cinema_clips(sess["queries"], out_dir / "clips", 1920, 1080, count=10, exclude_ids=state.get("used_clip_ids", [])[-100:])
        state["used_clip_ids"] = (state.get("used_clip_ids", []) + new_clip_ids)[-120:]
        mins_lbl = max(8, round(dur / 60.0))
        video_mp4, thumb_bg = render_neon_cinema_video(clips, audio_m4a, dur, out_dir / "neon_velocity_djset.mp4", f"{sess['short_hl']} SET", 1920, 1080)
        thumb_jpg = generate_neon_thumbnail(thumb_bg, f"{sess['short_hl']} DJ SET", out_dir / "thumb.jpg", mins=mins_lbl)

        chap_lines = "\n".join(f"{int(st // 60):02d}:{int(st % 60):02d} — {tname}" for tname, st in chapters)
        yt_title = f"{sess['short_hl'].title()} — Tomorrowland Mainstage EDM DJ Mix [{mins_lbl} Min] 🎛️🔥"
        yt_desc = (
            f"🎛️🔥 {sess['title']} — Continuous Mainstage EDM Festival DJ Set ({len(chapters)} original tracks mixed live, 0% loops).\n\n"
            f"⏱️ TRACKLIST:\n{chap_lines}\n\n"
            f"🎧 Studio & DJ headphones for EDM bass (eBay): https://www.ebay.com/sch/i.html?_nkw=dj+studio+headphones&mkcid=1&mkrid=711-53200-19255-0&siteid=0&campid=5338932253&customid=neon-velocity&toolid=10001&mkevt=1\n\n"
            f"🔥 Subscribe to @NeonVelocityFM for original EDM Singles & Festival DJ Sets.\n\n"
            f"Disclosure: When you click on links to eBay in this description and make a purchase, this channel may earn a commission through the eBay Partner Network (at no extra cost to you).\n\n"
            f"#EDM #Tomorrowland #DJMix #MainstageEDM #FestivalSet #FutureRave #NeonVelocity{ai_ht}"
        )
        tags = ["edm mix", "tomorrowland", "dj set", "mainstage edm", "festival mix", "dj tiesto style", "future rave", "gym edm mix", "party mix", "neon velocity"]
        yt_url = _upload_to_youtube(video_mp4, yt_title, yt_desc, tags, thumb_jpg, privacy=args.privacy, is_short=False) if args.upload_youtube else ""
        if args.upload_youtube and TOKEN_FILE.is_file() and not yt_url:
            raise RuntimeError("Failed uploading Mainstage DJ Set.")
        _notify_telegram(yt_title, yt_url, "long", dur / 60.0)
        _cache_track_audio_cloud(slug, audio_m4a)
        if yt_url:
            state.setdefault("published_song_urls", {})[sess["title"]] = yt_url
        if sess["title"] not in state.setdefault("used_titles", []):
            state["used_titles"].append(sess["title"])
        state["last_long_type"] = "djset"
    else:
        target_sec = 42
        pc = state.setdefault("promo_counts", {})
        variant_idx = int(pc.get(sess["title"], 0))
        cached_wav = out_dir / "cached_track.wav"
        audio_m4a = out_dir / "short_master.m4a"
        if _restore_cached_track_audio(slug, cached_wav):
            dur = _extract_best_drop_segment(cached_wav, audio_m4a, target_sec, is_short=True, variant_idx=variant_idx)
            cached_wav.unlink(missing_ok=True)
        else:
            raise RuntimeError(f"❌ ANTI-RHYTHM-CHANGE LOCK: Short for '{sess['title']}' has no cached master audio in neon-songs-audio.")

        clips, new_clip_ids = fetch_cyberpunk_cinema_clips(sess["queries"], out_dir / "clips_s", 1080, 1920, count=7, exclude_ids=state.get("used_clip_ids", [])[-100:])
        state["used_clip_ids"] = (state.get("used_clip_ids", []) + new_clip_ids)[-120:]
        video_mp4, _ = render_neon_cinema_video(clips, audio_m4a, dur, out_dir / "neon_short.mp4", sess["short_hl"], 1080, 1920)

        full_url = (state.get("published_song_urls") or {}).get(sess["title"], "")
        link_line = f"🎧 Full 30-minute Mainstage Set here 👉 {full_url}\n" if full_url else "🎧 Full 30-minute Mainstage EDM sets on @NeonVelocityFM.\n"
        yt_title = f"{sess['short_hl'].title()} — Mainstage EDM Drop 🎛️🔥 #EDM #Tomorrowland #Shorts"
        yt_desc = (
            f"🎛️🔥 Festival Mainstage Drop: {sess['short_hl'].title()}.\n"
            f"{link_line}\n"
            f"#EDM #Tomorrowland #Mainstage #FestivalDrop #FutureRave #NeonVelocity #Shorts{ai_ht}"
        )
        tags = ["edm", "tomorrowland", "mainstage edm", "festival drop", "dj tiesto vibe", "future rave", "neon velocity", "shorts"]
        yt_url = _upload_to_youtube(video_mp4, yt_title, yt_desc, tags, None, privacy=args.privacy, is_short=True) if args.upload_youtube else ""
        if args.upload_youtube and TOKEN_FILE.is_file() and not yt_url:
            raise RuntimeError("Failed uploading Promo Short.")
        _notify_telegram(yt_title, yt_url, "short", dur / 60.0)
        pc = state.setdefault("promo_counts", {})
        pc[sess["title"]] = int(pc.get(sess["title"], 0)) + 1

    state["total_published"] = int(state.get("total_published", 0)) + 1
    _save_state(state)
    logger.info("✨ Neon Velocity %s complete in %.1fs", mode, time.time() - t0)


if __name__ == "__main__":
    main()
