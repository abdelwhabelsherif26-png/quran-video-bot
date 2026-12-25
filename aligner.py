"""Audio duration probing and Ayah timestamp alignment.

Three timing strategies (chosen automatically or explicitly):
1. `manual`: Load user-edited timestamps from a JSON file (`--timings`).
2. `whisper`: Use local `faster-whisper` (if installed) to transcribe word timestamps,
   then align them monotonically against verified normalized Quran text.
   NOTE: The displayed text is NEVER taken from Whisper — only timestamps!
3. `silence` / `even`: Detect recitation pauses via FFmpeg `silencedetect` and snap
   boundaries weighted by each ayah's spoken length, falling back to proportional timing.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from pathlib import Path

from config import WHISPER_MODEL_SIZE
from quran_text import Ayah, normalize_arabic


@dataclass
class TimedAyah:
    """An exact Quran Ayah paired with start/end timestamps (seconds)."""

    surah: int
    number_in_surah: int
    surah_name_ar: str
    text_uthmani: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.2, self.end - self.start)


def get_media_duration(media_path: Path) -> float:
    """Return total duration of a video or audio file in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(proc.stdout.strip())


def has_audio_stream(media_path: Path) -> bool:
    """Return True if the media file contains at least one audio stream."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a",
        "-show_entries",
        "stream=codec_name",
        "-of",
        "csv=p=0",
        str(media_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return bool(proc.stdout.strip())


def get_audio_codec(media_path: Path) -> str:
    """Return codec name of the first audio stream (e.g., 'aac', 'mp3', 'opus')."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=codec_name",
        "-of",
        "csv=p=0",
        str(media_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return proc.stdout.strip().lower()


def detect_pauses(
    media_path: Path, noise_db: float = -35.0, min_silence_sec: float = 0.45
) -> list[tuple[float, float]]:
    """Detect silent pauses (start, end) using FFmpeg silencedetect."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-i",
        str(media_path),
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence_sec}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    stderr = proc.stderr

    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", stderr)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", stderr)]
    pauses: list[tuple[float, float]] = []
    for idx, s in enumerate(starts):
        if idx < len(ends) and ends[idx] > s:
            pauses.append((s, ends[idx]))
    return pauses


def _word_weights(ayahs: list[Ayah]) -> list[float]:
    """Estimate relative recitation time per ayah from its Arabic character length."""
    weights: list[float] = []
    for a in ayahs:
        # Count letters excluding spaces so longer verses naturally get more time
        letters = len(a.text_simple.replace(" ", ""))
        weights.append(max(4.0, float(letters)))
    return weights


def _align_proportional(
    ayahs: list[Ayah], total_duration: float, lead_in: float = 0.35, lead_out: float = 0.35
) -> list[TimedAyah]:
    """Distribute total duration across ayahs proportionally by letter count."""
    usable = max(1.0, total_duration - lead_in - lead_out)
    weights = _word_weights(ayahs)
    total_w = sum(weights)
    timed: list[TimedAyah] = []
    cursor = lead_in
    for idx, (ayah, w) in enumerate(zip(ayahs, weights)):
        seg = usable * (w / total_w)
        end = total_duration - lead_out if idx == len(ayahs) - 1 else cursor + seg
        timed.append(
            TimedAyah(
                surah=ayah.surah,
                number_in_surah=ayah.number_in_surah,
                surah_name_ar=ayah.surah_name_ar,
                text_uthmani=ayah.text_uthmani,
                start=round(cursor, 2),
                end=round(max(cursor + 0.5, end), 2),
            )
        )
        cursor = end
    return timed


def _align_with_pauses(
    media_path: Path, ayahs: list[Ayah], total_duration: float
) -> list[TimedAyah]:
    """Snap proportional boundaries onto nearby silence pauses detected in the recitation."""
    if len(ayahs) == 1:
        return _align_proportional(ayahs, total_duration, lead_in=0.25, lead_out=0.25)

    pauses = detect_pauses(media_path)
    if not pauses:
        return _align_proportional(ayahs, total_duration)

    # Trim leading/trailing silence if clearly present
    lead_in = 0.25
    lead_out = 0.25
    internal_pauses: list[float] = []
    for p_start, p_end in pauses:
        mid = (p_start + p_end) / 2.0
        if p_start <= 0.25 and p_end < total_duration * 0.25:
            lead_in = max(lead_in, min(p_end, 4.0))
        elif p_end >= total_duration - 0.35 and p_start > total_duration * 0.75:
            lead_out = max(lead_out, min(total_duration - p_start, 4.0))
        else:
            internal_pauses.append(mid)

    usable = max(1.0, total_duration - lead_in - lead_out)
    weights = _word_weights(ayahs)
    total_w = sum(weights)

    # Expected boundary positions (n - 1 boundaries)
    targets: list[float] = []
    acc = lead_in
    for w in weights[:-1]:
        acc += usable * (w / total_w)
        targets.append(acc)

    # Pick best monotonic pause close to each expected boundary
    chosen: list[float] = []
    min_pos = lead_in + 0.8
    used_indices: set[int] = set()
    for target in targets:
        best_idx = None
        best_dist = float("inf")
        max_window = max(2.0, usable / (len(ayahs) * 1.4))
        for idx, p_mid in enumerate(internal_pauses):
            if idx in used_indices or p_mid <= min_pos:
                continue
            dist = abs(p_mid - target)
            if dist <= max_window and dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx is not None:
            boundary = internal_pauses[best_idx]
            used_indices.add(best_idx)
        else:
            boundary = max(min_pos, target)
        chosen.append(boundary)
        min_pos = boundary + 0.8

    boundaries = [lead_in, *chosen, max(min_pos, total_duration - lead_out)]
    timed: list[TimedAyah] = []
    for idx, ayah in enumerate(ayahs):
        start = boundaries[idx]
        end = boundaries[idx + 1]
        timed.append(
            TimedAyah(
                surah=ayah.surah,
                number_in_surah=ayah.number_in_surah,
                surah_name_ar=ayah.surah_name_ar,
                text_uthmani=ayah.text_uthmani,
                start=round(start, 2),
                end=round(max(start + 0.5, end), 2),
            )
        )
    return timed


def _align_words_to_ayahs(
    whisper_words: list[tuple[str, float, float]],
    ayahs: list[Ayah],
    total_duration: float,
) -> list[TimedAyah]:
    """Monotonically match Whisper word stream to verified normalized ayah word lists.

    Only timestamps come from Whisper; the text in TimedAyah is always Uthmani.
    """
    if not whisper_words:
        return _align_proportional(ayahs, total_duration)

    norm_words = [normalize_arabic(w) for w, _, _ in whisper_words]
    # Flatten to keep indices where normalized word is non-empty
    valid_words = [
        (nw, s, e) for (nw, (_, s, e)) in zip(norm_words, whisper_words) if nw
    ]
    if not valid_words:
        return _align_proportional(ayahs, total_duration)

    cursor = 0
    n_words = len(valid_words)
    timed: list[TimedAyah] = []

    for ayah_idx, ayah in enumerate(ayahs):
        ref_words = ayah.text_simple.split()
        ref_len = max(1, len(ref_words))

        if ayah_idx == len(ayahs) - 1:
            end_idx = n_words - 1
            start_t = valid_words[min(cursor, n_words - 1)][1]
            end_t = valid_words[end_idx][2]
        else:
            # Search window around expected span
            min_end = min(n_words - 1, cursor + max(0, int(ref_len * 0.45) - 1))
            max_end = min(n_words - 1, cursor + max(2, int(ref_len * 1.75)))
            ref_joined = " ".join(ref_words)
            best_end = min(n_words - 1, cursor + ref_len - 1)
            best_score = -1.0

            for cand_end in range(min_end, max_end + 1):
                cand_joined = " ".join(w for w, _, _ in valid_words[cursor : cand_end + 1])
                score = SequenceMatcher(None, ref_joined, cand_joined).ratio()
                if score > best_score:
                    best_score = score
                    best_end = cand_end

            start_t = valid_words[min(cursor, n_words - 1)][1]
            end_t = valid_words[best_end][2]
            cursor = min(n_words - 1, best_end + 1)

        if timed and start_t < timed[-1].end:
            start_t = timed[-1].end
        end_t = max(start_t + 0.5, min(total_duration, end_t))
        timed.append(
            TimedAyah(
                surah=ayah.surah,
                number_in_surah=ayah.number_in_surah,
                surah_name_ar=ayah.surah_name_ar,
                text_uthmani=ayah.text_uthmani,
                start=round(start_t, 2),
                end=round(end_t, 2),
            )
        )
    return timed


def _try_whisper_align(
    media_path: Path, ayahs: list[Ayah], total_duration: float, model_size: str
) -> list[TimedAyah]:
    """Align using optional faster-whisper package."""
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]

    model = WhisperModel(model_size, device="auto", compute_type="int8")
    segments, _ = model.transcribe(
        str(media_path),
        language="ar",
        word_timestamps=True,
        vad_filter=True,
        initial_prompt=" ".join(a.text_simple for a in ayahs[:3]),
    )
    words: list[tuple[str, float, float]] = []
    for seg in segments:
        for word in seg.words or []:
            words.append((word.word, float(word.start), float(word.end)))

    return _align_words_to_ayahs(words, ayahs, total_duration)


def align_ayahs(
    media_path: Path,
    ayahs: list[Ayah],
    mode: str = "auto",
    timings_file: Path | None = None,
    whisper_model: str = WHISPER_MODEL_SIZE,
) -> tuple[list[TimedAyah], str]:
    """Compute TimedAyah list and return `(timed_ayahs, method_used)`."""
    if not ayahs:
        raise ValueError("لا توجد آيات للمحاذاة.")

    if timings_file is not None:
        return load_timings(timings_file), "manual"

    total_duration = get_media_duration(media_path)

    if mode == "whisper":
        return _try_whisper_align(media_path, ayahs, total_duration, whisper_model), "whisper"

    if mode == "auto":
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            return _align_with_pauses(media_path, ayahs, total_duration), "silence"
        try:
            return _try_whisper_align(media_path, ayahs, total_duration, whisper_model), "whisper"
        except Exception:
            return _align_with_pauses(media_path, ayahs, total_duration), "silence"

    if mode == "silence":
        return _align_with_pauses(media_path, ayahs, total_duration), "silence"

    return _align_proportional(ayahs, total_duration), "even"


def save_timings(timed_ayahs: list[TimedAyah], output_path: Path) -> Path:
    """Save editable JSON timings so users can fine-tune verse sync manually."""
    payload = [asdict(item) for item in timed_ayahs]
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def load_timings(timings_path: Path) -> list[TimedAyah]:
    """Load manually adjusted TimedAyah JSON file."""
    data = json.loads(timings_path.read_text(encoding="utf-8"))
    return [TimedAyah(**item) for item in data]


def export_srt(timed_ayahs: list[TimedAyah], output_path: Path) -> Path:
    """Export SRT subtitles for archival or YouTube captions."""

    def fmt_ts(sec: float) -> str:
        ms = int(round(max(0.0, sec) * 1000))
        hrs, rem = divmod(ms, 3_600_000)
        mins, rem = divmod(rem, 60_000)
        secs, millis = divmod(rem, 1000)
        return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"

    blocks = []
    for idx, item in enumerate(timed_ayahs, start=1):
        blocks.append(f"{idx}\n{fmt_ts(item.start)} --> {fmt_ts(item.end)}\n{item.text_uthmani}\n")
    output_path.write_text("\n".join(blocks), encoding="utf-8")
    return output_path
