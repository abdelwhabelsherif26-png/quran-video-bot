"""High-precision Arabic Quranic overlay renderer using Pillow + libraqm/HarfBuzz.

Rendering each ayah to a transparent RGBA PNG guarantees accurate RTL shaping,
connected Arabic letters, and crisp Uthmani diacritics (tashkeel) with zero
FFmpeg drawtext shaping issues.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from aligner import TimedAyah
from config import (
    GOLD_COLOR,
    MUTED_GOLD,
    SCRIM_ALPHA_MAX,
    SHADOW_COLOR,
    SUBTLE_TEXT,
    TEXT_COLOR,
    VideoProfile,
    find_font_path,
    to_arabic_digits,
)

# OpenType features that ensure full Arabic ligatures and tashkeel positioning
ARABIC_FEATURES = ["liga", "clig", "calt", "mark", "mkmk"]


@dataclass
class OverlayCard:
    """Single timed PNG overlay corresponding to an ayah (or sub-card of a long ayah)."""

    image_path: Path
    start: float
    end: float
    ayah_number: int


def _load_font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size=size)


def _measure_rtl(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> float:
    return draw.textlength(
        text, font=font, direction="rtl", language="ar", features=ARABIC_FEATURES
    )


def _wrap_arabic_words(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: float,
) -> list[str]:
    """Wrap logical Arabic words into visually balanced lines fitting max_width."""
    words = text.split()
    if not words:
        return []

    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _measure_rtl(draw, candidate, font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _split_long_ayah(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: float,
    max_lines: int,
) -> list[list[str]]:
    """Split an ayah into balanced cards if it exceeds max_lines_per_card."""
    lines = _wrap_arabic_words(draw, text, font, max_width)
    if len(lines) <= max_lines:
        return [lines]

    chunks: list[list[str]] = []
    for i in range(0, len(lines), max_lines):
        chunks.append(lines[i : i + max_lines])
    # Balance the last chunk if it has only 1 short line and previous chunk has >= 3
    if len(chunks) >= 2 and len(chunks[-1]) == 1 and len(chunks[-2]) >= 3:
        chunks[-1].insert(0, chunks[-2].pop())
    return chunks


def _draw_shadowed_rtl(
    base: Image.Image,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    anchor: str = "mm",
    shadow_offset: tuple[int, int] = (0, 4),
    shadow_blur: int = 12,
    shadow_color: tuple[int, int, int, int] = SHADOW_COLOR,
) -> None:
    """Render crisp RTL Arabic text with a soft ambient drop shadow."""
    shadow_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow_layer)
    sx, sy = xy[0] + shadow_offset[0], xy[1] + shadow_offset[1]
    s_draw.text(
        (sx, sy),
        text,
        font=font,
        fill=shadow_color,
        anchor=anchor,
        direction="rtl",
        language="ar",
        features=ARABIC_FEATURES,
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=shadow_blur))
    base.alpha_composite(shadow_layer)

    t_draw = ImageDraw.Draw(base)
    t_draw.text(
        xy,
        text,
        font=font,
        fill=fill,
        anchor=anchor,
        direction="rtl",
        language="ar",
        features=ARABIC_FEATURES,
    )


def create_scrim_png(profile: VideoProfile, output_path: Path) -> Path:
    """Create a serene dark gradient vignette scrim so white text pops over nature."""
    w, h = profile.width, profile.height
    # Build a 1px-wide vertical alpha ramp and resize smoothly for speed
    ramp = Image.new("RGBA", (1, h), (0, 0, 0, 0))
    for y in range(h):
        t = y / max(1, h - 1)
        # Softly darker near top (header), middle (ayah), and bottom (footer)
        dist_mid = abs(t - profile.center_y_ratio)
        mid_boost = max(0.0, 1.0 - dist_mid * 2.1) ** 1.4 * 0.42
        edge_boost = max(0.0, (abs(t - 0.5) - 0.25) / 0.25) ** 1.5 * 0.38
        alpha = int(min(255, SCRIM_ALPHA_MAX * (0.48 + mid_boost + edge_boost)))
        ramp.putpixel((0, y), (6, 10, 16, alpha))

    scrim = ramp.resize((w, h), Image.Resampling.BILINEAR)
    scrim.save(output_path, "PNG")
    return output_path


def create_static_frame_png(
    profile: VideoProfile,
    surah_name: str,
    reciter_label: str = "",
    channel_label: str = "",
    output_path: Path | None = None,
) -> Path:
    """Create static transparent frame with Surah header ornament & optional footer."""
    w, h = profile.width, profile.height
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    ui_font_path = find_font_path("ui")
    surah_font = _load_font(ui_font_path, profile.surah_font_size)
    meta_font = _load_font(ui_font_path, profile.meta_font_size)

    hy = int(h * profile.header_y_ratio)
    cx = w // 2

    # Subtle ornamental gold divider lines flanking the Surah name
    title_w = _measure_rtl(draw, surah_name, surah_font)
    line_len = int(min(w * 0.16, 150))
    gap = int(title_w / 2 + 34)
    if cx - gap - line_len > 40:
        draw.line(
            [(cx - gap - line_len, hy), (cx - gap, hy)],
            fill=(*MUTED_GOLD[:3], 175),
            width=2,
        )
        draw.line(
            [(cx + gap, hy), (cx + gap + line_len, hy)],
            fill=(*MUTED_GOLD[:3], 175),
            width=2,
        )
        # Tiny diamond endpoints
        for dx in (cx - gap, cx + gap):
            draw.polygon(
                [(dx, hy - 5), (dx + 5, hy), (dx, hy + 5), (dx - 5, hy)],
                fill=GOLD_COLOR,
            )

    _draw_shadowed_rtl(
        canvas,
        (cx, hy),
        surah_name,
        font=surah_font,
        fill=GOLD_COLOR,
        shadow_offset=(0, 3),
        shadow_blur=8,
    )

    # Bottom decorative subtle bar + reciter / channel labels
    fy = int(h * profile.footer_y_ratio)
    footer_parts = [p.strip() for p in (reciter_label, channel_label) if p.strip()]
    if footer_parts:
        # Thin gold rule above footer
        rule_half = int(min(w * 0.14, 140))
        draw.line(
            [(cx - rule_half, fy - 48), (cx + rule_half, fy - 48)],
            fill=(*MUTED_GOLD[:3], 130),
            width=2,
        )
        footer_text = "  •  ".join(footer_parts)
        _draw_shadowed_rtl(
            canvas,
            (cx, fy),
            footer_text,
            font=meta_font,
            fill=SUBTLE_TEXT,
            shadow_offset=(0, 2),
            shadow_blur=7,
        )

    assert output_path is not None
    canvas.save(output_path, "PNG")
    return output_path


def _render_ayah_card_png(
    profile: VideoProfile,
    lines: list[str],
    ayah_number: int,
    show_number: bool,
    font: ImageFont.FreeTypeFont,
    num_font: ImageFont.FreeTypeFont,
    output_path: Path,
) -> Path:
    """Render one transparent PNG card containing formatted RTL ayah lines + number."""
    w, h = profile.width, profile.height
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    # Generous vertical line spacing to give tashkeel (fatha/kasra/shadda) full breathing room
    line_step = int(font.size * 1.98)
    total_text_h = (len(lines) - 1) * line_step
    center_y = int(h * profile.center_y_ratio)
    start_y = center_y - total_text_h // 2

    if show_number and ayah_number > 0:
        # Shift lines up slightly so the ornament badge stays nicely centered
        start_y -= int(num_font.size * 0.9)

    cx = w // 2
    for idx, line in enumerate(lines):
        ly = start_y + idx * line_step
        _draw_shadowed_rtl(
            canvas,
            (cx, ly),
            line,
            font=font,
            fill=TEXT_COLOR,
            shadow_offset=(0, 5),
            shadow_blur=14,
        )

    # Ornate golden Ayah number badge below the final line of the ayah
    if show_number and ayah_number > 0:
        badge_y = start_y + (len(lines) - 1) * line_step + int(font.size * 1.55)
        digits_ar = to_arabic_digits(ayah_number)
        badge_text = f"﴿ {digits_ar} ﴾"
        # Use subtle flanking lines around the verse number
        tw = _measure_rtl(draw, badge_text, num_font)
        wing = 44
        gap = int(tw / 2 + 18)
        draw.line(
            [(cx - gap - wing, badge_y), (cx - gap, badge_y)],
            fill=(*MUTED_GOLD[:3], 165),
            width=2,
        )
        draw.line(
            [(cx + gap, badge_y), (cx + gap + wing, badge_y)],
            fill=(*MUTED_GOLD[:3], 165),
            width=2,
        )
        _draw_shadowed_rtl(
            canvas,
            (cx, badge_y),
            badge_text,
            font=num_font,
            fill=GOLD_COLOR,
            shadow_offset=(0, 3),
            shadow_blur=9,
        )

    canvas.save(output_path, "PNG")
    return output_path


def render_ayah_cards(
    timed_ayahs: list[TimedAyah],
    profile: VideoProfile,
    work_dir: Path,
) -> list[OverlayCard]:
    """Render all TimedAyah entries into crisp transparent PNG cards."""
    work_dir.mkdir(parents=True, exist_ok=True)
    quran_font_path = find_font_path("quran")
    ui_font_path = find_font_path("ui")

    base_font = _load_font(quran_font_path, profile.ayah_font_size)
    num_font = _load_font(ui_font_path, profile.ayah_num_font_size)

    probe_img = Image.new("RGBA", (profile.width, profile.height), (0, 0, 0, 0))
    probe_draw = ImageDraw.Draw(probe_img)
    max_width = profile.width * profile.max_text_width_ratio

    cards: list[OverlayCard] = []
    card_idx = 0

    for item in timed_ayahs:
        # Shrink slightly only if an ayah is unusually long and has only 1 word/line overflow
        chunks = _split_long_ayah(
            probe_draw,
            item.text_uthmani,
            base_font,
            max_width=max_width,
            max_lines=profile.max_lines_per_card,
        )

        # Distribute ayah's duration across its sub-cards weighted by character count
        weights = [max(1, len(" ".join(chunk))) for chunk in chunks]
        total_w = sum(weights)
        cursor = item.start
        for sub_idx, (chunk, w) in enumerate(zip(chunks, weights)):
            seg_dur = item.duration * (w / total_w)
            sub_end = item.end if sub_idx == len(chunks) - 1 else cursor + seg_dur
            show_num = sub_idx == len(chunks) - 1
            card_path = work_dir / f"ayah_{card_idx:03d}.png"
            _render_ayah_card_png(
                profile=profile,
                lines=chunk,
                ayah_number=item.number_in_surah,
                show_number=show_num,
                font=base_font,
                num_font=num_font,
                output_path=card_path,
            )
            cards.append(
                OverlayCard(
                    image_path=card_path,
                    start=round(cursor, 2),
                    end=round(max(cursor + 0.35, sub_end), 2),
                    ayah_number=item.number_in_surah,
                )
            )
            cursor = sub_end
            card_idx += 1

    return cards
