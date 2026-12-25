#!/usr/bin/env python3
"""Command-line interface for the Quran Video Bot."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from config import YOUTUBE_DEFAULT_PRIVACY
from pipeline import process_recitation


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="حوّل فيديو/صوت تلاوة قرآن إلى فيديو بمناظر طبيعية وآيات بخط عربي جميل مع الحفاظ على الصوت الأصلي.",
    )
    parser.add_argument(
        "input",
        type=Path,
        help="مسار فيديو أو صوت التلاوة (.mp4, .mp3, .wav, .m4a...)",
    )
    parser.add_argument(
        "ref",
        help="السورة والآيات، مثل: 'الكهف 1-5' أو '18:1-5' أو 'الإخلاص'",
    )
    parser.add_argument(
        "-f",
        "--format",
        choices=["short", "wide"],
        default="short",
        help="short = عمودي 9:16 (YouTube Shorts/Reels)، wide = أفقي 16:9 (YouTube)",
    )
    parser.add_argument(
        "-b",
        "--background",
        type=Path,
        default=None,
        help="مسار فيديو خلفية طبيعة محلي (اختياري؛ وإلا يختار من مجلد backgrounds/ أو Pexels)",
    )
    parser.add_argument(
        "-q",
        "--nature-query",
        default=None,
        help="كلمة بحث بالإنجليزية للطبيعة عند استخدام Pexels، مثل: 'ocean sunset'",
    )
    parser.add_argument(
        "--reciter",
        default="",
        help="اسم القارئ يظهر أسفل الفيديو (اختياري)",
    )
    parser.add_argument(
        "--channel",
        default="",
        help="اسم القناة يظهر أسفل الفيديو (اختياري)",
    )
    parser.add_argument(
        "--align",
        choices=["auto", "whisper", "silence", "even"],
        default="auto",
        help="طريقة مزامنة الآيات (auto يستخدم Whisper لو مثبت، وإلا كشف الصمت)",
    )
    parser.add_argument(
        "--timings",
        type=Path,
        default=None,
        help="ملف .timings.json مُعدّل يدويًا لإعادة التصدير بتوقيت دقيق 100%%",
    )
    parser.add_argument(
        "--bismillah",
        action="store_true",
        help="إظهار البسملة كبطاقة أولى عند البداية من الآية 1",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="مسار حفظ الفيديو الناتج (.mp4)",
    )
    parser.add_argument(
        "--upload-youtube",
        action="store_true",
        help="رفع الفيديو تلقائيًا إلى يوتيوب بعد التوليد (يتطلب client_secret.json)",
    )
    parser.add_argument(
        "--privacy",
        choices=["private", "unlisted", "public"],
        default=YOUTUBE_DEFAULT_PRIVACY,
        help="خصوصية الفيديو عند الرفع ليوتيوب (الافتراضي: private للأمان)",
    )

    args = parser.parse_args(argv)

    try:
        result = process_recitation(
            input_media=args.input,
            reference=args.ref,
            format_name=args.format,
            background_path=args.background,
            nature_query=args.nature_query,
            reciter_label=args.reciter,
            channel_label=args.channel,
            align_mode=args.align,
            timings_file=args.timings,
            include_bismillah=args.bismillah,
            output_path=args.output,
        )
    except Exception as exc:
        print(f"خطأ: {exc}", file=sys.stderr)
        return 1

    print("\nتم إنشاء الفيديو بنجاح!")
    print(f"  الفيديو : {result.video_path}")
    print(f"  التوقيت : {result.timings_path}  (عدّله وأعد التشغيل بـ --timings لو حبيت)")
    print(f"  الترجمة : {result.srt_path}")
    print(f"  السورة  : {result.surah_name} (الآيات {result.start_ayah}-{result.end_ayah})")
    print(f"  المدة   : {result.duration_sec:.1f} ثانية")
    print(f"  المحاذاة: {result.alignment_method}")
    print(f"  الخلفية : {result.background_source}")

    if args.upload_youtube:
        from youtube_uploader import upload_quran_video

        url = upload_quran_video(
            video_path=result.video_path,
            surah_name=result.surah_name,
            start_ayah=result.start_ayah,
            end_ayah=result.end_ayah,
            reciter_label=args.reciter,
            is_short=(args.format == "short"),
            privacy_status=args.privacy,
        )
        print(f"  YouTube : {url} ({args.privacy})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
