#!/usr/bin/env python3
import argparse
import subprocess
import os
import json
import whisper

def split_video(video_path, output_dir, pause_threshold):
    # Load the Large V3 model (much more accurate)
    print(f"[*] Loading Whisper Large-v3 model...")
    model = whisper.load_model("large-v3")

    print(f"[*] Transcribing and detecting pauses...")
    # Using 'large-v3' naturally provides better segmentation based on punctuation
    result = model.transcribe(video_path, word_timestamps=True)
    
    # We will use the segments provided by the model directly.
    # Large-v3 is very good at breaking segments on natural pauses.
    segments = result['segments']
    
    metadata = []
    os.makedirs(output_dir, exist_ok=True)

    print(f"[+] Exporting clips based on Large-v3 segmentation...")
    
    for i, seg in enumerate(segments):
        start = seg['start']
        end = seg['end']
        text = seg['text'].strip()
        
        # Skip very short segments (noise/glitches)
        if (end - start) < 0.5: continue
        
        output_filename = f"clip_{i:03d}.mp4"
        output_path = os.path.join(output_dir, output_filename)
        
        # FFmpeg copy
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", str(start), "-i", video_path, "-t", str(end - start),
            "-c", "copy", output_path
        ])
        
        metadata.append({
            "clip_id": i, "clip_path": output_filename,
            "start": round(start, 2), "end": round(end, 2),
            "text": text
        })
        print(f"  -> Exported: {output_filename} | Text: {text[:50]}...")

    # Save outputs
    with open(os.path.join(output_dir, "clips_metadata.json"), "w") as f:
        json.dump(metadata, f, indent=2)

    with open(os.path.join(output_dir, "clips_for_llm.md"), "w") as f:
        f.write("# Video Context\n\n## Clips\n\n")
        for m in metadata:
            f.write(f"### Clip {m['clip_id']}\n- **Text:** \"{m['text']}\"\n- **Rewrite:** \n\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("video", help="Input MP4 file")
    parser.add_argument("--dir", default="clips", help="Output directory")
    # Note: large-v3 handles segmentation so well that 
    # manual pause threshold is often unnecessary, 
    # but we keep the structure for flexibility.
    args = parser.parse_args()
    ###
    split_video(args.video, args.dir, 0)