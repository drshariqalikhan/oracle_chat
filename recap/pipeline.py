#!/usr/bin/env python3
import os
import sys

# Importing your scripts
import download_video
import generate_clips
import clips2newvid
from dotenv import load_dotenv

# Always loads .env from the same folder as this script, even when run by cron
load_dotenv(Path(__file__).resolve().parent / ".env", override=True)

def run_pipeline(url):
    # --- Configuration ---
    DOWNLOAD_DIR = "downloads"
    OUTPUT_SEMANTIC_DIR = "output_semantic"
    MANIFEST_FILE = os.path.join(OUTPUT_SEMANTIC_DIR, "manifest.json")
    FINAL_VIDEO = "final_comedic_recap.mp4"
    API_KEY = os.environ.get("GEMINI_API_KEY") # Ensure this is set in your env

    if not API_KEY:
        print("Error: GEMINI_API_KEY environment variable not set.")
        return

    # 1. Download Video
    print(f"\n[Pipeline] Step 1: Downloading {url}...")
    download_video.download_youtube_video(url, output_dir=DOWNLOAD_DIR)
    
    # Identify the downloaded file (assuming one file in downloads)
    files = [f for f in os.listdir(DOWNLOAD_DIR) if f.endswith(('.mp4', '.mkv'))]
    if not files:
        print("Error: No video found after download.")
        return
    input_video_path = os.path.join(DOWNLOAD_DIR, files[0])

    # 2. Generate Clips and Manifest
    print(f"\n[Pipeline] Step 2: Generating clips from {input_video_path}...")
    generate_clips.split_video_semantically(
        input_path=input_video_path, 
        output_dir=OUTPUT_SEMANTIC_DIR, 
        api_key=API_KEY
    )

    # 3. Dub and Render New Video
    print(f"\n[Pipeline] Step 3: Creating comedic recap...")
    if os.path.exists(MANIFEST_FILE):
        clips2newvid.render_dubbed_video(
            manifest_path=MANIFEST_FILE, 
            output_video=FINAL_VIDEO, 
            style_prompt="Sarcastic, deadpan true-crime podcaster, dry wit.",
            voice_prompt="stuart_bell"
        )
        print(f"\n[Pipeline] Success! Video created: {FINAL_VIDEO}")
    else:
        print("Error: Manifest file was not created in step 2.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python pipeline.py <youtube_url>")
    else:
        run_pipeline(sys.argv[1])