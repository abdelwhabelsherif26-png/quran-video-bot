"""Extract audio from video links (YouTube, TikTok, Reels, Facebook, etc.) via yt-dlp."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

# Match first http/https URL in a message
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)

# Safety cap for Termux / mobile rendering (15 minutes)
MAX_DURATION_SEC = 15 * 60


def extract_url_and_rest(text: str) -> tuple[str | None, str]:
    """Return `(url, remaining_text)` if an http(s) URL is found in text."""
    match = URL_RE.search(text or "")
    if not match:
        return None, (text or "").strip()

    raw_url = match.group(0).rstrip(".,;)!؟،")
    rest = (text[: match.start()] + " " + text[match.end() :]).strip()
    rest = re.sub(r"[ \t]+", " ", rest)
    rest = "\n".join(line.strip() for line in rest.splitlines() if line.strip())
    return raw_url, rest


def _get_yt_dlp_cmd() -> list[str]:
    """Invoke yt-dlp via current Python interpreter for cross-platform/Termux reliability."""
    return ["python3", "-m", "yt_dlp"]


def download_audio_from_url(
    url: str,
    output_dir: Path,
    *,
    max_duration_sec: int = MAX_DURATION_SEC,
) -> tuple[Path, str]:
    """Download best audio stream from `url` into `output_dir`.

    Returns `(audio_path, title)`.
    """
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("الرابط لازم يبدأ بـ http:// أو https://")

    output_dir.mkdir(parents=True, exist_ok=True)
    base_cmd = _get_yt_dlp_cmd()

    # Probe duration and title first without downloading huge files
    info_proc = subprocess.run(
        [
            *base_cmd,
            "--no-playlist",
            "--no-warnings",
            "--print",
            "%(duration)s\n%(title)s",
            url,
        ],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    if info_proc.returncode != 0:
        err = (info_proc.stderr or info_proc.stdout or "").strip()
        if "No module named yt_dlp" in err:
            raise RuntimeError(
                "مكتبة yt-dlp غير مثبتة. شغّل:\n"
                "pip install -U yt-dlp"
            )
        raise RuntimeError(
            "مقدرتش أفتح الرابط ده (ممكن يكون خاص أو محتاج تسجيل دخول).\n"
            "جرّب رابط عام تاني أو ابعتلي ملف الصوت مباشرة."
        )

    lines = info_proc.stdout.splitlines()
    title = lines[1].strip() if len(lines) >= 2 else ""
    try:
        duration = float(lines[0].strip()) if lines and lines[0].strip() not in ("", "NA", "None") else 0.0
    except ValueError:
        duration = 0.0

    if duration > max_duration_sec:
        mins = int(duration // 60)
        raise ValueError(
            f"الفيديو طويل ({mins} دقيقة). الحد الأقصى المسموح به على الموبايل هو {max_duration_sec // 60} دقيقة.\n"
            "قصّ المقطع أو ابعتلي ملف الصوت فقط."
        )

    out_tmpl = str(output_dir / "source.%(ext)s")
    dl_proc = subprocess.run(
        [
            *base_cmd,
            "--no-playlist",
            "--no-warnings",
            "--no-progress",
            "-f",
            "bestaudio/best",
            "-x",
            "--audio-format",
            "m4a",
            "--audio-quality",
            "0",
            "--output",
            out_tmpl,
            url,
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if dl_proc.returncode != 0:
        raise RuntimeError(
            "فشل تحميل الصوت من الرابط.\n"
            "تأكد إن الرابط شغال وعام، أو جرّب تحديث المكتبة: pip install -U yt-dlp"
        )

    audio_files = sorted(output_dir.glob("source.*"))
    if not audio_files:
        raise RuntimeError("تم التحميل لكن ملف الصوت مش موجود.")

    return audio_files[0], title
