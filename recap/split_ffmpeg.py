import os
import re
import subprocess

def get_video_duration(input_path):
    """Gets the total duration of the video in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        input_path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
    return float(result.stdout.strip())

def split_video_by_scenes(input_path, output_dir, threshold=0.45, min_scene_len=3.0, max_scene_len=15.0):
    """
    Detects scene changes using FFmpeg, enforces min/max clip lengths, and splits the video.
    """
    os.makedirs(output_dir, exist_ok=True)
    total_duration = get_video_duration(input_path)
    
    print(f"Analyzing '{input_path}' (Total: {total_duration:.1f}s | Min: {min_scene_len}s | Max: {max_scene_len}s)...")
    
    detect_cmd = [
        "ffmpeg",
        "-i", input_path,
        "-filter:v", f"select='gt(scene,{threshold})',showinfo",
        "-f", "null",
        "-"
    ]
    
    process = subprocess.run(detect_cmd, stderr=subprocess.PIPE, text=True)
    
    # Step 1: Collect valid scene cuts (ignoring cuts closer than min_scene_len)
    raw_cuts = [0.0]
    for line in process.stderr.splitlines():
        if "pts_time:" in line:
            match = re.search(r"pts_time:([0-9.]+)", line)
            if match:
                current_time = float(match.group(1))
                # Ensure cut respects min_scene_len from previous cut AND leaves enough video at the end
                if (current_time - raw_cuts[-1]) >= min_scene_len and (total_duration - current_time) >= min_scene_len:
                    raw_cuts.append(current_time)
    
    raw_cuts.append(total_duration)
    
    # Step 2: Subdivide any scene longer than max_scene_len
    final_timestamps = [0.0]
    for i in range(len(raw_cuts) - 1):
        segment_start = raw_cuts[i]
        segment_end = raw_cuts[i + 1]
        
        # Keep inserting cuts while the remaining segment is longer than max_scene_len
        while (segment_end - final_timestamps[-1]) > max_scene_len:
            next_cut = final_timestamps[-1] + max_scene_len
            
            # Avoid leaving a tiny leftover stub shorter than min_scene_len at the end of the scene
            if (segment_end - next_cut) < min_scene_len:
                break
                
            final_timestamps.append(next_cut)
            
        if segment_end < total_duration:
            final_timestamps.append(segment_end)
            
    print(f"Created {len(final_timestamps)} clips. Exporting...")
    
    # Step 3: Export all clips
    for i in range(len(final_timestamps)):
        start_time = final_timestamps[i]
        end_time = final_timestamps[i + 1] if (i + 1 < len(final_timestamps)) else total_duration
        duration = end_time - start_time
        
        output_file = os.path.join(output_dir, f"scene_{i+1:03d}.mp4")
        
        split_cmd = [
            "ffmpeg",
            "-y",
            "-ss", str(start_time),
            "-i", input_path,
            "-t", str(duration),
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "22",
            "-c:a", "aac",
            "-loglevel", "error",
            output_file
        ]
        
        subprocess.run(split_cmd)
        print(f"Saved: {output_file} ({duration:.1f}s)")

    print("Done!")

if __name__ == "__main__":
    INPUT_VIDEO = "downloads/hunting_vid.mp4"
    OUTPUT_FOLDER = "output"
    
    # TUNE THESE VALUES:
    SCENE_THRESHOLD = 0.45   # Higher = fewer visual cuts
    MIN_CLIP_SECONDS = 3.0   # Minimum allowed clip length
    MAX_CLIP_SECONDS = 8.0  # Maximum allowed clip length
    
    if os.path.exists(INPUT_VIDEO):
        split_video_by_scenes(
            INPUT_VIDEO, 
            OUTPUT_FOLDER, 
            threshold=SCENE_THRESHOLD, 
            min_scene_len=MIN_CLIP_SECONDS,
            max_scene_len=MAX_CLIP_SECONDS
        )
    else:
        print(f"Error: Could not find '{INPUT_VIDEO}'")
