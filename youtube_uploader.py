"""YouTube Data API v3 uploader for generated Quran videos.

Defaults to `private` privacy so the channel owner can review the video before
making it public. Requires `client_secret.json` from Google Cloud Console.
"""

from __future__ import annotations

from pathlib import Path

from config import YOUTUBE_CLIENT_SECRETS, YOUTUBE_DEFAULT_PRIVACY, YOUTUBE_TOKEN_FILE

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def _get_youtube_service():
    try:
        from google.auth.transport.requests import Request  # type: ignore[import-not-found]
        from google.oauth2.credentials import Credentials  # type: ignore[import-not-found]
        from google_auth_oauthlib.flow import InstalledAppFlow  # type: ignore[import-not-found]
        from googleapiclient.discovery import build  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "مكتبات يوتيوب غير مثبتة. شغّل:\n"
            "pip install google-api-python-client google-auth-oauthlib google-auth-httplib2"
        ) from exc

    if not YOUTUBE_CLIENT_SECRETS.is_file():
        raise FileNotFoundError(
            f"ملف صلاحيات يوتيوب غير موجود: {YOUTUBE_CLIENT_SECRETS}\n"
            "حمّله من Google Cloud Console (OAuth Desktop App) وضعه بجانب المشروع."
        )

    creds = None
    if YOUTUBE_TOKEN_FILE.is_file():
        creds = Credentials.from_authorized_user_file(str(YOUTUBE_TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(YOUTUBE_CLIENT_SECRETS), SCOPES
            )
            creds = flow.run_local_server(port=0)
        YOUTUBE_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds)


def build_quran_metadata(
    surah_name: str,
    start_ayah: int,
    end_ayah: int,
    reciter_label: str = "",
    is_short: bool = True,
) -> tuple[str, str, list[str]]:
    """Build clean Arabic title, description, and tags for YouTube."""
    ayah_range = f"الآية {start_ayah}" if start_ayah == end_ayah else f"الآيات {start_ayah}-{end_ayah}"
    title_parts = [f"تلاوة خاشعة من {surah_name} ({ayah_range})"]
    if reciter_label.strip():
        title_parts.append(reciter_label.strip())
    if is_short:
        title_parts.append("#Shorts")
    title = " | ".join(title_parts)[:100]

    description_lines = [
        f"تلاوة قرآنية من {surah_name} — {ayah_range}",
    ]
    if reciter_label.strip():
        description_lines.append(f"القارئ: {reciter_label.strip()}")
    description_lines.extend(
        [
            "",
            "﴿وَرَتِّلِ الْقُرْآنَ تَرْتِيلًا﴾",
            "",
            "#القرآن_الكريم #تلاوة_خاشعة #قرآن #تلاوات "
            + ("#Shorts #شورتس" if is_short else ""),
        ]
    )
    tags = [
        "القرآن الكريم",
        "تلاوة خاشعة",
        surah_name,
        "قرآن",
        "تلاوات",
        "Quran",
    ]
    if reciter_label.strip():
        tags.append(reciter_label.strip())
    if is_short:
        tags.extend(["Shorts", "شورتس"])

    return title, "\n".join(description_lines), tags


def upload_quran_video(
    video_path: Path,
    surah_name: str,
    start_ayah: int,
    end_ayah: int,
    reciter_label: str = "",
    is_short: bool = True,
    privacy_status: str = YOUTUBE_DEFAULT_PRIVACY,
) -> str:
    """Upload MP4 to YouTube and return its URL."""
    from googleapiclient.http import MediaFileUpload  # type: ignore[import-not-found]

    if privacy_status not in {"private", "unlisted", "public"}:
        privacy_status = "private"

    youtube = _get_youtube_service()
    title, description, tags = build_quran_metadata(
        surah_name=surah_name,
        start_ayah=start_ayah,
        end_ayah=end_ayah,
        reciter_label=reciter_label,
        is_short=is_short,
    )

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "22",  # People & Blogs (widely used for Quran/inspiration)
            "defaultLanguage": "ar",
            "defaultAudioLanguage": "ar",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]
    return f"https://www.youtube.com/watch?v={video_id}"
