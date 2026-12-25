"""Nature background video provider.

Priority order:
1. Explicit background file passed via CLI/API (`background_path`).
2. Local video clips inside `backgrounds/` directory (shuffled/looped cleanly).
3. Automatic HD nature stock download from Pexels API (when `PEXELS_API_KEY` is set).
4. Calm procedural animated night-to-dawn sky gradient (zero external assets needed!).
"""

from __future__ import annotations

import random
import subprocess
from pathlib import Path

import requests

from config import (
    BACKGROUNDS_DIR,
    DEFAULT_NATURE_QUERIES,
    PEXELS_API_KEY,
    PIXABAY_API_KEY,
    VideoProfile,
)

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


def list_local_backgrounds(directory: Path = BACKGROUNDS_DIR) -> list[Path]:
    """Return sorted list of video files placed in the local backgrounds folder."""
    if not directory.exists():
        return []
    return sorted(
        p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS
    )


def fetch_pixabay_nature_clip(
    profile: VideoProfile,
    query: str | None = None,
    api_key: str = PIXABAY_API_KEY,
    save_dir: Path = BACKGROUNDS_DIR,
) -> Path:
    """Download a peaceful HD nature clip from Pixabay API."""
    if not api_key:
        raise ValueError("PIXABAY_API_KEY غير مضبوط في ملف .env")

    orientation = "portrait" if profile.height > profile.width else "landscape"
    search_query = query or random.choice(DEFAULT_NATURE_QUERIES)

    resp = requests.get(
        "https://pixabay.com/api/videos/",
        params={
            "key": api_key,
            "q": search_query,
            "video_type": "film",
            "per_page": 15,
            "safesearch": "true",
        },
        timeout=25,
    )
    resp.raise_for_status()
    hits = resp.json().get("hits", [])
    if not hits:
        # Retry with a broader query if specific phrase returned empty
        resp = requests.get(
            "https://pixabay.com/api/videos/",
            params={
                "key": api_key,
                "q": "nature",
                "video_type": "film",
                "per_page": 15,
                "safesearch": "true",
            },
            timeout=25,
        )
        resp.raise_for_status()
        hits = resp.json().get("hits", [])
    if not hits:
        raise RuntimeError(f"لم يتم العثور على فيديوهات طبيعة من Pixabay لـ {search_query!r}")

    # Prefer clips matching target orientation if any exist; FFmpeg center-crops nicely either way
    if orientation == "portrait":
        matching = [
            h
            for h in hits
            if (h.get("videos", {}).get("medium", {}).get("height") or 0)
            >= (h.get("videos", {}).get("medium", {}).get("width") or 1)
        ]
    else:
        matching = [
            h
            for h in hits
            if (h.get("videos", {}).get("medium", {}).get("width") or 0)
            >= (h.get("videos", {}).get("medium", {}).get("height") or 1)
        ]
    chosen = random.choice(matching or hits)
    variants = chosen.get("videos", {})

    # Pick medium/large MP4 >= 720px without pulling giant slow 4K files on mobile
    candidates = []
    for key in ("medium", "large", "small"):
        info = variants.get(key) or {}
        url = info.get("url")
        width = info.get("width") or 0
        if url:
            candidates.append((key, url, width))
    if not candidates:
        raise RuntimeError("لم يتم العثور على رابط فيديو صالح في رد Pixabay")

    good = [c for c in candidates if 720 <= c[2] <= 2000]
    best_url = (good[0] if good else candidates[0])[1]

    save_dir.mkdir(parents=True, exist_ok=True)
    out_path = save_dir / f"pixabay_{orientation}_{chosen['id']}.mp4"
    if not out_path.is_file():
        with requests.get(best_url, stream=True, timeout=60) as stream:
            stream.raise_for_status()
            with out_path.open("wb") as fh:
                for chunk in stream.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        fh.write(chunk)
    return out_path


def fetch_pexels_nature_clip(
    profile: VideoProfile,
    query: str | None = None,
    api_key: str = PEXELS_API_KEY,
    save_dir: Path = BACKGROUNDS_DIR,
) -> Path:
    """Download a peaceful HD nature clip from Pexels matching the video orientation."""
    if not api_key:
        raise ValueError("PEXELS_API_KEY غير مضبوط في ملف .env")

    orientation = "portrait" if profile.height > profile.width else "landscape"
    search_query = query or random.choice(DEFAULT_NATURE_QUERIES)

    resp = requests.get(
        "https://api.pexels.com/videos/search",
        headers={"Authorization": api_key},
        params={"query": search_query, "orientation": orientation, "per_page": 12},
        timeout=25,
    )
    resp.raise_for_status()
    videos = resp.json().get("videos", [])
    if not videos:
        raise RuntimeError(f"لم يتم العثور على فيديوهات طبيعة لـ {search_query!r}")

    chosen = random.choice(videos)
    files = [
        f
        for f in chosen.get("video_files", [])
        if f.get("file_type") == "video/mp4" and (f.get("width") or 0) >= 720
    ]
    if not files:
        files = chosen.get("video_files", [])

    # Prefer closest resolution >= target without downloading giant 4K files
    target_w = profile.width
    files.sort(key=lambda f: abs((f.get("width") or 0) - target_w))
    best = files[0]
    download_url = best["link"]

    save_dir.mkdir(parents=True, exist_ok=True)
    out_path = save_dir / f"pexels_{orientation}_{chosen['id']}.mp4"
    if not out_path.is_file():
        with requests.get(download_url, stream=True, timeout=60) as stream:
            stream.raise_for_status()
            with out_path.open("wb") as fh:
                for chunk in stream.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        fh.write(chunk)
    return out_path


def generate_calm_fallback_background(
    profile: VideoProfile, duration: float, output_path: Path
) -> Path:
    """Create a serene slowly shifting dusk-forest-to-indigo sky background via FFmpeg."""
    w, h, fps = profile.width, profile.height, profile.fps
    dur = max(2.0, duration)
    # FFmpeg `gradients` generates a silky moving ambient backdrop natively
    vf = (
        f"gradients=s={w}x{h}:r={fps}:duration={dur:.2f}:"
        f"c0=0x0d2238:c1=0x173c4f:c2=0x0f2e2c:c3=0x1e2c44:"
        f"speed=0.02:type=linear,format=yuv420p"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "24",
        "-t",
        f"{dur:.2f}",
        str(output_path),
    ]
    subprocess.run(cmd, check=True)
    return output_path


def select_background_video(
    profile: VideoProfile,
    duration: float,
    work_dir: Path,
    explicit_path: Path | None = None,
    nature_query: str | None = None,
    allow_pexels: bool = True,
) -> tuple[Path, str]:
    """Return `(background_video_path, source_label)`."""
    if explicit_path is not None:
        if not explicit_path.is_file():
            raise FileNotFoundError(f"ملف الخلفية غير موجود: {explicit_path}")
        return explicit_path, "custom"

    local_clips = list_local_backgrounds()
    custom_clips = [
        p
        for p in local_clips
        if not p.name.startswith("pexels_") and not p.name.startswith("pixabay_")
    ]
    if custom_clips:
        return random.choice(custom_clips), "local"

    orientation = "portrait" if profile.height > profile.width else "landscape"
    cached_stock = [
        p
        for p in local_clips
        if p.name.startswith(f"pixabay_{orientation}_")
        or p.name.startswith(f"pexels_{orientation}_")
    ]

    if allow_pexels and PIXABAY_API_KEY:
        try:
            clip = fetch_pixabay_nature_clip(profile, query=nature_query)
            return clip, "pixabay"
        except Exception as exc:
            print(f"[backgrounds] Pixabay download failed: {exc}")

    if allow_pexels and PEXELS_API_KEY:
        try:
            clip = fetch_pexels_nature_clip(profile, query=nature_query)
            return clip, "pexels"
        except Exception as exc:
            print(f"[backgrounds] Pexels download failed: {exc}")

    if cached_stock:
        return random.choice(cached_stock), "stock-cached"
    if local_clips:
        return random.choice(local_clips), "local"

    fallback = work_dir / "ambient_nature_bg.mp4"
    generate_calm_fallback_background(profile, duration=min(duration, 18.0), output_path=fallback)
    return fallback, "ambient-fallback"
