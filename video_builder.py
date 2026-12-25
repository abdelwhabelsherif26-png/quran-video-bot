"""FFmpeg compositor that merges nature video, Arabic PNG overlays, and ORIGINAL audio."""

from __future__ import annotations

import subprocess
from pathlib import Path

from aligner import get_audio_codec
from config import VideoProfile
from renderer import OverlayCard


def _compose_chunk(
    bg_video: Path,
    audio_source: Path,
    scrim_png: Path,
    frame_png: Path,
    cards: list[OverlayCard],
    profile: VideoProfile,
    total_duration: float,
    output_path: Path,
    fade_sec: float = 0.45,
    apply_base_layers: bool = True,
) -> Path:
    """Build and execute a single FFmpeg filtergraph preserving the original audio."""
    w, h, fps = profile.width, profile.height, profile.fps

    # Inputs:
    # 0 = background video (looped infinitely, cut to total_duration)
    # 1 = original recitation audio/video source (audio stream ONLY)
    # 2 = gradient scrim PNG
    # 3 = static header/footer PNG
    # 4.. = timed ayah card PNGs
    cmd: list[str] = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-stream_loop",
        "-1",
        "-i",
        str(bg_video),
        "-i",
        str(audio_source),
        "-i",
        str(scrim_png),
        "-i",
        str(frame_png),
    ]

    for card in cards:
        dur = max(0.35, card.end - card.start)
        cmd.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(card.image_path)])

    if apply_base_layers:
        filters: list[str] = [
            # Scale & center-crop nature video cleanly to target aspect ratio, slight warm calm darken
            (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h},fps={fps},eq=saturation=0.92:brightness=-0.04,"
                f"setsar=1,format=yuv420p[bg]"
            ),
            "[bg][2:v]overlay=0:0:shortest=0[bg_scrim]",
            "[bg_scrim][3:v]overlay=0:0:shortest=0[base0]",
        ]
    else:
        filters = [f"[0:v]fps={fps},setsar=1,format=yuv420p[base0]"]

    prev_label = "base0"
    for idx, card in enumerate(cards):
        in_idx = 4 + idx
        dur = max(0.35, card.end - card.start)
        actual_fade = min(fade_sec, dur * 0.30)
        fade_out_start = max(0.0, dur - actual_fade)
        card_label = f"card{idx}"
        out_label = f"base{idx + 1}"

        filters.append(
            f"[{in_idx}:v]format=yuva420p,"
            f"fade=t=in:st=0:d={actual_fade:.3f}:alpha=1,"
            f"fade=t=out:st={fade_out_start:.3f}:d={actual_fade:.3f}:alpha=1,"
            f"setpts=PTS-STARTPTS+{card.start:.3f}/TB[{card_label}]"
        )
        filters.append(
            f"[{prev_label}][{card_label}]overlay=0:0:eof_action=pass:"
            f"enable='between(t,{card.start:.3f},{card.end:.3f})'[{out_label}]"
        )
        prev_label = out_label

    # Keep final video sharp and web/mobile compatible (yuv420p + faststart)
    filters.append(f"[{prev_label}]format=yuv420p[vout]")

    # Copy original audio stream untouched when mp4-compatible; otherwise encode cleanly
    codec = get_audio_codec(audio_source)
    if codec in {"aac", "mp3", "alac"}:
        audio_args = ["-c:a", "copy"]
    else:
        audio_args = ["-c:a", "aac", "-b:a", "192k"]

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[vout]",
            "-map",
            "1:a:0",
            "-t",
            f"{total_duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            *audio_args,
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    subprocess.run(cmd, check=True)
    return output_path


def build_video(
    bg_video: Path,
    audio_source: Path,
    scrim_png: Path,
    frame_png: Path,
    cards: list[OverlayCard],
    profile: VideoProfile,
    total_duration: float,
    output_path: Path,
    max_cards_per_pass: int = 20,
) -> Path:
    """Render final MP4. Automatically batches overlays for very long surahs."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if len(cards) <= max_cards_per_pass:
        return _compose_chunk(
            bg_video=bg_video,
            audio_source=audio_source,
            scrim_png=scrim_png,
            frame_png=frame_png,
            cards=cards,
            profile=profile,
            total_duration=total_duration,
            output_path=output_path,
            apply_base_layers=True,
        )

    # Multi-pass compositing avoids exceeding OS open-file / FFmpeg filter limits on long surahs
    work_dir = output_path.parent / f".passes_{output_path.stem}"
    work_dir.mkdir(parents=True, exist_ok=True)
    current_bg = bg_video

    for pass_idx in range(0, len(cards), max_cards_per_pass):
        batch = cards[pass_idx : pass_idx + max_cards_per_pass]
        is_last = pass_idx + max_cards_per_pass >= len(cards)
        pass_out = output_path if is_last else work_dir / f"pass_{pass_idx}.mp4"
        _compose_chunk(
            bg_video=current_bg,
            audio_source=audio_source,
            scrim_png=scrim_png,
            frame_png=frame_png,
            cards=batch,
            profile=profile,
            total_duration=total_duration,
            output_path=pass_out,
            apply_base_layers=(pass_idx == 0),
        )
        current_bg = pass_out

    return output_path
