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
    """Extract `(reference, format_name, reciter_label)` from a Telegram caption or text."""
    text = (caption or "").strip()
    if not text:
        return "", "short", DEFAULT_RECITER_LABEL

    reciter = DEFAULT_RECITER_LABEL
    if "|" in text:
        text, reciter_part = text.split("|", 1)
        reciter = reciter_part.strip()
    elif "\n" in text:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if len(lines) >= 2:
            text = lines[0]
            reciter = " ".join(lines[1:]).strip()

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

    from aligner import get_media_duration
    from quran_text import get_ayahs, parse_reference

    # Store recent rendered results by short token for one-tap YouTube upload
    recent_renders: dict[str, tuple[RenderResult, str]] = {}
    # Store media uploaded without caption so user can reply with surah/ayah in a normal message
    pending_media: dict[int, tuple[Path, str]] = {}

    def _clear_pending(user_id: int) -> None:
        entry = pending_media.pop(user_id, None)
        if entry:
            tmp_dir = Path(entry[1])
            if tmp_dir.exists():
                import shutil

                shutil.rmtree(tmp_dir, ignore_errors=True)

    async def _render_and_reply(
        msg,
        user_id: int,
        input_path: Path,
        raw_text: str,
        *,
        clear_on_success: bool,
    ) -> bool:
        """Validate reference, render Quran video, and send it back. Returns True on success."""
        try:
            reference, fmt, reciter = _parse_caption(raw_text)
            if not reference:
                raise ValueError("اكتب اسم السورة وأرقام الآيات، مثل: `يوسف 1-3 | الشيخ الليثي`")
            ref = parse_reference(reference)
        except ValueError as err:
            await msg.reply_text(
                f"{err}\n\n"
                "مثال صحيح (الآيات + اسم القارئ):\n"
                "`يوسف 1-3 | الشيخ الليثي`\n"
                "أو لو عايزه أفقي لليوتيوب:\n"
                "`يوسف 1-3 wide | الشيخ الليثي`",
                parse_mode="Markdown",
            )
            return False

        # Friendly safety check: avoid accidentally cramming a huge full surah into a short clip
        if ref.end_ayah is None:
            try:
                dur = await asyncio.to_thread(get_media_duration, input_path)
                surah_name, ayahs = await asyncio.to_thread(get_ayahs, ref)
                if len(ayahs) > 10 and dur < len(ayahs) * 2.0:
                    await msg.reply_text(
                        f"المقطع مدته {dur:.0f} ثانية فقط، و{surah_name} فيها {len(ayahs)} آية!\n"
                        "ابعتلي أرقام الآيات الموجودة في المقطع بالظبط (والملف لسه محفوظ عندي مش محتاج تبعته تاني):\n"
                        f"`{reference} 1-3`"
                        + (f" | {reciter}" if reciter else ""),
                        parse_mode="Markdown",
                    )
                    return False
            except Exception:
                pass

        status_msg = await msg.reply_text(
            "تمام! جاري جلب الآيات وتصميم الفيديو على المناظر الطبيعية..."
        )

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
            return False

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
        if clear_on_success:
            _clear_pending(user_id)
        return True

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user_id = update.effective_user.id if update.effective_user else None
        if not _is_authorized(user_id):
            await update.message.reply_text("هذا البوت خاص.")
            return
        await update.message.reply_text(
            "أهلًا بك في بوت فيديوهات القرآن!\n\n"
            "ابعتلي **رابط الفيديو** (يوتيوب / تيك توك / ريلز...) أو ملف صوت/فيديو التلاوة، وبعدها ابعت اسم السورة والآيات، مثل:\n"
            "• `يوسف 1-3 | الشيخ الليثي`\n"
            "• `الإخلاص`\n"
            "• `18:1-5 wide` (مقاس أفقي 16:9)\n\n"
            "أو ابعت اللينك والسورة مع بعض في رسالة واحدة:\n"
            "`https://youtu.be/...`\n"
            "`يوسف 1-3 | الشيخ الليثي`\n\n"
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
        if not _is_authorized(user_id) or user_id is None:
            await msg.reply_text("هذا البوت خاص.")
            return

        media = msg.video or msg.audio or msg.voice or msg.document
        if media is None:
            return

        file_size = getattr(media, "file_size", None) or 0
        if file_size > 20 * 1024 * 1024:
            await msg.reply_text(
                "حجم الملف أكبر من 20 ميجا (الحد الأقصى للتحميل في تيليجرام بوت).\n"
                "ابعتلي **رابط الفيديو** مباشر وأنا هسحب الصوت بس من غير حد حجم!"
            )
            return

        _clear_pending(user_id)
        tmp_dir = Path(tempfile.mkdtemp(prefix="tg_quran_"))
        orig_name = getattr(media, "file_name", None) or "recitation.mp4"
        suffix = Path(orig_name).suffix or (".ogg" if msg.voice else ".mp4")
        input_path = tmp_dir / f"input{suffix}"

        tg_file = await media.get_file()
        await tg_file.download_to_drive(custom_path=str(input_path))
        pending_media[user_id] = (input_path, str(tmp_dir))

        caption_text = (msg.caption or "").strip()
        if not caption_text:
            await msg.reply_text(
                "تم استلام الملف!\n"
                "دلوقتي ابعتلي في رسالة عادية اسم السورة وأرقام الآيات (واسم القارئ اختياري)، مثل:\n"
                "`يوسف 1-3 | الشيخ الليثي`\n"
                "أو لو عايزه أفقي لليوتيوب:\n"
                "`يوسف 1-3 wide | الشيخ الليثي`",
                parse_mode="Markdown",
            )
            return

        await _render_and_reply(
            msg, user_id, input_path, caption_text, clear_on_success=True
        )

    async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if msg is None or not msg.text:
            return
        user_id = update.effective_user.id if update.effective_user else None
        if not _is_authorized(user_id) or user_id is None:
            await msg.reply_text("هذا البوت خاص.")
            return

        from link_downloader import download_audio_from_url, extract_url_and_rest

        url, rest_text = extract_url_and_rest(msg.text)
        if url:
            status_msg = await msg.reply_text("جاري سحب الصوت من الرابط...")
            _clear_pending(user_id)
            tmp_dir = Path(tempfile.mkdtemp(prefix="tg_quran_url_"))
            try:
                audio_path, title = await asyncio.to_thread(
                    download_audio_from_url, url, tmp_dir
                )
            except Exception as exc:
                import shutil

                shutil.rmtree(tmp_dir, ignore_errors=True)
                logger.warning("URL audio download failed: %s", exc)
                await status_msg.edit_text(str(exc))
                return

            pending_media[user_id] = (audio_path, str(tmp_dir))
            try:
                dur = await asyncio.to_thread(get_media_duration, audio_path)
                dur_label = f" (المدة: {dur:.0f} ثانية)"
            except Exception:
                dur_label = ""

            if not rest_text:
                safe_title = re.sub(r"[_*`\[\]]", "", title)[:80].strip() if title else ""
                title_line = f"\nالعنوان: {safe_title}" if safe_title else ""
                await status_msg.edit_text(
                    f"تم سحب الصوت بنجاح!{dur_label}{title_line}\n\n"
                    "دلوقتي ابعتلي اسم السورة وأرقام الآيات (واسم القارئ اختياري)، مثل:\n"
                    "`يوسف 1-3 | الشيخ الليثي`\n"
                    "أو لو عايزه أفقي لليوتيوب:\n"
                    "`يوسف 1-3 wide | الشيخ الليثي`",
                    parse_mode="Markdown",
                )
                return

            await status_msg.delete()
            await _render_and_reply(
                msg, user_id, audio_path, rest_text, clear_on_success=True
            )
            return

        entry = pending_media.get(user_id)
        if not entry:
            await msg.reply_text(
                "ابعتلي **رابط الفيديو** (يوتيوب/تيك توك/ريلز) أو ملف صوت/فيديو التلاوة الأول،\n"
                "وبعدين اكتبلي السورة وأرقام الآيات.\n"
                "مثال: `يوسف 1-3 | الشيخ الليثي`",
                parse_mode="Markdown",
            )
            return

        input_path = entry[0]
        await _render_and_reply(
            msg, user_id, input_path, msg.text.strip(), clear_on_success=True
        )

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
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text)
    )
    app.add_handler(CallbackQueryHandler(handle_youtube_button, pattern=r"^yt:"))

    logger.info("Quran Video Telegram Bot is running...")
    app.run_polling()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
