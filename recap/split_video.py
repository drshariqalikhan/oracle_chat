#!/usr/bin/env python3
import argparse
import subprocess
import os
import json
from faster_whisper import WhisperModel

def split_video(video_path, output_dir, pause_threshold):
    # Load Whisper
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(video_path, beam_size=1)
    
    # Process chunks
    clips_data = []
    current_chunk = []
    last_end = 0.0
    for segment in segments:
        if segment.start - last_end > pause_threshold and current_chunk:
            clips_data.append(current_chunk)
            current_chunk = []
        current_chunk.append(segment)
        last_end = segment.end
    if current_chunk:
        clips_data.append(current_chunk)
    
    os.makedirs(output_dir, exist_ok=True)
    metadata = []
    
    # Export and generate files
    for i, chunk in enumerate(clips_data):
        start, end = chunk[0].start, chunk[-1].end
        duration = end - start
        text = " ".join([s.text for s in chunk]).strip()
        
        output_filename = f"clip_{i:03d}.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", str(start), "-i", video_path, "-t", str(duration),
            "-c", "copy", os.path.join(output_dir, output_filename)
        ])
        
        metadata.append({
            "clip_id": i, "clip_path": output_filename,
            "start": round(start, 2), "end": round(end, 2),
            "duration": round(duration, 2), "text": text
        })

    # Save JSON
    with open(os.path.join(output_dir, "clips_metadata.json"), "w") as f:
        json.dump(metadata, f, indent=2)

    # Save LLM-ready Markdown
    md_path = os.path.join(output_dir, "clips_for_llm.md")
    with open(md_path, "w") as f:
        f.write("# Video Context Analysis\n")
        f.write("Provide the overall topic/context of the video here to improve rewrites.\n\n")
        f.write("## Clips for Rewrite\n\n")
        for m in metadata:
            f.write(f"### Clip {m['clip_id']} (`{m['clip_path']}`)\n")
            f.write(f"- **Duration:** {m['duration']}s\n")
            f.write(f"- **Original Text:** \"{m['text']}\"\n")
            f.write("- **Rewrite:** \n\n")
    
    print(f"[+] Exported {len(metadata)} clips.")
    print(f"[+] Metadata: {os.path.join(output_dir, 'clips_metadata.json')}")
    print(f"[+] LLM Prompt: {md_path}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("video", help="Input MP4 file")
    parser.add_argument("--dir", default="clips", help="Output directory")
    parser.add_argument("--threshold", type=float, default=1.2, help="Pause threshold")
    args = parser.parse_args()
    split_video(args.video, args.dir, args.threshold)