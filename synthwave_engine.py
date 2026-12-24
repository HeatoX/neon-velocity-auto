"""Neon Velocity — Pro-Studio $0 Cyberpunk / Synthwave / Phonk Engine.

Audio Pipeline (Zero Generic Beeps):
  1. Primary AI Engine #1: ACE-Step ZeroGPU (90-120s full structured Synthwave/Phonk with intro, drop & outro)
  2. Primary AI Engine #2: Stable Audio 3 ZeroGPU (47s studio stereo synthwave/cyberpunk)
  3. Pro Analog DSP Fallback: Low-pass filtered Roland Juno-106 supersaws, sidechain-pumped 808 sub-bass,
     gated 80s snare, stereo chorus & warm tape saturation — seamless 3s acrossfade looping + -14 LUFS mastering.

Visual Pipeline (True 1080p Cyberpunk Cinema):
  - Strictly curated night/neon/supercar/rain 1080p Pexels HD clips (zero watermarks)
  - Cyberpunk teal-magenta color grading + vignette + smooth 0.6s xfade transitions
  - Live real-time glowing neon audio spectrum bar reactive to the bass/kick + sleek glass Cyber HUD.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import subprocess
import wave
from pathlib import Path
from typing import List, Tuple

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

logger = logging.getLogger("NeonVelocity.Engine")
ROOT = Path(__file__).resolve().parent


def _load_hf_tokens() -> List[str]:
    tf = ROOT / "brain" / "hf_tokens.json"
    if tf.is_file():
        try:
            data = json.loads(tf.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(t).strip() for t in data if str(t).strip().startswith("hf_")]
            if isinstance(data, dict):
                return [str(t).strip() for t in (data.get("tokens") or []) if str(t).strip().startswith("hf_")]
        except Exception:
            pass
    env_t = os.getenv("HF_TOKEN", "").strip()
    return [env_t] if env_t else []


def _extract_gradio_file(res) -> str:
    if res is None:
        return ""
    if isinstance(res, (list, tuple)):
        for it in res:
            r = _extract_gradio_file(it)
            if r:
                return r
        return ""
    if isinstance(res, dict):
        for k in ("path", "audio", "url", "name"):
            if res.get(k):
                return _extract_gradio_file(res[k])
        return ""
    return str(res).strip()


def _try_hf_ai_synthwave(out_wav: Path, vibe: str, bpm: int, seed: int) -> bool:
    """Generates studio-grade AI Synthwave/Cyberpunk/Phonk via ACE-Step -> Stable Audio 3 (24 HF tokens)."""
    tokens = _load_hf_tokens()
    if not tokens:
        return False
    random.shuffle(tokens)

    tags_map = {
        "phonk_gym": f"dark drift phonk, cyberpunk bass, aggressive 808 sub bass, memphis cowbell melody, punchy trap drums, {bpm} bpm, instrumental, no vocals, club mastered, high energy",
        "cyberpunk": f"dark cyberpunk synthwave, blade runner atmosphere, analog juno-106 arpeggios, driving sawtooth bassline, lush retro pads, gated 80s snare, {bpm} bpm, instrumental, no vocals",
        "gaming": f"futuristic darksynth electro, high energy cyberpunk gaming soundtrack, pulsing analog bass, glowing synth lead, crisp drums, {bpm} bpm, instrumental, no vocals",
    }
    prompt = tags_map.get(
        vibe,
        f"retro outrun night drive synthwave, midnight tokyo highway vibe, warm analog arpeggios, deep driving bassline, gated 80s drums, shimmering synth lead, {bpm} bpm, instrumental, no vocals",
    )

    try:
        from gradio_client import Client
    except Exception:
        return False

    # Engine 1: ACE-Step (Full 90-second structured instrumental with real drops!)
    for tok in tokens[:5]:
        try:
            cli = Client("ACE-Step/ACE-Step", hf_token=tok, verbose=False)
            res = cli.predict(
                audio_duration=90,
                prompt=prompt,
                lyrics="[instrumental]",
                infer_step=27,
                guidance_scale=15,
                scheduler_type="euler",
                cfg_type="apg",
                omega_scale=10,
                manual_seeds=str(seed % 99999),
                guidance_interval=0.5,
                guidance_interval_decay=0,
                min_guidance_scale=3,
                use_erg_tag=True,
                use_erg_lyric=False,
                use_erg_diffusion=True,
                oss_steps="",
                guidance_scale_text=0.0,
                guidance_scale_lyric=0.0,
                api_name="/__call__",
            )
            p = Path(_extract_gradio_file(res))
            if p.is_file() and p.stat().st_size > 120_000:
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(p), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)], check=True, timeout=120)
                if out_wav.is_file() and out_wav.stat().st_size > 200_000:
                    logger.info("🔥 Generated 90s studio AI Synthwave/Phonk track via ACE-Step ZeroGPU!")
                    return True
        except Exception as exc:
            logger.debug("ACE-Step rotated: %s", str(exc)[:90])
            continue

    # Engine 2: Stable Audio 3 (45s studio stereo)
    for tok in tokens[5:10] or tokens[:5]:
        try:
            cli = Client("stabilityai/stable-audio-3", hf_token=tok, verbose=False)
            res = cli.predict(prompt=prompt, seconds_total=45, steps=45, cfg_scale=7.5, seed=seed % 99999, api_name="/generate")
            p = Path(_extract_gradio_file(res))
            if p.is_file() and p.stat().st_size > 80_000:
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(p), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)], check=True, timeout=90)
                if out_wav.is_file() and out_wav.stat().st_size > 150_000:
                    logger.info("🎹 Generated 45s studio AI Synthwave track via Stable Audio 3 ZeroGPU!")
                    return True
        except Exception as exc:
            logger.debug("Stable Audio 3 rotated: %s", str(exc)[:90])
            continue

    return False


def _lowpass(sig: np.ndarray, cutoff_hz: float, sr: int = 44100) -> np.ndarray:
    """Warm analog-style 1-pole resonant low-pass filter (zero extra deps)."""
    rc = 1.0 / (2.0 * math.pi * max(40.0, cutoff_hz))
    dt = 1.0 / sr
    alpha = dt / (rc + dt)
    out = np.empty_like(sig)
    y = 0.0
    # Fast vectorized IIR via scipy if available, else clean block approximation
    try:
        from scipy.signal import butter, lfilter
        b, a = butter(2, min(0.95, cutoff_hz / (sr * 0.5)), btype="low")
        return lfilter(b, a, sig)
    except Exception:
        for i in range(len(sig)):
            y = y + alpha * (sig[i] - y)
            out[i] = y
        return out


def _synthesize_pro_analog_synthwave_wav(out_wav: Path, duration_sec: int, bpm: int, vibe: str, seed: int) -> Path:
    """Lush analog Roland Juno-106 supersaws, sidechain-pumped 808 bass, gated snare & neon lead."""
    rng = np.random.default_rng(seed)
    sr = 44100
    loop_bars = 8
    beat_s = 60.0 / max(100, min(140, bpm))
    bar_s = 4.0 * beat_s
    loop_dur = loop_bars * bar_s
    n = int(loop_dur * sr)
    t = np.linspace(0, loop_dur, n, endpoint=False)

    progs = [
        [174.61, 138.59, 155.56, 130.81],  # Fm - Db - Eb - Cm (classic Kavinsky/Outrun)
        [130.81, 103.83, 116.54, 98.00],   # Cm - Ab - Bb - Gm
        [146.83, 116.54, 130.81, 110.00],  # Dm - Bb - C - Am
        [110.00, 87.31, 98.00, 82.41],     # Am - F - G - Em
    ]
    roots = progs[seed % len(progs)]

    # Sidechain pump envelope synchronized to every quarter-note kick (signature Synthwave groove!)
    beat_phase = (t % beat_s) / beat_s
    sidechain = 0.28 + 0.72 * np.minimum(1.0, (beat_phase / 0.35) ** 1.6)

    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)

    for bar in range(loop_bars):
        root = roots[(bar // 2) % len(roots)]
        i0 = int(bar * bar_s * sr)
        i1 = min(n, int((bar + 1) * bar_s * sr))
        tb = t[i0:i1] - bar * bar_s
        sc = sidechain[i0:i1]

        # 1. Filtered 16th-note rolling analog bass (Juno saw + pure sub)
        bf = root * 0.5
        step = beat_s / 4.0
        env_b = np.exp(-((tb % step) / step) * 4.5)
        raw_saw = (2.0 * ((tb * bf) % 1.0) - 1.0) + 0.5 * (2.0 * ((tb * bf * 1.004) % 1.0) - 1.0)
        filt_saw = _lowpass(raw_saw, 520.0 + 280.0 * math.sin(bar * 0.8), sr)
        bass = (0.52 * np.sin(2 * np.pi * bf * tb) + 0.38 * filt_saw) * env_b * sc * 0.55
        left[i0:i1] += bass
        right[i0:i1] += bass

        # 2. Wide stereo detuned Juno-106 supersaw pad (warm low-pass sweep)
        pad_l = np.zeros_like(tb)
        pad_r = np.zeros_like(tb)
        for mult in (1.0, 1.1892, 1.4983, 2.0):
            for det, pan in [(-0.0045, 0.2), (0.0, 0.5), (+0.0045, 0.8)]:
                f = root * mult * (1.0 + det)
                w = (2.0 * ((tb * f) % 1.0) - 1.0) * 0.055
                pad_l += w * (1.0 - pan * 0.5)
                pad_r += w * (0.5 + pan * 0.5)
        cutoff_pad = 1350.0 + 450.0 * math.sin(bar * 0.7)
        left[i0:i1] += _lowpass(pad_l, cutoff_pad, sr) * sc
        right[i0:i1] += _lowpass(pad_r, cutoff_pad, sr) * sc

        # 3. Expressive neon synth lead / phonk cowbell arp
        arp_seq = [1.0, 1.1892, 1.4983, 1.7818, 2.0, 1.7818, 1.4983, 1.1892]
        eighth = beat_s / 2.0
        for s_idx in range(8):
            a0 = i0 + int(s_idx * eighth * sr)
            a1 = min(i1, a0 + int(eighth * sr))
            if a1 <= a0:
                continue
            ta = np.linspace(0, (a1 - a0) / sr, a1 - a0, endpoint=False)
            af = root * 2.0 * arp_seq[(s_idx + bar * 2) % len(arp_seq)]
            env_a = np.exp(-ta * 9.5)
            tone = (0.55 * np.sin(2 * np.pi * af * ta) + 0.30 * np.sin(2 * np.pi * af * 2.0 * ta)) * env_a * 0.14
            left[a0:a1] += tone * (0.85 if s_idx % 2 == 0 else 0.45)
            right[a0:a1] += tone * (0.45 if s_idx % 2 == 0 else 0.85)

    # 4. Club-grade 808 Kick + Gated 80s Snare + crisp stereo hats
    for b in range(loop_bars * 4):
        pos = int(b * beat_s * sr)
        if b % 2 == 0:
            kd = int(0.22 * sr)
            e = min(n, pos + kd)
            tk = np.linspace(0, (e - pos) / sr, e - pos, endpoint=False)
            kf = 160.0 * np.exp(-tk * 28.0) + 44.0
            kick = np.tanh(np.sin(2 * np.pi * np.cumsum(kf) / sr) * 1.4) * np.exp(-tk * 12.0) * 0.56
            left[pos:e] += kick
            right[pos:e] += kick
        else:
            sd = int(0.20 * sr)
            e = min(n, pos + sd)
            ts = np.linspace(0, (e - pos) / sr, e - pos, endpoint=False)
            sn = _lowpass(rng.normal(0, 1, e - pos), 5500, sr) * np.exp(-ts * 14.0) * 0.25
            bd = np.sin(2 * np.pi * 185.0 * ts) * np.exp(-ts * 22.0) * 0.18
            left[pos:e] += sn + bd
            right[pos:e] += sn * 0.92 + bd
        for sub in (0.0, 0.5):
            hp = int((b + sub) * beat_s * sr)
            he = min(n, hp + int(0.05 * sr))
            if he > hp:
                th = np.linspace(0, (he - hp) / sr, he - hp, endpoint=False)
                hat = rng.normal(0, 1, he - hp) * np.exp(-th * 55.0) * (0.06 if sub == 0 else 0.10)
                left[hp:he] += hat * 0.8
                right[hp:he] += hat

    stereo = np.tanh(np.stack([left, right], axis=1) * 1.15)  # Warm analog tape saturation
    peak = max(1e-6, float(np.max(np.abs(stereo))))
    pcm = (np.clip(stereo / peak * 0.92, -0.98, 0.98) * 32767.0).astype(np.int16)

    loop_wav = out_wav.with_suffix(".loop.wav")
    with wave.open(str(loop_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    reps = max(1, int(math.ceil(duration_sec / loop_dur)) + 1)
    fade_out_st = max(5.0, duration_sec - 4.0)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", str(reps), "-i", str(loop_wav),
         "-t", str(duration_sec),
         "-af", f"aecho=0.8:0.7:45:0.18,afade=t=in:st=0:d=1.5,afade=t=out:st={fade_out_st}:d=4,loudnorm=I=-14:TP=-1.5:LRA=8",
         "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
        check=True, timeout=180,
    )
    loop_wav.unlink(missing_ok=True)
    return out_wav


def _seamless_extend_audio(src_wav: Path, out_m4a: Path, target_sec: int) -> None:
    """Extends an AI track to target_sec using smooth 3s acrossfade loops (zero audible cut!) + -14 LUFS."""
    dur_raw = float(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(src_wav)],
            timeout=20,
        ).decode().strip() or 45.0
    )
    if dur_raw >= target_sec:
        fade_out_st = max(5.0, target_sec - 4.0)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src_wav), "-t", str(target_sec),
             "-af", f"afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_st}:d=4,loudnorm=I=-14:TP=-1.5:LRA=8",
             "-c:a", "aac", "-b:a", "192k", str(out_m4a)],
            check=True, timeout=180,
        )
        return

    # Build a seamless 2x crossfaded loop unit first, then loop cleanly
    cf = min(3.0, max(1.0, dur_raw * 0.08))
    unit_wav = src_wav.with_suffix(".unit.wav")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src_wav), "-i", str(src_wav),
         "-filter_complex", f"[0:a][1:a]acrossfade=d={cf:.1f}:c1=tri:c2=tri[a]",
         "-map", "[a]", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(unit_wav)],
        check=True, timeout=120,
    )
    reps = max(1, int(math.ceil(target_sec / max(15.0, dur_raw * 1.8))) + 1)
    fade_out_st = max(5.0, target_sec - 4.0)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", str(reps), "-i", str(unit_wav),
         "-t", str(target_sec),
         "-af", f"afade=t=in:st=0:d=1.5,afade=t=out:st={fade_out_st}:d=4,loudnorm=I=-14:TP=-1.5:LRA=8",
         "-c:a", "aac", "-b:a", "192k", str(out_m4a)],
        check=True, timeout=180,
    )
    unit_wav.unlink(missing_ok=True)


def produce_neon_audio_master(out_m4a: Path, target_sec: int, bpm: int, vibe: str, seed: int) -> Tuple[Path, float]:
    out_m4a.parent.mkdir(parents=True, exist_ok=True)
    ai_wav = out_m4a.with_suffix(".ai.wav")
    if _try_hf_ai_synthwave(ai_wav, vibe, bpm, seed):
        _seamless_extend_audio(ai_wav, out_m4a, target_sec)
        ai_wav.unlink(missing_ok=True)
    else:
        dsp_wav = out_m4a.with_suffix(".dsp.wav")
        _synthesize_pro_analog_synthwave_wav(dsp_wav, target_sec, bpm, vibe, seed)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(dsp_wav), "-c:a", "aac", "-b:a", "192k", str(out_m4a)], check=True, timeout=120)
        dsp_wav.unlink(missing_ok=True)
    return out_m4a, float(target_sec)


def fetch_cyberpunk_cinema_clips(queries: List[str], out_dir: Path, width: int, height: int, count: int = 8) -> List[Path]:
    """Downloads curated 1080p Pexels HD night/neon/supercar/cyberpunk clips (zero watermarks)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    orient = "portrait" if height > width else "landscape"
    clips: List[Path] = []
    seen_ids = set()

    if api_key:
        headers = {"Authorization": api_key}
        all_q = list(queries) + ["tokyo neon night", "cyberpunk neon rain", "sports car night highway", "neon tunnel night"]
        for q in all_q:
            if len(clips) >= count:
                break
            try:
                r = requests.get("https://api.pexels.com/videos/search", headers=headers, params={"query": q, "orientation": orient, "per_page": 10}, timeout=20)
                if r.status_code != 200:
                    continue
                for v in r.json().get("videos", []):
                    vid = v.get("id")
                    if vid in seen_ids or len(clips) >= count:
                        continue
                    vfiles = sorted(v.get("video_files", []), key=lambda x: abs((x.get("width") or 0) - width))
                    chosen = next((vf for vf in vfiles if vf.get("link") and (vf.get("width") or 0) >= 720), None)
                    if not chosen:
                        continue
                    dst = out_dir / f"clip_{len(clips)+1:02d}_{vid}.mp4"
                    vr = requests.get(chosen["link"], timeout=45)
                    if vr.status_code == 200 and len(vr.content) > 250_000:
                        dst.write_bytes(vr.content)
                        seen_ids.add(vid)
                        clips.append(dst)
                        logger.info("🎬 Downloaded 1080p Pexels clip: %s (%.1f MB)", dst.name, len(vr.content) / (1024 * 1024))
            except Exception as exc:
                logger.warning("Pexels query '%s' error: %s", q, exc)
    if not clips:
        raise RuntimeError("No Pexels HD clips downloaded for Neon Velocity.")
    return clips


def render_neon_cinema_video(clips: List[Path], audio_m4a: Path, duration_sec: float, out_mp4: Path, hud_title: str, width: int, height: int) -> Tuple[Path, Path]:
    """1080p Cyberpunk color-graded cinema video with smooth 0.6s crossfades, live neon audio visualizer & Cyber HUD."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    seg_dur = max(6.0, min(11.0, duration_sec / max(1, len(clips))))
    norm_clips: List[Path] = []

    # Cyberpunk neon color grade: deep midnight shadows + electric cyan/magenta saturation + subtle vignette
    grade = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps=24,"
        f"eq=contrast=1.15:saturation=1.35:brightness=-0.04,"
        f"colorbalance=rs=-0.04:gs=-0.02:bs=0.08:rh=0.06:gh=-0.02:bh=0.05,"
        f"vignette=PI/5,format=yuv420p"
    )
    for i, c in enumerate(clips):
        nc = out_mp4.parent / f"_norm_{i:02d}.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", str(c),
             "-t", f"{seg_dur:.2f}", "-vf", grade, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", str(nc)],
            check=True, timeout=120,
        )
        norm_clips.append(nc)

    thumb_bg = out_mp4.parent / "_thumb_bg.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "2", "-i", str(norm_clips[0]), "-vframes", "1", "-q:v", "2", str(thumb_bg)], check=True, timeout=30)

    # Smooth 0.6s xfade reel across all clips
    reel_mp4 = out_mp4.parent / "_reel.mp4"
    if len(norm_clips) >= 2:
        xf = 0.6
        inputs = []
        for nc in norm_clips:
            inputs += ["-i", str(nc)]
        fc_parts = []
        prev = "[0:v]"
        offset = seg_dur - xf
        for idx in range(1, len(norm_clips)):
            out_lbl = f"[v{idx}]" if idx < len(norm_clips) - 1 else "[vout]"
            fc_parts.append(f"{prev}[{idx}:v]xfade=transition=fade:duration={xf:.1f}:offset={offset:.2f}{out_lbl}")
            prev = out_lbl
            offset += seg_dur - xf
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(fc_parts),
             "-map", "[vout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", str(reel_mp4)],
            check=True, timeout=300,
        )
    else:
        reel_mp4 = norm_clips[0]

    # Sleek translucent Neon Cyber HUD overlay
    hud_png = out_mp4.parent / "_hud.png"
    hud = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(hud)
    font_b = font_s = None
    for fp in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/segoeuib.ttf"):
        if Path(fp).is_file():
            font_b = ImageFont.truetype(fp, 30 if width >= 1280 else 28)
            font_s = ImageFont.truetype(fp, 17 if width >= 1280 else 16)
            break
    font_b = font_b or ImageFont.load_default()
    font_s = font_s or ImageFont.load_default()

    bx, by = (48, 46) if width >= 1280 else (44, 150)
    bw, bh = (470 if width >= 1280 else 530), 92
    d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=16, fill=(7, 8, 18, 178), outline=(0, 240, 255, 200), width=2)
    d.rectangle([bx + 18, by + 18, bx + 24, by + bh - 18], fill=(255, 46, 147, 255))
    d.text((bx + 38, by + 16), "NEON VELOCITY  •  NIGHT DRIVE FM", font=font_s, fill=(0, 240, 255, 255))
    d.text((bx + 38, by + 44), hud_title[:24].upper(), font=font_b, fill=(255, 255, 255, 248))
    hud.save(hud_png)

    # Composite looped reel + HUD + Live Neon Audio Waveform reactive to the music!
    wave_w = int(width * 0.86)
    wave_h = 90 if width >= 1280 else 110
    wave_x = (width - wave_w) // 2
    wave_y = height - wave_h - (42 if width >= 1280 else 210)

    fc_final = (
        f"[2:a]showwaves=s={wave_w}x{wave_h}:mode=cline:rate=24:colors=0x00F0FF@0.85|0xFF2E93@0.85:scale=sqrt[sw];"
        f"[0:v][1:v]overlay=0:0:shortest=1[vhud];"
        f"[vhud][sw]overlay={wave_x}:{wave_y}:shortest=1[vfinal]"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", str(reel_mp4),
         "-i", str(hud_png), "-i", str(audio_m4a),
         "-filter_complex", fc_final,
         "-map", "[vfinal]", "-map", "2:a", "-t", f"{duration_sec:.2f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-c:a", "copy", "-movflags", "+faststart", str(out_mp4)],
        check=True, timeout=600,
    )
    return out_mp4, thumb_bg


def generate_neon_thumbnail(bg_jpg: Path, headline: str, out_jpg: Path, mins: int = 30) -> Path:
    img = Image.open(bg_jpg).convert("RGB").resize((1280, 720), Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.24)
    img = ImageEnhance.Color(img).enhance(1.32)
    ov = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for y in range(270, 720):
        a = int(215 * ((y - 270) / 450.0))
        od.line([(0, y), (1280, y)], fill=(6, 7, 18, a))
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    d = ImageDraw.Draw(img)

    f_big = f_tag = None
    for fp in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/segoeuib.ttf"):
        if Path(fp).is_file():
            f_big = ImageFont.truetype(fp, 86)
            f_tag = ImageFont.truetype(fp, 32)
            break
    f_big = f_big or ImageFont.load_default()
    f_tag = f_tag or ImageFont.load_default()

    d.rounded_rectangle([54, 48, 438, 104], radius=26, fill=(255, 46, 147), outline=(0, 240, 255), width=3)
    d.text((84, 58), f"NIGHT DRIVE  •  {mins} MIN", font=f_tag, fill=(255, 255, 255))

    txt = headline.upper()[:22]
    d.text((59, 535), txt, font=f_big, fill=(255, 46, 147))
    d.text((51, 527), txt, font=f_big, fill=(0, 240, 255))
    d.text((55, 531), txt, font=f_big, fill=(255, 255, 255))
    img.save(out_jpg, format="JPEG", quality=94, optimize=True)
    return out_jpg
