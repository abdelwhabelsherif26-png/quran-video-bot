"""Configuration and defaults for the Quran Video Bot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

BACKGROUNDS_DIR = Path(os.getenv("BACKGROUNDS_DIR", BASE_DIR / "backgrounds"))
CACHE_DIR = Path(os.getenv("CACHE_DIR", BASE_DIR / "cache" / "quran"))
FONTS_DIR = Path(os.getenv("FONTS_DIR", BASE_DIR / "fonts"))
INBOX_DIR = Path(os.getenv("INBOX_DIR", BASE_DIR / "inbox"))
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", BASE_DIR / "output"))

for _dir in (BACKGROUNDS_DIR, CACHE_DIR, FONTS_DIR, INBOX_DIR, OUTPUT_DIR):
    _dir.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class VideoProfile:
    """Output video dimensions and typography scaling."""

    name: str
    width: int
    height: int
    fps: int
    ayah_font_size: int
    surah_font_size: int
    meta_font_size: int
    ayah_num_font_size: int
    max_text_width_ratio: float
    max_lines_per_card: int
    center_y_ratio: float
    header_y_ratio: float
    footer_y_ratio: float


PROFILES: dict[str, VideoProfile] = {
    "short": VideoProfile(
        name="short",
        width=1080,
        height=1920,
        fps=30,
        ayah_font_size=88,
        surah_font_size=58,
        meta_font_size=36,
        ayah_num_font_size=48,
        max_text_width_ratio=0.84,
        max_lines_per_card=5,
        center_y_ratio=0.49,
        header_y_ratio=0.14,
        footer_y_ratio=0.86,
    ),
    "wide": VideoProfile(
        name="wide",
        width=1920,
        height=1080,
        fps=30,
        ayah_font_size=78,
        surah_font_size=52,
        meta_font_size=32,
        ayah_num_font_size=44,
        max_text_width_ratio=0.76,
        max_lines_per_card=3,
        center_y_ratio=0.50,
        header_y_ratio=0.12,
        footer_y_ratio=0.88,
    ),
}

# Colors
TEXT_COLOR = (250, 247, 240, 255)      # Warm ivory white
GOLD_COLOR = (224, 193, 122, 255)      # Soft serene gold
MUTED_GOLD = (212, 185, 130, 220)
SHADOW_COLOR = (8, 12, 18, 210)
SUBTLE_TEXT = (232, 232, 226, 225)
SCRIM_ALPHA_MAX = 135                  # Soft dark overlay over nature video

# API keys & integrations (all optional for basic local rendering)
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_ALLOWED_USERS = {
    int(uid.strip())
    for uid in os.getenv("TELEGRAM_ALLOWED_USERS", "").split(",")
    if uid.strip().isdigit()
}
YOUTUBE_CLIENT_SECRETS = Path(
    os.getenv("YOUTUBE_CLIENT_SECRETS", BASE_DIR / "client_secret.json")
)
YOUTUBE_TOKEN_FILE = Path(
    os.getenv("YOUTUBE_TOKEN_FILE", BASE_DIR / "youtube_token.json")
)
YOUTUBE_DEFAULT_PRIVACY = os.getenv("YOUTUBE_DEFAULT_PRIVACY", "private").strip().lower()
WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL_SIZE", "small").strip()

DEFAULT_NATURE_QUERIES = [
    "calm ocean waves sunset",
    "misty forest nature",
    "mountain clouds aerial",
    "peaceful river forest",
    "rain drops leaves",
    "golden sunset sky clouds",
    "starry night sky mountains",
]

QURAN_API_BASE = os.getenv("QURAN_API_BASE", "https://api.alquran.cloud/v1").rstrip("/")
DEFAULT_RECITER_LABEL = os.getenv("DEFAULT_RECITER_LABEL", "").strip()
DEFAULT_CHANNEL_LABEL = os.getenv("DEFAULT_CHANNEL_LABEL", "").strip()

ARABIC_INDIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def to_arabic_digits(number: int | str) -> str:
    """Convert ASCII digits to Arabic-Indic digits (e.g., 12 -> ١٢)."""
    return str(number).translate(ARABIC_INDIC_DIGITS)


def find_font_path(kind: str = "quran") -> Path:
    """Locate the best installed Arabic/Quranic TTF font."""
    candidates_by_kind = {
        "quran": [
            FONTS_DIR / "AmiriQuran-Regular.ttf",
            FONTS_DIR / "AmiriQuran.ttf",
            Path("/usr/share/fonts/truetype/hosny-amiri/AmiriQuran.ttf"),
            Path("/usr/share/fonts/truetype/hosny-amiri/AmiriQuran-Regular.ttf"),
            FONTS_DIR / "Amiri-Regular.ttf",
            Path("/usr/share/fonts/truetype/hosny-amiri/Amiri-Regular.ttf"),
        ],
        "ui": [
            FONTS_DIR / "Amiri-Bold.ttf",
            FONTS_DIR / "Amiri-Regular.ttf",
            Path("/usr/share/fonts/truetype/hosny-amiri/Amiri-Bold.ttf"),
            Path("/usr/share/fonts/truetype/hosny-amiri/Amiri-Regular.ttf"),
            FONTS_DIR / "AmiriQuran.ttf",
        ],
    }

    for path in candidates_by_kind.get(kind, candidates_by_kind["quran"]):
        if path.is_file():
            return path

    # Fallback: scan fonts dir or system fonts for any Amiri font
    for root in (FONTS_DIR, Path("/usr/share/fonts")):
        if not root.exists():
            continue
        matches = sorted(root.rglob("*Amiri*.ttf"))
        if matches:
            if kind == "quran":
                quran_matches = [m for m in matches if "quran" in m.name.lower()]
                if quran_matches:
                    return quran_matches[0]
            return matches[0]

    fallback = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if fallback.is_file():
        return fallback
    raise FileNotFoundError(
        "No Arabic font found. Install `fonts-hosny-amiri` or place AmiriQuran.ttf in fonts/."
    )
