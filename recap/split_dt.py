import os
from scenedetect import open_video, SceneManager, AdaptiveDetector, split_video_ffmpeg

def split_with_pyscenedetect(
    input_path, 
    output_dir, 
    adaptive_threshold=3.0, 
    min_scene_len=None, 
    max_scene_len=None
):
    """
    Detects scenes using PySceneDetect's AdaptiveDetector, enforces optional min/max clip durations,
    and splits the video using FFmpeg.
    """
    os.makedirs(output_dir, exist_ok=True)
    
    video = open_video(input_path)
    fps = video.frame_rate
    
    # Default to 0 frames if min_scene_len is None
    min_frames = int(min_scene_len * fps) if min_scene_len is not None else 0
    min_sec_check = min_scene_len if min_scene_len is not None else 0.0
    
    print(f"Analyzing '{input_path}' (Min: {min_scene_len}s | Max: {max_scene_len}s)...")
    
    scene_manager = SceneManager()
    scene_manager.add_detector(
        AdaptiveDetector(
            adaptive_threshold=adaptive_threshold,
            min_scene_len=min_frames
        )
    )
    
    scene_manager.detect_scenes(video, show_progress=True)
    raw_scenes = scene_manager.get_scene_list()
    
    if not raw_scenes:
        raw_scenes = [(video.base_timecode, video.duration)]
        
    # Only subdivide scenes if max_scene_len is provided (not None)
    final_scenes = []
    for start_tc, end_tc in raw_scenes:
        current_start = start_tc
        
        if max_scene_len is not None:
            while (end_tc.get_seconds() - current_start.get_seconds()) > max_scene_len:
                next_cut = current_start + max_scene_len
                
                if (end_tc.get_seconds() - next_cut.get_seconds()) < min_sec_check:
                    break
                    
                final_scenes.append((current_start, next_cut))
                current_start = next_cut
            
        final_scenes.append((current_start, end_tc))
        
    print(f"\nFound {len(raw_scenes)} natural scenes -> Split into {len(final_scenes)} final clips.")
    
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
    
    ADAPTIVE_THRESHOLD = 3.0
    MIN_CLIP_SECONDS = None  # Set to None for no minimum limit, or a number like 3.0
    MAX_CLIP_SECONDS = None  # Set to None for no maximum limit, or a number like 15.0
    
    if os.path.exists(INPUT_VIDEO):
        split_with_pyscenedetect(
            INPUT_VIDEO,
            OUTPUT_FOLDER,
            adaptive_threshold=ADAPTIVE_THRESHOLD,
            min_scene_len=MIN_CLIP_SECONDS,
            max_scene_len=MAX_CLIP_SECONDS
        )
    else:
        print(f"Error: Could not find '{INPUT_VIDEO}'")
