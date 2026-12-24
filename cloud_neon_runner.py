"""Neon Velocity (@NeonVelocityFM) — Autonomous $0 Cyberpunk / Synthwave / Phonk Cloud Runner."""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from sessions_catalog import NEON_SESSIONS
from synthwave_engine import (
    fetch_cyberpunk_cinema_clips,
    generate_neon_thumbnail,
    produce_neon_audio_master,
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
    return {"used_titles": [], "total_published": 0}


def _save_state(state: Dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _pick_session(state: Dict[str, Any], forced: str = "") -> Dict[str, Any]:
    if forced:
        return {"vibe": "night_drive", "bpm": 118, "key": "Fm", "title": forced, "short_hl": forced[:24], "queries": ["cyberpunk city night car", "neon rain street", "sports car night"]}
    used = {u.lower().strip() for u in state.get("used_titles", [])}
    fresh = [s for s in NEON_SESSIONS if s["title"].lower().strip() not in used] or NEON_SESSIONS
    try:
        gb_p = ROOT / "brain" / "growth_brain.json"
        if gb_p.is_file():
            rec = json.loads(gb_p.read_text(encoding="utf-8")).get("ai_recommendations") or {}
            win = {w.lower() for s in (rec.get("topics_to_double_down") or []) for w in re.findall(r"[a-zA-Z]{4,}", str(s))}
            bad = {w.lower() for s in (rec.get("angles_to_avoid") or []) for w in re.findall(r"[a-zA-Z]{4,}", str(s))}
            if win or bad:
                scored = []
                for item in fresh:
                    tw = {w.lower() for w in re.findall(r"[a-zA-Z]{4,}", f"{item['title']} {item['vibe']}")}
                    scored.append((max(0.2, 1.0 + 2.2 * len(tw & win) - 0.8 * len(tw & bad)), item))
                scored.sort(key=lambda x: x[0], reverse=True)
                top = scored[:5]
                return random.choices([x[1] for x in top], weights=[x[0] for x in top], k=1)[0]
    except Exception:
        pass
    return random.choice(fresh)


def _upload_to_youtube(video_path: Path, title: str, description: str, tags: List[str], thumbnail_path: Optional[Path] = None, privacy: str = "public") -> str:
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
            "categoryId": "10",  # Music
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
    url = f"https://youtu.be/{vid}"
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
    tag = "🏎️⚡ NEON VELOCITY — Synthwave Night Drive Mix" if mode == "long" else "🏎️🔥 NEON VELOCITY — Cyberpunk Short"
    msg = f"{tag}\n\n🎵 {title}\n⏱️ Duración: {dur_min:.1f} min\n" + (f"🔗 {url}" if url else "")
    try:
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": cid, "text": msg}, timeout=25)
    except Exception as exc:
        logger.warning("Telegram error: %s", exc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Neon Velocity — $0 Autonomous Synthwave & Phonk Studio")
    parser.add_argument("--mode", choices=["long", "short"], default="short")
    parser.add_argument("--title", type=str, default="")
    parser.add_argument("--upload-youtube", action="store_true")
    parser.add_argument("--privacy", type=str, default=os.getenv("YOUTUBE_PRIVACY", "public"))
    args = parser.parse_args()

    t0 = time.time()
    state = _load_state()
    sess = _pick_session(state, forced=args.title)
    out_dir = ROOT / "output" / f"{args.mode}_{int(t0)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    seed = int(t0) % 100000
    bpm = int(sess.get("bpm", 118))

    ai_ht = ""
    gb_p = ROOT / "brain" / "growth_brain.json"
    if gb_p.is_file():
        try:
            rec_ht = (json.loads(gb_p.read_text(encoding="utf-8")).get("ai_recommendations") or {}).get("recommended_hashtags") or []
            ai_ht = " " + " ".join(h if str(h).startswith("#") else f"#{h}" for h in rec_ht[:4])
        except Exception:
            pass

    if args.mode == "long":
        target_sec = 30 * 60  # 30-min Mainstage EDM / Tomorrowland Festival Set
        audio_m4a, dur = produce_neon_audio_master(out_dir / "neon_master.m4a", target_sec, sess, seed, is_short=False)
        clips = fetch_cyberpunk_cinema_clips(sess["queries"], out_dir / "clips", 1920, 1080, count=8)
        video_mp4, thumb_bg = render_neon_cinema_video(clips, audio_m4a, dur, out_dir / "neon_velocity_30m.mp4", sess["short_hl"], 1920, 1080)
        thumb_jpg = generate_neon_thumbnail(thumb_bg, sess["short_hl"], out_dir / "thumb.jpg", mins=30)

        yt_title = f"{sess['title'][:86]} [30 Min]"
        yt_desc = (
            f"🎛️🔥 {sess['title']}\n\n"
            f"30 minutes of high-energy Mainstage EDM, Festival Progressive House & Future Rave mastered at -14 LUFS — Tomorrowland & DJ Tiësto mainstage energy.\n\n"
            f"⏱️ SET CHAPTERS:\n"
            f"00:00 I. Mainstage Intro & Laser Build-Up\n"
            f"06:00 II. Festival Anthem Drop\n"
            f"12:00 III. Peak Hour Future Rave\n"
            f"18:00 IV. Euphoric Stadium Climax\n"
            f"24:00 V. Closing Fireworks Finale\n\n"
            f"🔥 Subscribe to @NeonVelocityFM for weekly 1080p Mainstage EDM & Festival Sets.\n\n"
            f"#EDM #Tomorrowland #MainstageEDM #FestivalMusic #FutureRave #NeonVelocity{ai_ht}"
        )
        tags = ["edm", "tomorrowland", "mainstage edm", "festival music", "dj tiesto style", "future rave", "big room house", "progressive house", "party mix", "gym edm", "neon velocity"]
        yt_url = _upload_to_youtube(video_mp4, yt_title, yt_desc, tags, thumb_jpg, privacy=args.privacy) if args.upload_youtube else ""
        if args.upload_youtube and TOKEN_FILE.is_file() and not yt_url:
            raise RuntimeError("Failed uploading 30-min Mainstage EDM Set.")
        _notify_telegram(yt_title, yt_url, "long", dur / 60.0)
        try:
            from music_release_packager import publish_music_release_pack
            publish_music_release_pack(
                root_dir=ROOT,
                source_media=audio_m4a,
                title=sess["title"],
                artist="Neon Velocity",
                genre="Electronic",
                secondary_genre="EDM / Progressive House",
                language="English",
                instrumental=False,
                bpm=bpm,
                musical_key=str(sess.get("key", "Fm")),
                cover_source=thumb_jpg if thumb_jpg.is_file() else None,
                fallback_logo=ROOT / "assets" / "neon_cover.jpg",
                github_repo="HeatoX/neon-velocity-auto",
                max_duration_sec=200,
            )
        except Exception as _me:
            logger.warning("Music pack skipped: %s", _me)
    else:
        target_sec = 42
        audio_m4a, dur = produce_neon_audio_master(out_dir / "short_master.m4a", target_sec, sess, seed, is_short=True)
        clips = fetch_cyberpunk_cinema_clips(sess["queries"], out_dir / "clips_s", 1080, 1920, count=7)
        video_mp4, _ = render_neon_cinema_video(clips, audio_m4a, dur, out_dir / "neon_short.mp4", sess["short_hl"], 1080, 1920)

        yt_title = f"{sess['short_hl'].title()} — Mainstage EDM Drop 🎛️🔥 #EDM #Tomorrowland #Shorts"
        yt_desc = (
            f"🎛️🔥 Festival Mainstage Drop: {sess['short_hl'].title()}.\n"
            f"🎧 Full 30-minute Mainstage EDM & Future Rave sets on @NeonVelocityFM.\n\n"
            f"#EDM #Tomorrowland #Mainstage #FestivalDrop #FutureRave #NeonVelocity #Shorts{ai_ht}"
        )
        tags = ["edm", "tomorrowland", "mainstage edm", "festival drop", "dj tiesto vibe", "future rave", "neon velocity", "shorts"]
        yt_url = _upload_to_youtube(video_mp4, yt_title, yt_desc, tags, None, privacy=args.privacy) if args.upload_youtube else ""
        if args.upload_youtube and TOKEN_FILE.is_file() and not yt_url:
            raise RuntimeError("Failed uploading Cyberpunk Short.")
        _notify_telegram(yt_title, yt_url, "short", dur / 60.0)

    state.setdefault("used_titles", []).append(sess["title"])
    state["total_published"] = int(state.get("total_published", 0)) + 1
    _save_state(state)
    logger.info("✨ Neon Velocity %s complete in %.1fs", args.mode, time.time() - t0)


if __name__ == "__main__":
    main()
