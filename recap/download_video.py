#!/usr/bin/env python3
import argparse
import os
import shutil
import subprocess
import sys


def find_ytdlp_binary():
    """Locate yt-dlp in PATH or in the dedicated ~/yt-dlp-venv."""
    bin_path = shutil.which("yt-dlp")
    if bin_path:
        return bin_path

    venv_bin = os.path.expanduser("~/yt-dlp-venv/bin/yt-dlp")
    if os.path.exists(venv_bin):
        return venv_bin

    sys.exit(
        "Error: yt-dlp executable not found in PATH or ~/yt-dlp-venv/bin/yt-dlp."
    )


def download_youtube_video(url, output_dir=None, target_quality="best"):
    """
    Downloads the highest quality video and audio from a YouTube URL
    and merges them into an MP4 file.
    """
    yt_dlp = find_ytdlp_binary()

    # Default output dir inside ~/oracle_chat/recap/downloads
    if not output_dir:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        output_dir = os.path.join(base_dir, "downloads")

    os.makedirs(output_dir, exist_ok=True)

    # Format selector: best video + best audio merged into mp4
    if target_quality == "1080p":
        format_spec = "bestvideo[height<=1080]+bestaudio[ext=m4a]/best[height<=1080]"
    elif target_quality == "720p":
        format_spec = "bestvideo[height<=720]+bestaudio[ext=m4a]/best[height<=720]"
    else:
        # Highest available resolution (4K, 1440p, 1080p, etc.)
        format_spec = "bestvideo+bestaudio/best"

    output_template = os.path.join(output_dir, "%(title)s.%(ext)s")

    cmd = [
        yt_dlp,
        "-f", format_spec,
        "--merge-output-format", "mp4",
        "-o", output_template,
        "--no-playlist",
        "--print", "after_move:filepath",  # Prints final output file path
        url,
    ]

    print(f"[*] Downloading: {url}")
    print(f"[*] Saving to:   {output_dir}")
    print(f"[*] Engine:      {yt_dlp}")

    try:
        result = subprocess.run(cmd, check=True, text=True, capture_output=False)
        print("\n[+] Download completed successfully!")
    except subprocess.CalledProcessError as e:
        print(f"\n[-] Download failed with exit code {e.returncode}", file=sys.stderr)
        sys.exit(e.returncode)


def main():
    parser = argparse.ArgumentParser(
        description="Download high-quality YouTube videos to ~/oracle_chat/recap/downloads"
    )
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument(
        "--quality",
        choices=["best", "1080p", "720p"],
        default="best",
        help="Target video quality (default: best)",
    )
    parser.add_argument(
        "--outdir",
        default=None,
        help="Custom output directory (default: ~/oracle_chat/recap/downloads)",
    )

    args = parser.parse_args()
    download_youtube_video(args.url, output_dir=args.outdir, target_quality=args.quality)


if __name__ == "__main__":
    main()