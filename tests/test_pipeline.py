"""Unit and end-to-end tests for Quran Video Bot."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aligner import _align_words_to_ayahs, get_media_duration, has_audio_stream  # noqa: E402
from config import PROFILES  # noqa: E402
from pipeline import process_recitation  # noqa: E402
from quran_text import (  # noqa: E402
    Ayah,
    _strip_leading_bismillah,
    normalize_arabic,
    parse_reference,
    save_local_cache,
)
from telegram_bot import _parse_caption  # noqa: E402


def test_parse_references() -> None:
    r1 = parse_reference("18:1-5")
    assert (r1.surah, r1.start_ayah, r1.end_ayah) == (18, 1, 5)

    r2 = parse_reference("الكهف 1-5")
    assert (r2.surah, r2.start_ayah, r2.end_ayah) == (18, 1, 5)

    r3 = parse_reference("سورة الإخلاص")
    assert (r3.surah, r3.start_ayah, r3.end_ayah) == (112, 1, None)

    r4 = parse_reference("الاخلاص ١ إلى ٤")
    assert (r4.surah, r4.start_ayah, r4.end_ayah) == (112, 1, 4)

    r5 = parse_reference("الفاتحة 7")
    assert (r5.surah, r5.start_ayah, r5.end_ayah) == (1, 7, 7)

    r6 = parse_reference("تبارك 1-3")
    assert (r6.surah, r6.start_ayah, r6.end_ayah) == (67, 1, 3)


def test_telegram_caption_parser() -> None:
    ref, fmt, reciter = _parse_caption("الكهف 1-5 | الشيخ مشاري العفاسي")
    assert ref == "الكهف 1-5"
    assert fmt == "short"
    assert reciter == "الشيخ مشاري العفاسي"

    ref2, fmt2, reciter2 = _parse_caption("112:1-4 wide")
    assert ref2 == "112:1-4"
    assert fmt2 == "wide"


def test_bismillah_stripping_and_normalization() -> None:
    raw = "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ قُلْ هُوَ ٱللَّهُ أَحَدٌ"
    assert _strip_leading_bismillah(raw, surah=112, ayah_num=1) == "قُلْ هُوَ ٱللَّهُ أَحَدٌ"
    assert _strip_leading_bismillah(raw, surah=1, ayah_num=1) == raw
    assert normalize_arabic("إِذَا جَآءَ نَصْرُ ٱللَّهِ") == "اذا جاء نصر الله"


def test_whisper_alignment_keeps_uthmani_text() -> None:
    ayahs = [
        Ayah(112, 1, "قُلْ هُوَ ٱللَّهُ أَحَدٌ", "قل هو الله احد", "سورة الإخلاص"),
        Ayah(112, 2, "ٱللَّهُ ٱلصَّمَدُ", "الله الصمد", "سورة الإخلاص"),
    ]
    # Deliberately noisy ASR words — output text MUST remain exact Uthmani
    words = [
        ("قل", 0.2, 0.7),
        ("هوا", 0.7, 1.1),
        ("الله", 1.1, 1.8),
        ("احد", 1.8, 2.4),
        ("الله", 2.9, 3.6),
        ("الصمد", 3.6, 4.5),
    ]
    timed = _align_words_to_ayahs(words, ayahs, total_duration=5.0)
    assert len(timed) == 2
    assert timed[0].text_uthmani == "قُلْ هُوَ ٱللَّهُ أَحَدٌ"
    assert timed[1].text_uthmani == "ٱللَّهُ ٱلصَّمَدُ"
    assert timed[0].start < timed[0].end <= timed[1].start < timed[1].end


def _seed_ikhlas_cache() -> None:
    save_local_cache(
        112,
        "quran-uthmani",
        {
            "number": 112,
            "name": "سُورَةُ الإِخْلَاصِ",
            "ayahs": [
                {"numberInSurah": 1, "text": "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ قُلْ هُوَ ٱللَّهُ أَحَدٌ"},
                {"numberInSurah": 2, "text": "ٱللَّهُ ٱلصَّمَدُ"},
                {"numberInSurah": 3, "text": "لَمْ يَلِدْ وَلَمْ يُولَدْ"},
                {"numberInSurah": 4, "text": "وَلَمْ يَكُن لَّهُۥ كُفُوًا أَحَدٌۢ"},
            ],
        },
    )
    save_local_cache(
        112,
        "quran-simple-clean",
        {
            "number": 112,
            "name": "سورة الإخلاص",
            "ayahs": [
                {"numberInSurah": 1, "text": "قل هو الله احد"},
                {"numberInSurah": 2, "text": "الله الصمد"},
                {"numberInSurah": 3, "text": "لم يلد ولم يولد"},
                {"numberInSurah": 4, "text": "ولم يكن له كفوا احد"},
            ],
        },
    )


def _create_dummy_audio_video(path: Path, duration: float = 10.0) -> Path:
    # Synthesize gentle AAC audio with silent pauses to exercise silence detection
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=320x240:r=24",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=220:sample_rate=44100",
        "-af",
        "volume='if(between(t,2.2,2.8)+between(t,4.7,5.3)+between(t,7.1,7.7),0,0.08)':eval=frame",
        "-t",
        f"{duration:.2f}",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(path),
    ]
    subprocess.run(cmd, check=True)
    return path


def test_end_to_end_render_both_formats() -> None:
    _seed_ikhlas_cache()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        sample_in = _create_dummy_audio_video(tmp_dir / "sample_recit.mp4", duration=10.0)

        for fmt in ("short", "wide"):
            out_mp4 = ROOT / "output" / f"demo_ikhlas_{fmt}.mp4"
            res = process_recitation(
                sample_in,
                "الإخلاص 1-4",
                format_name=fmt,
                reciter_label="تلاوة تجريبية",
                channel_label="قناة القرآن الكريم",
                output_path=out_mp4,
                allow_pexels=False,
            )
            assert res.video_path.is_file()
            assert res.video_path.stat().st_size > 10_000
            assert res.timings_path.is_file()
            assert res.srt_path.is_file()
            assert has_audio_stream(res.video_path)
            out_dur = get_media_duration(res.video_path)
            assert abs(out_dur - 10.0) < 0.5
            # Check output dimensions
            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height",
                    "-of",
                    "csv=p=0:s=x",
                    str(res.video_path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            expected_dim = f"{PROFILES[fmt].width}x{PROFILES[fmt].height}"
            assert probe.stdout.strip() == expected_dim


if __name__ == "__main__":
    test_parse_references()
    test_telegram_caption_parser()
    test_bismillah_stripping_and_normalization()
    test_whisper_alignment_keeps_uthmani_text()
    test_end_to_end_render_both_formats()
    print("ALL TESTS PASSED!")
