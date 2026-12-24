"""Autonomous $0 Music Royalties Packager (FLAC 16-bit 44.1kHz for RouteNote + 3000x3000 Cover)."""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional

import requests
from PIL import Image, ImageOps

logger = logging.getLogger("MusicReleasePackager")
RELEASE_TAG = "music-releases"


def _clean_title(raw: str) -> str:
    s = re.sub(r"\[[^\]]*\]|\([^)]*(mix|min|official)[^)]*\)|#[^\s]+", "", raw or "", flags=re.I)
    s = re.sub(r"[^\w\s'&\-.,!?]", "", s)
    return re.sub(r"\s+", " ", s).strip(" -|—:")[:90] or "Night Drive Single"


def _slugify(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", (text or "track").strip()).strip("_")[:48] or "track"


def publish_music_release_pack(
    root_dir: Path,
    source_media: Path,
    title: str,
    artist: str,
    genre: str,
    secondary_genre: str = "Synthwave",
    language: str = "Instrumental",
    instrumental: bool = True,
    bpm: int = 118,
    musical_key: str = "Fm",
    cover_source: Optional[Path] = None,
    fallback_logo: Optional[Path] = None,
    github_repo: str = "HeatoX/neon-velocity-auto",
    max_duration_sec: int = 200,
) -> Optional[str]:
    try:
        token = os.getenv("GITHUB_TOKEN", "").strip()
        repo = os.getenv("GITHUB_REPOSITORY", "").strip() or github_repo
        if not token or not repo:
            return None

        clean_title = _clean_title(title)
        slug = _slugify(clean_title)
        date_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
        pack_dir = source_media.parent / f"_release_{slug}"
        pack_dir.mkdir(parents=True, exist_ok=True)

        # Export lossless 16-bit 44.1kHz FLAC (exact RouteNote spec, 3x smaller than WAV)
        flac_path = pack_dir / f"{slug}_16bit_44100Hz.flac"
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(source_media), "-vn"]
        if max_duration_sec > 20:
            cmd += ["-t", str(max_duration_sec), "-af", f"afade=t=in:st=0:d=1.5,afade=t=out:st={max_duration_sec-4}:d=4"]
        cmd += ["-acodec", "flac", "-sample_fmt", "s16", "-ar", "44100", "-ac", "2", str(flac_path)]
        subprocess.run(cmd, check=True, timeout=180)

        src_cov = cover_source if (cover_source and cover_source.is_file()) else fallback_logo
        cover_path = pack_dir / "cover_3000x3000.jpg"
        img = Image.open(src_cov).convert("RGB") if (src_cov and src_cov.is_file()) else Image.new("RGB", (3000, 3000), (8, 10, 20))
        ImageOps.fit(img, (3000, 3000), method=Image.Resampling.LANCZOS).save(cover_path, format="JPEG", quality=93, optimize=True)

        meta_f = pack_dir / "metadata_routenote.json"
        meta_f.write_text(json.dumps({
            "artist": artist, "track_title": clean_title, "primary_genre": genre,
            "secondary_genre": secondary_genre, "language": language, "instrumental": instrumental,
            "explicit": False, "bpm": bpm, "key": musical_key,
            "copyright": f"2026 {artist}",
        }, indent=2), encoding="utf-8")

        zip_path = pack_dir.parent / f"RELEASE_{_slugify(artist)}_{date_str}_{slug}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as zf:
            zf.write(flac_path, flac_path.name)
            zf.write(cover_path, cover_path.name)
            zf.write(meta_f, meta_f.name)

        hdrs = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        r = requests.get(f"https://api.github.com/repos/{repo}/releases/tags/{RELEASE_TAG}", headers=hdrs, timeout=25)
        rel = r.json() if r.status_code == 200 else requests.post(
            f"https://api.github.com/repos/{repo}/releases", headers=hdrs,
            json={"tag_name": RELEASE_TAG, "name": f"{artist} — RouteNote FLAC Packs", "draft": False, "prerelease": False}, timeout=25
        ).json()
        up_base = rel["upload_url"].split("{")[0]
        with open(zip_path, "rb") as fh:
            up = requests.post(f"{up_base}?name={zip_path.name}", headers={**hdrs, "Content-Type": "application/zip"}, data=fh, timeout=240)
        up.raise_for_status()
        zip_url = up.json()["browser_download_url"]

        tok_tg, cid_tg = os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if tok_tg and cid_tg:
            msg = (
                f"💿⚡ PACK ROUTENOTE LISTO ({artist})\n\n"
                f"🎵 Single: {clean_title} (FLAC 16-bit + Portada 3000x3000)\n"
                f"⬇️ Descargar: {zip_url}"
            )
            requests.post(f"https://api.telegram.org/bot{tok_tg}/sendMessage", json={"chat_id": cid_tg, "text": msg}, timeout=20)
        return zip_url
    except Exception as exc:
        logger.warning("Music pack skipped: %s", exc)
        return None
