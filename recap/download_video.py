#!/usr/bin/env python3
import argparse
import os
import shutil
import subprocess
import sys


def find_ytdlp_binary():
    bin_path = shutil.which("yt-dlp")
    if bin_path:
        return bin_path
    venv_bin = os.path.expanduser("~/yt-dlp-venv/bin/yt-dlp")
    if os.path.exists(venv_bin):
        return venv_bin
    sys.exit("Error: yt-dlp executable not found.")


def download_youtube_video(url, output_dir=None, target_quality="1080p", cookies_file=None):
    yt_dlp = find_ytdlp_binary()
    base_dir = os.path.dirname(os.path.abspath(__file__))

    if not output_dir:
        output_dir = os.path.join(base_dir, "downloads")
    os.makedirs(output_dir, exist_ok=True)

    if not cookies_file:
        default_cookies = os.path.join(base_dir, "cookies.txt")
        if os.path.exists(default_cookies):
            cookies_file = default_cookies

    # Target specific h264+aac formats for Remotion compatibility
    if target_quality == "1080p":
        format_spec = "137+140/bestvideo[height<=1080]+bestaudio/best[height<=1080]"
    elif target_quality == "720p":
        format_spec = "136+140/bestvideo[height<=720]+bestaudio/best[height<=720]"
    else:
        format_spec = "bestvideo+bestaudio/best"

    output_template = os.path.join(output_dir, "%(title)s.%(ext)s")

    cmd = [
        yt_dlp,
        "-f", format_spec,
        "--merge-output-format", "mp4",
        "-o", output_template,
        "--no-playlist",
    ]

    if cookies_file and os.path.exists(cookies_file):
        print(f"[*] Using cookies from: {cookies_file}")
        cmd.extend(["--cookies", cookies_file])

    cmd.append(url)

    print(f"[*] Downloading: {url}")
    print(f"[*] Quality:     {target_quality}")
    print(f"[*] Saving to:   {output_dir}")

    try:
        subprocess.run(cmd, check=True)
        print("\n[+] Download completed successfully!")
    except subprocess.CalledProcessError as e:
        print(f"\n[-] Download failed with exit code {e.returncode}", file=sys.stderr)
        sys.exit(e.returncode)


def main():
    parser = argparse.ArgumentParser(description="Download high-quality YouTube videos")
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument("--quality", choices=["1080p", "720p", "best"], default="1080p")
    parser.add_argument("--outdir", default=None)
    parser.add_argument("--cookies", default=None)

    args = parser.parse_args()
    download_youtube_video(args.url, output_dir=args.outdir, target_quality=args.quality, cookies_file=args.cookies)


if __name__ == "__main__":
    # main()
    pass