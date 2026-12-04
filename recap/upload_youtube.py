import os
import json

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# YouTube upload permission
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def get_authenticated_service():
    flow = InstalledAppFlow.from_client_secrets_file(
        "client_secrets.json",
        SCOPES
    )

    creds = flow.run_local_server(
        port=8080,
        open_browser=False
    )

    return build("youtube", "v3", credentials=creds)


def upload_video(
    video_path,
    title,
    description,
    tags=None,
    category_id="23",
    privacy_status="private"
):
    if not os.path.exists(video_path):
        raise FileNotFoundError(
            f"Video not found: {video_path}"
        )

    youtube = get_authenticated_service()

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags or [],
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        resumable=True,
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    print(f"\nUploading: {video_path}")

    response = None

    while response is None:
        status, response = request.next_chunk()

        if status:
            print(
                f"Progress: {int(status.progress() * 100)}%"
            )

    video_id = response["id"]

    print("\nUpload complete!")
    print(f"https://youtube.com/watch?v={video_id}")

    return video_id


if __name__ == "__main__":

    VIDEO_FILE = "final_comedic_recap.mp4"
    SCRIPT_JSON = "final_comedic_recap_script.json"

    video_title = "The Hunting Wives - Chaotic Comedic Recap"

    if os.path.exists(SCRIPT_JSON):
        with open(SCRIPT_JSON, "r", encoding="utf-8") as f:
            video_title = json.load(f).get(
                "title",
                video_title
            )

    VIDEO_DESCRIPTION = """
A comedic recap of small-town secrets, terrible decisions, and non-stop drama.

Like and subscribe for more recaps!
"""

    VIDEO_TAGS = [
        "comedy recap",
        "tv recap",
        "funny commentary",
        "satire"
    ]

    upload_video(
        video_path=VIDEO_FILE,
        title=video_title,
        description=VIDEO_DESCRIPTION,
        tags=VIDEO_TAGS,
        category_id="23",
        privacy_status="private"
    )