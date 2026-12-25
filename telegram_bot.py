#!/usr/bin/env python3
"""Telegram bot interface for the Quran Video Bot.

Workflow:
1. Send any recitation video/audio to your bot on Telegram.
2. Put the Surah & ayah range in the caption, e.g.:
      الكهف 1-5
      18:1-5 wide
      الإخلاص
      الفاتحة 1-7 | القارئ فلان
3. The bot renders the video over peaceful nature scenes keeping the ORIGINAL audio,
   writes exact verified Uthmani verses in Amiri Quran font, and sends the MP4 back
   with an optional inline button to upload it privately to YouTube!
"""

from __future__ import annotations

import asyncio
import logging
import re
import tempfile
from pathlib import Path

from config import (
    DEFAULT_RECITER_LABEL,
    TELEGRAM_ALLOWED_USERS,
    TELEGRAM_BOT_TOKEN,
    YOUTUBE_CLIENT_SECRETS,
    YOUTUBE_DEFAULT_PRIVACY,
)
from pipeline import RenderResult, process_recitation

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
# Prevent httpx from logging full Telegram API URLs containing the bot token
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger("quran-telegram-bot")


def _parse_caption(caption: str) -> tuple[str, str, str]:
    """Extract `(reference, format_name, reciter_label)` from a Telegram caption."""
    text = (caption or "").strip()
    if not text:
        raise ValueError(
            "اكتب اسم السورة ورقم الآيات في وصف الفيديو، مثل:\n"
            "• `الكهف 1-5`\n"
            "• `112:1-4`\n"
            "• `الفاتحة wide` (لو عايزه أفقي لليوتيوب)\n"
            "• `الكهف 1-5 | الشيخ ...`"
        )

    reciter = DEFAULT_RECITER_LABEL
    if "|" in text:
        text, reciter_part = text.split("|", 1)
        reciter = reciter_part.strip()

    fmt = "short"
    if re.search(r"\b(wide|16:9|أفقي|افقي|youtube)\b", text, re.IGNORECASE):
        fmt = "wide"
        text = re.sub(r"\b(wide|16:9|أفقي|افقي|youtube)\b", "", text, flags=re.IGNORECASE)
    elif re.search(r"\b(short|9:16|عمودي|شورتس|ريلز)\b", text, re.IGNORECASE):
        fmt = "short"
        text = re.sub(r"\b(short|9:16|عمودي|شورتس|ريلز)\b", "", text, flags=re.IGNORECASE)

    reference = re.sub(r"\s+", " ", text).strip()
    return reference, fmt, reciter


def _is_authorized(user_id: int | None) -> bool:
    if not TELEGRAM_ALLOWED_USERS:
        return True
    return user_id is not None and user_id in TELEGRAM_ALLOWED_USERS


def main() -> int:
    try:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update  # type: ignore[import-not-found]
        from telegram.ext import (  # type: ignore[import-not-found]
            Application,
            CallbackQueryHandler,
            CommandHandler,
            ContextTypes,
            MessageHandler,
            filters,
        )
    except ImportError as exc:
        raise RuntimeError(
            "مكتبة تيليجرام غير مثبتة. شغّل:\n"
            "pip install python-telegram-bot"
        ) from exc

    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN غير موجود في ملف .env\n"
            "أنشئ بوت جديد عند @BotFather وضع التوكن داخل .env"
        )

    # Store recent rendered results by short token for one-tap YouTube upload
    recent_renders: dict[str, tuple[RenderResult, str]] = {}

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not _is_authorized(user_id):
            await update.message.reply_text("هذا البوت خاص.")
            return
        await update.message.reply_text(
            "أهلًا بك في بوت فيديوهات القرآن!\n\n"
            "ابعتلي فيديو أو صوت التلاوة، واكتب في الوصف اسم السورة والآيات، مثل:\n"
            "• `الكهف 1-5`\n"
            "• `الإخلاص`\n"
            "• `18:1-5 wide` (مقاس أفقي 16:9)\n"
            "• `الفاتحة 1-7 | القارئ فلان`\n\n"
            "وهيرجعلك الفيديو على مناظر طبيعية بنفس الصوت الأصلي والآيات بخط عربي جميل بإذن الله.\n"
            "أمر مساعد: `/myid` لمعرفة رقم حسابك.",
            parse_mode="Markdown",
        )

    async def cmd_myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        await update.message.reply_text(f"رقم حسابك (Telegram User ID):\n`{user_id}`", parse_mode="Markdown")

    async def handle_media(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if msg is None:
            return
        user_id = update.effective_user.id if update.effective_user else None
        if not _is_authorized(user_id):
            await msg.reply_text("هذا البوت خاص.")
            return

        media = msg.video or msg.audio or msg.voice or msg.document
        if media is None:
            return

        file_size = getattr(media, "file_size", None) or 0
        if file_size > 20 * 1024 * 1024:
            await msg.reply_text(
                "حجم الملف أكبر من 20 ميجا (الحد الأقصى للتحميل في تيليجرام بوت).\n"
                "ابعت الصوت فقط (.mp3 أو .m4a) أو قصّ المقطع الأول، وبعدها ابعته تاني."
            )
            return

        try:
            reference, fmt, reciter = _parse_caption(msg.caption or "")
        except ValueError as err:
            await msg.reply_text(str(err), parse_mode="Markdown")
            return

        status_msg = await msg.reply_text(
            "تم الاستلام! جاري جلب الآيات وتصميم الفيديو على المناظر الطبيعية..."
        )

        with tempfile.TemporaryDirectory(prefix="tg_quran_") as tmp_str:
            tmp_dir = Path(tmp_str)
            orig_name = getattr(media, "file_name", None) or "recitation.mp4"
            suffix = Path(orig_name).suffix or (".ogg" if msg.voice else ".mp4")
            input_path = tmp_dir / f"input{suffix}"

            tg_file = await media.get_file()
            await tg_file.download_to_drive(custom_path=str(input_path))

            try:
                result = await asyncio.to_thread(
                    process_recitation,
                    input_path,
                    reference,
                    format_name=fmt,
                    reciter_label=reciter,
                )
            except Exception as exc:
                logger.exception("Render failed")
                await status_msg.edit_text(f"حصل خطأ أثناء تجهيز الفيديو:\n{exc}")
                return

        key = result.video_path.stem[:32]
        recent_renders[key] = (result, reciter)

        buttons = []
        if YOUTUBE_CLIENT_SECRETS.is_file():
            buttons.append(
                [
                    InlineKeyboardButton(
                        f"رفع على يوتيوب ({YOUTUBE_DEFAULT_PRIVACY})",
                        callback_data=f"yt:{key}",
                    )
                ]
            )
        markup = InlineKeyboardMarkup(buttons) if buttons else None

        caption_out = (
            f"{result.surah_name} ({result.start_ayah}-{result.end_ayah})\n"
            f"المدة: {result.duration_sec:.1f}ث | المزامنة: {result.alignment_method} | "
            f"الخلفية: {result.background_source}"
        )

        with result.video_path.open("rb") as fh:
            await msg.reply_video(
                video=fh,
                caption=caption_out,
                supports_streaming=True,
                reply_markup=markup,
            )
        await status_msg.delete()

    async def handle_youtube_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None:
            return
        await query.answer()

        user_id = update.effective_user.id if update.effective_user else None
        if not _is_authorized(user_id):
            await query.message.reply_text("غير مصرح لك.")
            return

        data = query.data or ""
        if not data.startswith("yt:"):
            return
        key = data[3:]
        entry = recent_renders.get(key)
        if not entry:
            await query.message.reply_text("الفيديو ده مش موجود في الذاكرة المؤقتة، أعد إرساله.")
            return

        result, reciter = entry
        await query.message.reply_text("جاري رفع الفيديو على يوتيوب...")
        try:
            from youtube_uploader import upload_quran_video

            url = await asyncio.to_thread(
                upload_quran_video,
                video_path=result.video_path,
                surah_name=result.surah_name,
                start_ayah=result.start_ayah,
                end_ayah=result.end_ayah,
                reciter_label=reciter,
                is_short=(result.video_path.stem.find("_wide_") == -1),
                privacy_status=YOUTUBE_DEFAULT_PRIVACY,
            )
        except Exception as exc:
            logger.exception("YouTube upload failed")
            await query.message.reply_text(f"فشل الرفع على يوتيوب:\n{exc}")
            return

        await query.message.reply_text(
            f"تم الرفع على يوتيوب ({YOUTUBE_DEFAULT_PRIVACY}):\n{url}"
        )

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("myid", cmd_myid))
    app.add_handler(
        MessageHandler(
            filters.VIDEO | filters.AUDIO | filters.VOICE | filters.Document.ALL,
            handle_media,
        )
    )
    app.add_handler(CallbackQueryHandler(handle_youtube_button, pattern=r"^yt:"))

    logger.info("Quran Video Telegram Bot is running...")
    app.run_polling()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
