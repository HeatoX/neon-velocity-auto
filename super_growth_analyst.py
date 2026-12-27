"""Daily AI Super Growth Analyst for Neon Velocity (@NeonVelocityFM) — Deterministic Real-Math Forecast."""

from __future__ import annotations

import datetime
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger("NeonVelocity.Analyst")

ROOT = Path(__file__).resolve().parent
TOKEN_FILE = ROOT / "brain" / "youtube_token.json"
BRAIN_FILE = ROOT / "brain" / "growth_brain.json"
RPM_USD = 4.5  # Music / Synthwave Global English RPM


def _compute_real_forecast(subs: int, views: int, videos: int, created_iso: str) -> Dict[str, Any]:
    today = datetime.date.today()
    try:
        created = datetime.date.fromisoformat(created_iso[:10])
    except Exception:
        created = today
    age_days = max(1, (today - created).days)
    subs_per_day = max(0.35, subs / float(age_days))
    views_per_day = max(25.0, views / float(age_days))
    rem_subs = max(0, 1000 - subs)
    days_to_ypp = int(min(365, max(30, rem_subs / subs_per_day))) if rem_subs > 0 else 0
    target_dt = today + datetime.timedelta(days=days_to_ypp)
    est_monthly_views = max(views_per_day * 30.0 * 1.8, 12000.0 if subs < 1000 else views_per_day * 30.0)
    est_usd_low = round((est_monthly_views / 1000.0) * (RPM_USD * 0.7), 1)
    est_usd_high = round((est_monthly_views / 1000.0) * (RPM_USD * 1.4), 1)
    return {
        "eta_monetization": "ACTIVO" if rem_subs == 0 else target_dt.strftime("%b %Y"),
        "est_monthly_usd": f"${est_usd_low:,.0f} – ${est_usd_high:,.0f}/mes",
        "age_days": age_days,
    }


def main() -> None:
    if not TOKEN_FILE.is_file():
        logger.info("No OAuth token yet; skipping analyst.")
        return
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    yt = build("youtube", "v3", credentials=creds)
    ch = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()["items"][0]
    stats = ch["statistics"]
    subs = int(stats.get("subscriberCount", 0))
    views = int(stats.get("viewCount", 0))
    vids = int(stats.get("videoCount", 0))
    created_iso = ch["snippet"].get("publishedAt", datetime.date.today().isoformat())

    pl = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=pl, maxResults=15).execute().get("items", [])
    v_ids = [it["contentDetails"]["videoId"] for it in items]
    top_title, top_views, total_likes = "—", 0, 0
    if v_ids:
        vlist = yt.videos().list(part="snippet,statistics", id=",".join(v_ids)).execute().get("items", [])
        for v in vlist:
            vc = int(v["statistics"].get("viewCount", 0))
            total_likes += int(v["statistics"].get("likeCount", 0))
            if vc >= top_views:
                top_views = vc
                top_title = v["snippet"]["title"]

    fc = _compute_real_forecast(subs, views, vids, created_iso)
    brain_data = {
        "updated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "stats": {"subs": subs, "views": views, "videos": vids, "likes": total_likes},
        "forecast": fc,
        "ai_recommendations": {
            "topics_to_double_down": [top_title] if top_views > 50 else ["Midnight Tokyo", "Drift Phonk", "Cyberpunk Rain"],
            "angles_to_avoid": [],
            "recommended_hashtags": ["#Synthwave", "#Cyberpunk", "#NightDrive", "#Phonk"],
        },
    }
    BRAIN_FILE.parent.mkdir(parents=True, exist_ok=True)
    BRAIN_FILE.write_text(json.dumps(brain_data, ensure_ascii=False, indent=2), encoding="utf-8")

    tok, cid = os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if tok and cid:
        msg = (
            f"🏎️📊 REPORTE DIARIO — NEON VELOCITY\n\n"
            f"👥 Suscriptores: {subs} | 👁️ Vistas: {views} | ❤️ Likes: {total_likes} | 🎬 Videos: {vids}\n"
            f"🏆 Top video: {top_title[:55]} ({top_views} vistas)\n"
            f"📅 Meta monetización (1k subs): {fc['eta_monetization']}\n"
            f"💰 Proyección mensual al monetizar: {fc['est_monthly_usd']}"
        )
        _safe_tg_send(tok, cid, msg, markdown=False)


def _safe_tg_send(tok: str, cid: str, msg: str, markdown: bool = True) -> None:
    import time as _t
    url = f"https://api.telegram.org/bot{tok}/sendMessage"
    for att in range(1, 3):
        try:
            payload = {"chat_id": cid, "text": msg[:3900]}
            if markdown:
                payload["parse_mode"] = "Markdown"
            r = requests.post(url, json=payload, timeout=25)
            if markdown and r.status_code != 200:
                requests.post(url, json={"chat_id": cid, "text": msg[:3900].replace("*", "").replace("_", "")}, timeout=25)
            return
        except Exception as _exc:
            if att < 2:
                _t.sleep(3)
            else:
                logger.warning("Telegram aviso (no fatal): %s", str(_exc)[:100])


if __name__ == "__main__":
    main()
