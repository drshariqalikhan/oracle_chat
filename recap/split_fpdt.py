import os
import re
import subprocess
from scenedetect import open_video, SceneManager, AdaptiveDetector, FrameTimecode, split_video_ffmpeg

def get_ffmpeg_cuts(input_path, threshold=0.35):
    """Returns a list of cut timestamps (in seconds) detected by FFmpeg."""
    print(f"Pass 1/2: Scanning with FFmpeg (threshold={threshold})...")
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

def get_pyscenedetect_cuts(video, adaptive_threshold=3.0):
    """Returns a list of cut timestamps (in seconds) detected by PySceneDetect."""
    print(f"Pass 2/2: Scanning with PySceneDetect (adaptive_threshold={adaptive_threshold})...")
    scene_manager = SceneManager()
    scene_manager.add_detector(
        AdaptiveDetector(adaptive_threshold=adaptive_threshold, min_scene_len=0)
    )
    scene_manager.detect_scenes(video, show_progress=True)
    
    # Extract the start time of every scene after the first one (0.0s)
    scenes = scene_manager.get_scene_list()
    cuts = [start_tc.get_seconds() for start_tc, _ in scenes[1:]]
    return cuts

def split_by_consensus(
    input_path,
    output_dir,
    ffmpeg_threshold=0.35,
    adaptive_threshold=3.0,
    tolerance_sec=0.5,
    min_scene_len=None,
    max_scene_len=None
):
    """
    Runs both FFmpeg and PySceneDetect, keeps only cuts where both agree,
    applies optional min/max limits, and exports the final scenes.
    """
    os.makedirs(output_dir, exist_ok=True)
    
    video = open_video(input_path)
    fps = video.frame_rate
    total_duration = video.duration.get_seconds()
    
    # 1. Get cuts from both detectors
    ffmpeg_cuts = get_ffmpeg_cuts(input_path, threshold=ffmpeg_threshold)
    psd_cuts = get_pyscenedetect_cuts(video, adaptive_threshold=adaptive_threshold)
    
    print(f"\nRaw cuts found -> FFmpeg: {len(ffmpeg_cuts)} | PySceneDetect: {len(psd_cuts)}")
    
    # 2. Find consensus cuts (where both detectors found a cut within `tolerance_sec`)
    agreed_cuts = [0.0]
    min_sec = min_scene_len if min_scene_len is not None else 0.0
    
    for psd_time in psd_cuts:
        # Check if FFmpeg detected a cut within tolerance_sec of PySceneDetect's cut
        matching_ffmpeg = [f_time for f_time in ffmpeg_cuts if abs(f_time - psd_time) <= tolerance_sec]
        
        if matching_ffmpeg:
            # Average the two timestamps for pinpoint accuracy
            consensus_time = (psd_time + matching_ffmpeg[0]) / 2.0
            
            # Enforce min_scene_len (if set)
            if (consensus_time - agreed_cuts[-1]) >= min_sec and (total_duration - consensus_time) >= min_sec:
                agreed_cuts.append(consensus_time)
                
    agreed_cuts.append(total_duration)
    
    # 3. Apply max_scene_len subdivision (if set)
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
    
    # 4. Convert timestamps back to PySceneDetect FrameTimecodes for clean FFmpeg export
    final_scenes = []
    for i in range(len(final_timestamps) - 1):
        start_tc = FrameTimecode(timecode=final_timestamps[i], fps=fps)
        end_tc = FrameTimecode(timecode=final_timestamps[i + 1], fps=fps)
        final_scenes.append((start_tc, end_tc))
        
    print(f"Consensus reached: {len(agreed_cuts) - 1} agreed scenes -> {len(final_scenes)} final clips.")
    
    # 5. Export final clips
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
    
    # Detector sensitivity settings (keep slightly sensitive so real cuts aren't missed before voting)
    FFMPEG_THRESHOLD = 0.35
    ADAPTIVE_THRESHOLD = 2.8
    AGREEMENT_TOLERANCE_SEC = 0.5  # Max gap (in seconds) allowed between FFmpeg & PySceneDetect cuts
    
    # Optional duration limits (set to None to disable)
    MIN_CLIP_SECONDS = 7
    MAX_CLIP_SECONDS = 15
    
    if os.path.exists(INPUT_VIDEO):
        split_by_consensus(
            INPUT_VIDEO,
            OUTPUT_FOLDER,
            ffmpeg_threshold=FFMPEG_THRESHOLD,
            adaptive_threshold=ADAPTIVE_THRESHOLD,
            tolerance_sec=AGREEMENT_TOLERANCE_SEC,
            min_scene_len=MIN_CLIP_SECONDS,
            max_scene_len=MAX_CLIP_SECONDS
        )
    else:
        print(f"Error: Could not find '{INPUT_VIDEO}'")
