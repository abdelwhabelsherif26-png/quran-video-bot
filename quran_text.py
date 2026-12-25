"""Fetch, cache, parse, and normalize verified Quranic text.

Displayed text is ALWAYS sourced from verified Uthmani script (api.alquran.cloud
or local cache) — never from speech-to-text output.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from config import CACHE_DIR, QURAN_API_BASE

# Arabic diacritics, Uthmani annotation marks, and small vowels removed ONLY for fuzzy matching
_TASHKEEL_RE = re.compile(
    r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640\u08D3-\u08FF]"
)
_NON_ARABIC_LETTERS_RE = re.compile(r"[^\u0621-\u064A\s]+")
_MULTI_SPACE_RE = re.compile(r"\s+")

# Bismillah prefix returned by api.alquran.cloud inside ayah 1 for surahs != 1 and != 9
BISMILLAH_TEXT = "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ"

# Complete 114 Surah names (index 1..114) for offline name lookup
SURAH_NAMES_AR: list[str] = [
    "",
    "الفاتحة", "البقرة", "آل عمران", "النساء", "المائدة", "الأنعام", "الأعراف",
    "الأنفال", "التوبة", "يونس", "هود", "يوسف", "الرعد", "إبراهيم", "الحجر",
    "النحل", "الإسراء", "الكهف", "مريم", "طه", "الأنبياء", "الحج", "المؤمنون",
    "النور", "الفرقان", "الشعراء", "النمل", "القصص", "العنكبوت", "الروم", "لقمان",
    "السجدة", "الأحزاب", "سبأ", "فاطر", "يس", "الصافات", "ص", "الزمر",
    "غافر", "فصلت", "الشورى", "الزخرف", "الدخان", "الجاثية", "الأحقاف", "محمد",
    "الفتح", "الحجرات", "ق", "الذاريات", "الطور", "النجم", "القمر", "الرحمن",
    "الواقعة", "الحديد", "المجادلة", "الحشر", "الممتحنة", "الصف", "الجمعة", "المنافقون",
    "التغابن", "الطلاق", "التحريم", "الملك", "القلم", "الحاقة", "المعارج", "نوح",
    "الجن", "المزمل", "المدثر", "القيامة", "الإنسان", "المرسلات", "النبأ", "النازعات",
    "عبس", "التكوير", "الانفطار", "المطففين", "الانشقاق", "البروج", "الطارق", "الأعلى",
    "الغاشية", "الفجر", "البلد", "الشمس", "الليل", "الضحى", "الشرح", "التين",
    "العلق", "القدر", "البينة", "الزلزلة", "العاديات", "القارعة", "التكاثر", "العصر",
    "الهمزة", "الفيل", "قريش", "الماعون", "الكوثر", "الكافرون", "النصر", "المسد",
    "الإخلاص", "الفلق", "الناس",
]

# Common aliases (e.g., alternate names people type in Egypt / Arab world)
_SURAH_ALIASES: dict[str, int] = {
    "بني اسرائيل": 17,
    "ياسين": 36,
    "تبارك": 67,
    "عم": 78,
    "الم نشرح": 94,
    "الانشراح": 94,
    "اقرا": 96,
    "التوحيد": 112,
    "قل هو الله احد": 112,
    "تبت": 111,
    "اللهب": 111,
    "الدهر": 76,
    "القران": 1,
    "الحمد": 1,
    "الرحمان": 55,
    "سبح": 87,
    "فاطر": 35,
    "المؤمن": 40,
}


def normalize_arabic(text: str) -> str:
    """Normalize Arabic text for lookup and ASR timestamp alignment only."""
    cleaned = text.replace("\u0671", "ا")  # Alef Wasla -> Alef
    cleaned = cleaned.replace("\u06CC", "ي").replace("\u0649", "ي")  # Ya / Alef Maksura
    cleaned = _TASHKEEL_RE.sub("", cleaned)
    cleaned = (
        cleaned.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ؤ", "و")
        .replace("ئ", "ي")
    )
    cleaned = _NON_ARABIC_LETTERS_RE.sub(" ", cleaned)
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


_NORMALIZED_SURAH_MAP: dict[str, int] = {}
for _num in range(1, len(SURAH_NAMES_AR)):
    _norm = normalize_arabic(SURAH_NAMES_AR[_num])
    _NORMALIZED_SURAH_MAP[_norm] = _num
    if _norm.startswith("ال"):
        _NORMALIZED_SURAH_MAP[_norm[2:]] = _num
for _alias, _num in _SURAH_ALIASES.items():
    _NORMALIZED_SURAH_MAP[normalize_arabic(_alias)] = _num


@dataclass(frozen=True)
class Ayah:
    """Single verified Quranic verse."""

    surah: int
    number_in_surah: int
    text_uthmani: str
    text_simple: str
    surah_name_ar: str


@dataclass(frozen=True)
class VerseReference:
    """Parsed reference like Surah 18, Ayahs 1-10."""

    surah: int
    start_ayah: int = 1
    end_ayah: int | None = None
    include_bismillah: bool = False


def resolve_surah_number(name_or_number: str) -> int:
    """Resolve an Arabic surah name or number string (1..114) to surah number."""
    raw = name_or_number.strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    if raw.isdigit():
        num = int(raw)
        if 1 <= num <= 114:
            return num
        raise ValueError(f"رقم السورة غير صحيح: {num} (يجب أن يكون بين 1 و 114)")

    norm = normalize_arabic(raw)
    norm = re.sub(r"^(سوره|سورة)\s+", "", norm).strip()
    if norm in _NORMALIZED_SURAH_MAP:
        return _NORMALIZED_SURAH_MAP[norm]
    if norm.startswith("ال") and norm[2:] in _NORMALIZED_SURAH_MAP:
        return _NORMALIZED_SURAH_MAP[norm[2:]]

    # Gentle substring match if unique
    hits = {
        idx
        for key, idx in _NORMALIZED_SURAH_MAP.items()
        if norm and (norm == key or key.endswith(norm))
    }
    if len(hits) == 1:
        return next(iter(hits))

    raise ValueError(f"لم أتمكن من التعرف على اسم السورة: {name_or_number!r}")


def parse_reference(query: str) -> VerseReference:
    """Parse flexible Arabic or numeric Quran references.

    Examples:
        - "18:1-5"
        - "18:1"
        - "112"
        - "الكهف 1-5"
        - "سورة الكهف من 1 إلى 10"
        - "الإخلاص"
        - "الفاتحة ١-٧"
    """
    text = query.strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    text = re.sub(r"\b(من|اية|آية|آيات|ايات)\b", " ", text)
    text = re.sub(r"\b(إلى|الى|لحد|لغاية|حتى)\b", "-", text)
    text = text.replace("–", "-").replace("—", "-").replace("−", "-")
    text = _MULTI_SPACE_RE.sub(" ", text).strip()

    # Pattern 1: "18:1-5" or "18:1"
    m = re.fullmatch(r"(\d+)\s*:\s*(\d+)(?:\s*-\s*(\d+))?", text)
    if m:
        surah = resolve_surah_number(m.group(1))
        start = int(m.group(2))
        end = int(m.group(3)) if m.group(3) else start
        if start < 1 or end < start:
            raise ValueError(f"نطاق الآيات غير صحيح: {start}-{end}")
        return VerseReference(surah=surah, start_ayah=start, end_ayah=end)

    # Pattern 2: "18" alone -> whole surah
    if text.isdigit():
        return VerseReference(surah=resolve_surah_number(text), start_ayah=1, end_ayah=None)

    # Pattern 3: "<surah> <start> - <end>" or "<surah> <start>"
    m = re.fullmatch(r"(.+?)\s+(\d+)(?:\s*-\s*(\d+))?", text)
    if m:
        surah = resolve_surah_number(m.group(1))
        start = int(m.group(2))
        end = int(m.group(3)) if m.group(3) else start
        if start < 1 or end < start:
            raise ValueError(f"نطاق الآيات غير صحيح: {start}-{end}")
        return VerseReference(surah=surah, start_ayah=start, end_ayah=end)

    # Pattern 4: Surah name only -> whole surah
    surah = resolve_surah_number(text)
    return VerseReference(surah=surah, start_ayah=1, end_ayah=None)


def _strip_leading_bismillah(text: str, surah: int, ayah_num: int) -> str:
    """Remove duplicated Bismillah prefix that api.alquran.cloud prepends to ayah 1."""
    if surah in (1, 9) or ayah_num != 1:
        return text.strip()
    stripped = text.strip()
    if stripped.startswith(BISMILLAH_TEXT):
        return stripped[len(BISMILLAH_TEXT) :].strip()
    # Normalized prefix guard in case of slight Unicode variation
    parts = stripped.split()
    if len(parts) > 4:
        first_four_norm = normalize_arabic(" ".join(parts[:4]))
        if first_four_norm == normalize_arabic(BISMILLAH_TEXT):
            return " ".join(parts[4:]).strip()
    return stripped


def _fetch_edition(surah: int, edition: str, timeout: int = 20) -> dict[str, Any]:
    """Fetch a surah edition from API with local JSON caching."""
    cache_file = CACHE_DIR / f"surah_{surah:03d}_{edition}.json"
    if cache_file.is_file():
        return json.loads(cache_file.read_text(encoding="utf-8"))

    url = f"{QURAN_API_BASE}/surah/{surah}/{edition}"
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != 200 or "data" not in payload:
        raise RuntimeError(f"فشل تحميل السورة {surah} ({edition}) من API: {payload}")

    data = payload["data"]
    cache_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def load_surah(surah: int) -> tuple[str, list[Ayah]]:
    """Load verified Uthmani & simple-clean text for a full surah (cached locally)."""
    if not 1 <= surah <= 114:
        raise ValueError(f"رقم السورة يجب أن يكون بين 1 و 114 (المُدخل: {surah})")

    uthmani_data = _fetch_edition(surah, "quran-uthmani")
    try:
        simple_data = _fetch_edition(surah, "quran-simple-clean")
        simple_ayahs = simple_data.get("ayahs", [])
    except Exception:
        simple_ayahs = []

    surah_name = f"سورة {SURAH_NAMES_AR[surah]}"
    api_name = uthmani_data.get("name", "").strip()
    if api_name:
        surah_name = api_name

    ayahs: list[Ayah] = []
    for idx, item in enumerate(uthmani_data["ayahs"]):
        num = int(item["numberInSurah"])
        uthmani_text = _strip_leading_bismillah(item["text"], surah, num)
        if idx < len(simple_ayahs):
            simple_text = _strip_leading_bismillah(simple_ayahs[idx]["text"], surah, num)
        else:
            simple_text = normalize_arabic(uthmani_text)
        ayahs.append(
            Ayah(
                surah=surah,
                number_in_surah=num,
                text_uthmani=uthmani_text,
                text_simple=normalize_arabic(simple_text),
                surah_name_ar=surah_name,
            )
        )
    return surah_name, ayahs


def get_ayahs(ref: VerseReference) -> tuple[str, list[Ayah]]:
    """Retrieve the requested verified Ayah slice for a VerseReference."""
    surah_name, all_ayahs = load_surah(ref.surah)
    total = len(all_ayahs)
    start = ref.start_ayah
    end = ref.end_ayah if ref.end_ayah is not None else total
    if start > total or end > total:
        raise ValueError(
            f"{surah_name} فيها {total} آية فقط (طلبت {start}-{end})"
        )
    selected = all_ayahs[start - 1 : end]
    if ref.include_bismillah and ref.surah not in (1, 9) and start == 1:
        bismillah = Ayah(
            surah=ref.surah,
            number_in_surah=0,
            text_uthmani=BISMILLAH_TEXT,
            text_simple=normalize_arabic(BISMILLAH_TEXT),
            surah_name_ar=surah_name,
        )
        selected = [bismillah, *selected]
    return surah_name, selected


def clean_display_surah_name(surah: int) -> str:
    """Return a clean Arabic display title like 'سُورَةُ الكَهْفِ' or API name."""
    if 1 <= surah <= 114:
        return f"سورة {SURAH_NAMES_AR[surah]}"
    return ""


def save_local_cache(surah: int, edition: str, data: dict[str, Any]) -> Path:
    """Helper for tests or offline seeding of Quran JSON cache."""
    cache_file = CACHE_DIR / f"surah_{surah:03d}_{edition}.json"
    cache_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return cache_file
