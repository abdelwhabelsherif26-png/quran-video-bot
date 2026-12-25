"""End-to-end orchestrator turning a recitation video/audio into a Quran nature video."""

from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from aligner import (
    TimedAyah,
    align_ayahs,
    export_srt,
    get_media_duration,
    has_audio_stream,
    save_timings,
)
from backgrounds import select_background_video
from config import (
    DEFAULT_CHANNEL_LABEL,
    DEFAULT_RECITER_LABEL,
    OUTPUT_DIR,
    PROFILES,
)
from quran_text import clean_display_surah_name, get_ayahs, parse_reference
from renderer import create_scrim_png, create_static_frame_png, render_ayah_cards
from video_builder import build_video


@dataclass
class RenderResult:
    """Artifacts produced by one pipeline run."""

    video_path: Path
    timings_path: Path
    srt_path: Path
    surah: int
    surah_name: str
    start_ayah: int
    end_ayah: int
    duration_sec: float
    alignment_method: str
    background_source: str
    card_count: int
    timed_ayahs: list[TimedAyah]


def process_recitation(
    input_media: Path,
    reference: str,
    *,
    format_name: str = "short",
    background_path: Path | None = None,
    nature_query: str | None = None,
    reciter_label: str = DEFAULT_RECITER_LABEL,
    channel_label: str = DEFAULT_CHANNEL_LABEL,
    align_mode: str = "auto",
    timings_file: Path | None = None,
    include_bismillah: bool = False,
    output_path: Path | None = None,
    allow_pexels: bool = True,
    keep_temp: bool = False,
) -> RenderResult:
    """Run the full Quran video pipeline end-to-end.

    1. Validates input media and keeps its original audio untouched.
    2. Resolves verified Uthmani Quran text from API/cache.
    3. Aligns verse timestamps (manual / whisper / silence detection / even).
    4. Renders Arabic RTL transparent PNG overlays in Amiri Quran font.
    5. Selects/fetches nature background clip.
    6. Composites everything via FFmpeg into MP4 + saves editable JSON & SRT timings.
    """
    input_media = Path(input_media).expanduser().resolve()
    if not input_media.is_file():
        raise FileNotFoundError(f"ملف التلاوة غير موجود: {input_media}")
    if not has_audio_stream(input_media):
        raise ValueError(f"الملف لا يحتوي على صوت: {input_media}")

    if format_name not in PROFILES:
        raise ValueError(f"الصيغة غير مدعومة: {format_name} (اختر short أو wide)")
    profile = PROFILES[format_name]

    ref = parse_reference(reference)
    if include_bismillah:
        from dataclasses import replace

        ref = replace(ref, include_bismillah=True)

    surah_name_api, ayahs = get_ayahs(ref)
    display_surah = clean_display_surah_name(ref.surah) or surah_name_api
    actual_start = ayahs[0].number_in_surah
    actual_end = ayahs[-1].number_in_surah
    duration = get_media_duration(input_media)

    if output_path is None:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        fname = f"surah_{ref.surah:03d}_{actual_start}-{actual_end}_{format_name}_{stamp}.mp4"
        output_path = OUTPUT_DIR / fname
    else:
        output_path = Path(output_path).expanduser().resolve()

    work_dir = Path(tempfile.mkdtemp(prefix="quran_bot_"))
    try:
        # Step 1: Align verified ayahs to recitation audio
        timed_ayahs, method_used = align_ayahs(
            media_path=input_media,
            ayahs=ayahs,
            mode=align_mode,
            timings_file=timings_file,
        )

        # Save editable timings JSON & SRT sidecars right beside the final video
        timings_path = output_path.with_suffix(".timings.json")
        srt_path = output_path.with_suffix(".srt")
        save_timings(timed_ayahs, timings_path)
        export_srt(timed_ayahs, srt_path)

        # Step 2: Render scrim, static Surah header/footer frame, and Ayah cards
        scrim_png = create_scrim_png(profile, work_dir / "scrim.png")
        frame_png = create_static_frame_png(
            profile=profile,
            surah_name=display_surah,
            reciter_label=reciter_label,
            channel_label=channel_label,
            output_path=work_dir / "frame.png",
        )
        cards = render_ayah_cards(timed_ayahs, profile, work_dir / "cards")

        # Step 3: Pick or fetch calm nature background video
        bg_video, bg_source = select_background_video(
            profile=profile,
            duration=duration,
            work_dir=work_dir,
            explicit_path=background_path,
            nature_query=nature_query,
            allow_pexels=allow_pexels,
        )

        # Step 4: Composite video preserving ORIGINAL audio
        build_video(
            bg_video=bg_video,
            audio_source=input_media,
            scrim_png=scrim_png,
            frame_png=frame_png,
            cards=cards,
            profile=profile,
            total_duration=duration,
            output_path=output_path,
        )

        return RenderResult(
            video_path=output_path,
            timings_path=timings_path,
            srt_path=srt_path,
            surah=ref.surah,
            surah_name=display_surah,
            start_ayah=actual_start,
            end_ayah=actual_end,
            duration_sec=duration,
            alignment_method=method_used,
            background_source=bg_source,
            card_count=len(cards),
            timed_ayahs=timed_ayahs,
        )
    finally:
        if not keep_temp:
            shutil.rmtree(work_dir, ignore_errors=True)
