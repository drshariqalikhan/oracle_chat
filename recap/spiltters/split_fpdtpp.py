import os
import re
import subprocess
from scenedetect import open_video, SceneManager, AdaptiveDetector, FrameTimecode, split_video_ffmpeg

def get_ffmpeg_visual_cuts(input_path, threshold=0.35):
    """Pass 1: Returns visual cut timestamps (in seconds) detected by FFmpeg."""
    print(f"Pass 1/3: Scanning video with FFmpeg (threshold={threshold})...")
    cmd = [
        "ffmpeg",
        "-i", input_path,
        "-filter:v", f"select='gt(scene,{threshold})',showinfo",
        "-f", "null",
        "-"
    ]
    process = subprocess.run(cmd, stderr=subprocess.PIPE, text=True)
    
    cuts = []
    for line in process.stderr.splitlines():
        if "pts_time:" in line:
            match = re.search(r"pts_time:([0-9.]+)", line)
            if match:
                cuts.append(float(match.group(1)))
    return cuts

def get_pyscenedetect_cuts(video, adaptive_threshold=2.8):
    """Pass 2: Returns visual cut timestamps (in seconds) detected by PySceneDetect."""
    print(f"Pass 2/3: Scanning video with PySceneDetect (adaptive_threshold={adaptive_threshold})...")
    scene_manager = SceneManager()
    scene_manager.add_detector(
        AdaptiveDetector(adaptive_threshold=adaptive_threshold, min_scene_len=0)
    )
    scene_manager.detect_scenes(video, show_progress=True)
    
    scenes = scene_manager.get_scene_list()
    return [start_tc.get_seconds() for start_tc, _ in scenes[1:]]

def get_audio_pauses(input_path, noise_db=-35, min_pause_sec=0.8):
    """
    Pass 3: Uses FFmpeg silencedetect to find pauses between words.
    Returns a list of tuples: (pause_start, pause_end, pause_midpoint)
    """
    print(f"Pass 3/3: Scanning audio for pauses (noise < {noise_db}dB, min duration {min_pause_sec}s)...")
    cmd = [
        "ffmpeg",
        "-i", input_path,
        "-af", f"silencedetect=noise={noise_db}dB:d={min_pause_sec}",
        "-f", "null",
        "-"
    ]
    process = subprocess.run(cmd, stderr=subprocess.PIPE, text=True)
    
    pauses = []
    current_start = None
    
    for line in process.stderr.splitlines():
        if "silence_start:" in line:
            match = re.search(r"silence_start:\s*([0-9.]+)", line)
            if match:
                current_start = float(match.group(1))
        elif "silence_end:" in line and current_start is not None:
            match = re.search(r"silence_end:\s*([0-9.]+)", line)
            if match:
                end_time = float(match.group(1))
                midpoint = (current_start + end_time) / 2.0
                pauses.append((current_start, end_time, midpoint))
                current_start = None
                
    return pauses

def is_near_audio_pause(timestamp, pauses, buffer_sec=0.5):
    """Checks if a visual cut falls inside an audio pause (with a small buffer)."""
    for p_start, p_end, _ in pauses:
        if (p_start - buffer_sec) <= timestamp <= (p_end + buffer_sec):
            return True
    return False

def split_by_av_consensus(
    input_path,
    output_dir,
    ffmpeg_threshold=0.35,
    adaptive_threshold=2.8,
    noise_db=-35,
    min_pause_sec=0.8,
    tolerance_sec=0.5,
    require_all_three=True,
    min_scene_len=None,
    max_scene_len=None
):
    """
    Combines FFmpeg visual cuts, PySceneDetect cuts, and FFmpeg audio pauses
    to split the video on agreed scene boundaries.
    """
    os.makedirs(output_dir, exist_ok=True)
    
    video = open_video(input_path)
    fps = video.frame_rate
    total_duration = video.duration.get_seconds()
    
    # 1. Run all three detection passes
    ffmpeg_cuts = get_ffmpeg_visual_cuts(input_path, threshold=ffmpeg_threshold)
    psd_cuts = get_pyscenedetect_cuts(video, adaptive_threshold=adaptive_threshold)
    audio_pauses = get_audio_pauses(input_path, noise_db=noise_db, min_pause_sec=min_pause_sec)
    
    print(f"\nRaw detections -> FFmpeg Visual: {len(ffmpeg_cuts)} | PySceneDetect: {len(psd_cuts)} | Audio Pauses: {len(audio_pauses)}")
    
    # 2. Evaluate candidate cuts across all three signals
    agreed_cuts = [0.0]
    min_sec = min_scene_len if min_scene_len is not None else 0.0
    
    # Combine unique visual candidates from both visual detectors
    all_visual_candidates = sorted(psd_cuts + [
        f_t for f_t in ffmpeg_cuts if not any(abs(f_t - p_t) <= tolerance_sec for p_t in psd_cuts)
    ])
    
    for cand_time in all_visual_candidates:
        has_psd = any(abs(p_t - cand_time) <= tolerance_sec for p_t in psd_cuts)
        has_ffmpeg = any(abs(f_t - cand_time) <= tolerance_sec for f_t in ffmpeg_cuts)
        has_audio_pause = is_near_audio_pause(cand_time, audio_pauses, buffer_sec=tolerance_sec)
        
        votes = sum([has_psd, has_ffmpeg, has_audio_pause])
        
        # Strict mode: all 3 must agree | Majority mode: at least 2 of 3 must agree
        is_valid = (votes == 3) if require_all_three else (votes >= 2)
        
        if is_valid:
            if (cand_time - agreed_cuts[-1]) >= min_sec and (total_duration - cand_time) >= min_sec:
                agreed_cuts.append(cand_time)
                
    agreed_cuts.append(total_duration)
    
    # 3. Apply optional max_scene_len subdivision
    final_timestamps = [0.0]
    for i in range(len(agreed_cuts) - 1):
        seg_end = agreed_cuts[i + 1]
        
        if max_scene_len is not None:
            while (seg_end - final_timestamps[-1]) > max_scene_len:
                next_cut = final_timestamps[-1] + max_scene_len
                if (seg_end - next_cut) < min_sec:
                    break
                final_timestamps.append(next_cut)
                
        if seg_end < total_duration:
            final_timestamps.append(seg_end)
            
    final_timestamps.append(total_duration)
    
    # 4. Export final clips
    final_scenes = [
        (FrameTimecode(timecode=final_timestamps[i], fps=fps),
         FrameTimecode(timecode=final_timestamps[i + 1], fps=fps))
        for i in range(len(final_timestamps) - 1)
    ]
    
    print(f"Consensus reached ({'3/3 strict' if require_all_three else '2/3 majority'}): {len(agreed_cuts) - 1} scenes -> {len(final_scenes)} final clips.")
    
    split_video_ffmpeg(
        input_path,
        final_scenes,
        output_dir=output_dir,
        output_file_template="scene_$SCENE_NUMBER.mp4",
        show_progress=True
    )
    print("Done!")

if __name__ == "__main__":
    INPUT_VIDEO = "downloads/hunting_vid.mp4"
    OUTPUT_FOLDER = "output"
    
    # Visual detection settings
    FFMPEG_THRESHOLD = 0.35
    ADAPTIVE_THRESHOLD = 2.8
    
    # Audio pause settings
    AUDIO_NOISE_DB = -35      # Lower (e.g., -45) if outdoors has wind/background noise; higher (-25) if quiet room
    MIN_PAUSE_SECONDS = 0.3   # Minimum length of pause between words to count as a break
    
    # Consensus rules
    TOLERANCE_SEC = 0.5       # How close visual cuts and audio pauses must align (in seconds)
    REQUIRE_ALL_THREE = True  # True = FFmpeg + PySceneDetect + Audio Pause must ALL agree
                              # False = Any 2 out of 3 agreeing is enough to cut
    
    # Optional duration limits (set to None to disable)
    MIN_CLIP_SECONDS = None
    MAX_CLIP_SECONDS = None
    
    if os.path.exists(INPUT_VIDEO):
        split_by_av_consensus(
            INPUT_VIDEO,
            OUTPUT_FOLDER,
            ffmpeg_threshold=FFMPEG_THRESHOLD,
            adaptive_threshold=ADAPTIVE_THRESHOLD,
            noise_db=AUDIO_NOISE_DB,
            min_pause_sec=MIN_PAUSE_SECONDS,
            tolerance_sec=TOLERANCE_SEC,
            require_all_three=REQUIRE_ALL_THREE,
            min_scene_len=MIN_CLIP_SECONDS,
            max_scene_len=MAX_CLIP_SECONDS
        )
    else:
        print(f"Error: Could not find '{INPUT_VIDEO}'")
