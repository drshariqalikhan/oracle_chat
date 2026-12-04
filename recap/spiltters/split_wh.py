import os
import wave
import subprocess
import numpy as np
from faster_whisper import WhisperModel

def get_video_duration(input_path):
    """Gets total video duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        input_path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
    return float(result.stdout.strip())

def extract_audio_array(input_path, temp_wav="temp_whisper_audio.wav"):
    """Extracts 16kHz mono audio via FFmpeg into a NumPy float32 array to bypass PyAV."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i", input_path,
        "-ar", "16000",
        "-ac", "1",
        "-c:a", "pcm_s16le",
        "-loglevel", "error",
        temp_wav
    ]
    subprocess.run(cmd, check=True)
    
    with wave.open(temp_wav, "rb") as wf:
        raw_bytes = wf.readframes(wf.getnframes())
        audio_array = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        
    if os.path.exists(temp_wav):
        os.remove(temp_wav)
        
    return audio_array

def split_by_whisper_pauses(
    input_path,
    output_dir,
    model_size="medium",
    pause_multiplier=4.0,
    min_abs_pause=None,
    min_scene_len=None,
    max_scene_len=None
):
    os.makedirs(output_dir, exist_ok=True)
    total_duration = get_video_duration(input_path)
    
    print(f"Loading Whisper model ('{model_size}')...")
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    
    print(f"Extracting audio and transcribing '{input_path}'...")
    audio_data = extract_audio_array(input_path)
    segments, _ = model.transcribe(audio_data, word_timestamps=True)
    
    words = []
    for segment in segments:
        if segment.words:
            for w in segment.words:
                words.append((w.start, w.end, w.word.strip()))
                
    if len(words) < 2:
        print("Not enough spoken words detected to calculate pauses.")
        return

    gaps = []
    for i in range(len(words) - 1):
        prev_end = words[i][1]
        next_start = words[i + 1][0]
        gap = max(0.0, next_start - prev_end)
        midpoint = (prev_end + next_start) / 2.0
        gaps.append((gap, midpoint, words[i][2], words[i + 1][2]))

    non_zero_gaps = [g[0] for g in gaps if g[0] > 0.02]
    typical_gap = float(np.median(non_zero_gaps)) if non_zero_gaps else 0.25
    
    floor = min_abs_pause if min_abs_pause is not None else typical_gap
    dynamic_threshold = max(typical_gap * pause_multiplier, floor)
    
    print(f"\nAnalyzed {len(words)} words.")
    print(f"Median pause between words: {typical_gap:.2f}s -> Scene cut threshold: > {dynamic_threshold:.2f}s")

    raw_cuts = [0.0]
    min_sec = min_scene_len if min_scene_len is not None else 0.0
    
    for gap, midpoint, word_before, word_after in gaps:
        if gap >= dynamic_threshold:
            if (midpoint - raw_cuts[-1]) >= min_sec and (total_duration - midpoint) >= min_sec:
                raw_cuts.append(midpoint)
                print(f"  [Cut @ {midpoint:6.2f}s] Pause of {gap:.2f}s between '{word_before}' ... '{word_after}'")

    raw_cuts.append(total_duration)

    final_timestamps = [0.0]
    for i in range(len(raw_cuts) - 1):
        seg_end = raw_cuts[i + 1]
        
        if max_scene_len is not None:
            while (seg_end - final_timestamps[-1]) > max_scene_len:
                next_cut = final_timestamps[-1] + max_scene_len
                if (seg_end - next_cut) < min_sec:
                    break
                final_timestamps.append(next_cut)
                
        if seg_end < total_duration:
            final_timestamps.append(seg_end)
            
    final_timestamps.append(total_duration)

    print(f"\nExporting {len(final_timestamps) - 1} scenes to '{output_dir}'...")
    for i in range(len(final_timestamps) - 1):
        start_time = final_timestamps[i]
        duration = final_timestamps[i + 1] - start_time
        output_file = os.path.join(output_dir, f"scene_{i+1:03d}.mp4")
        
        cmd = [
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
        subprocess.run(cmd)
        print(f"Saved: {output_file} ({duration:.1f}s)")

    print("Done!")

if __name__ == "__main__":
    INPUT_VIDEO = "downloads/hunting_vid.mp4"
    OUTPUT_FOLDER = "output"
    
    WHISPER_MODEL = "medium"
    PAUSE_MULTIPLIER = 4.0
    MIN_ABS_PAUSE = None
    
    MIN_CLIP_SECONDS = None
    MAX_CLIP_SECONDS = None
    
    if os.path.exists(INPUT_VIDEO):
        split_by_whisper_pauses(
            INPUT_VIDEO,
            OUTPUT_FOLDER,
            model_size=WHISPER_MODEL,
            pause_multiplier=PAUSE_MULTIPLIER,
            min_abs_pause=MIN_ABS_PAUSE,
            min_scene_len=MIN_CLIP_SECONDS,
            max_scene_len=MAX_CLIP_SECONDS
        )
    else:
        print(f"Error: Could not find '{INPUT_VIDEO}'")
