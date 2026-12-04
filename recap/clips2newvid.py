import os, json, subprocess
import scipy.io.wavfile
from pydantic import BaseModel
from litellm import completion
from pocket_tts import TTSModel

# 1. Input Manifest Schema (matches output_semantic/manifest.json)
class WordTiming(BaseModel):
    word: str
    start: float
    end: float

class ClipRecord(BaseModel):
    clip_id: str
    clip_path: str
    source_start_sec: float
    source_end_sec: float
    duration_sec: float
    word_index_range: list[int]
    semantic_group_text: str
    small_transcript: str
    medium_words: list[WordTiming]

class VideoManifest(BaseModel):
    source_video: str
    source_duration_sec: float
    total_clips: int
    clips: list[ClipRecord]

# 2. Output Schema for the Comedic Commentary LLM
class DubbedSegment(BaseModel):
    clip_id: str
    commentary_line: str

class ComedicDubPlan(BaseModel):
    title: str
    segments: list[DubbedSegment]

def run_cmd(cmd, capture=False):
    return subprocess.run(cmd, stdout=subprocess.PIPE if capture else None, text=True, check=True)

def get_audio_duration(audio_path):
    out = run_cmd(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", audio_path], capture=True).stdout.strip()
    return float(out)

# def write_comedic_script(manifest: VideoManifest, style_prompt: str, llm_model: str, api_key: str) -> ComedicDubPlan:
#     catalog_lines = []
#     for c in manifest.clips:
#         effective_dur = round(c.medium_words[-1].end + 0.5, 2) if c.medium_words else c.duration_sec
#         effective_dur = min(effective_dur, c.duration_sec)
#         max_words = max(5, int(effective_dur * 2.5))  # ~150 WPM speaking target
#         catalog_lines.append(
#             f"- {c.clip_id} (duration: {effective_dur}s, target ~{max_words} words max): {c.small_transcript}"
#         )

#     prompt = f"""You are a comedy writer creating a hilarious, fast-paced dubbed recap video.
# STYLE DIRECTION: {style_prompt}

# Below is the chronological list of available video clips and what happens in each scene.
# Select the best clips in chronological order (you may skip slow filler clips, or include all of them) and write a punchy voiceover commentary line for each selected clip of atleast 5 minute duration.

# CRITICAL RULES:
# 1. NEVER mention YouTube, channels, subscribing, or the original narrator—treat this as an original comedic voiceover.
# 2. Match the pacing: keep each `commentary_line` within the clip's suggested word limit so the voiceover fits naturally over the footage.
# 3. Maintain comedic continuity from clip to clip so the whole recap tells one cohesive, funny story.
# 4. Only use valid `clip_id` values from the list below.

# Available Clips:
# {chr(10).join(catalog_lines)}"""

#     print(f"Generating comedic commentary script with {llm_model}...")
#     res = completion(
#         model=llm_model,
#         messages=[{"role": "user", "content": prompt}],
#         response_format=ComedicDubPlan,
#         api_key=api_key
#     )
#     return ComedicDubPlan.model_validate_json(res.choices[0].message.content)

def write_comedic_script(manifest: VideoManifest, style_prompt: str, llm_model: str, api_key: str) -> ComedicDubPlan:
    catalog_lines = []
    for c in manifest.clips:
        # Use full clip duration (trimming only extreme trailing silence beyond 1.5s after last word)
        effective_dur = round(min(c.duration_sec, c.medium_words[-1].end + 1.5), 2) if c.medium_words else c.duration_sec
        target_words = max(12, int(effective_dur * 2.6))  # ~155 WPM to hit 5+ minutes total
        catalog_lines.append(
            f"- {c.clip_id} (duration: {effective_dur}s, aim for ~{target_words} words): {c.small_transcript}"
        )

    prompt = f"""You are a comedy writer creating a full-length, hilarious dubbed recap video that MUST be AT LEAST 5 MINUTES LONG (750 to 900 words total across all segments).
STYLE DIRECTION: {style_prompt}

Below is the complete chronological list of all {len(manifest.clips)} video clips (totaling ~5.5 minutes of footage).

CRITICAL RULES:
1. INCLUDE ALL {len(manifest.clips)} CLIPS in strict chronological order (`clip_001` to `clip_{len(manifest.clips):03d}`). Do NOT skip clips—you need all of them to reach the 5-minute minimum runtime.
2. QUICK INTRODUCTION (`clip_001`): Open the very first clip with a fast, funny 1-sentence channel/video hook introducing this chaotic story before diving straight into the plot.
3. FULL-LENGTH PACING: Hit the suggested word count for EVERY clip (~2.5 words per second of clip duration) with rich comedic details, jokes, and sarcastic observations so the total spoken runtime exceeds 5 minutes.
4. CALL TO ACTION OUTRO (`clip_{len(manifest.clips):03d}`): End the final clip by wrapping up the story and delivering a funny, on-brand call to **like the video and subscribe** to the channel.
5. Do NOT mention the *original* creator's channel—present this as your own comedic recap show.

Available Clips:
{chr(10).join(catalog_lines)}"""

    print(f"Generating 5+ minute comedic commentary script across all {len(manifest.clips)} clips with {llm_model}...")
    res = completion(
        model=llm_model,
        messages=[{"role": "user", "content": prompt}],
        response_format=ComedicDubPlan,
        api_key=api_key
    )
    return ComedicDubPlan.model_validate_json(res.choices[0].message.content)

def render_dubbed_video(manifest_path, output_video, style_prompt, llm_model="gemini/gemini-3.1-flash-lite-preview", voice_prompt="javert"):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY. Run: export GEMINI_API_KEY='your_key'")

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = VideoManifest.model_validate_json(f.read())

    clip_map = {c.clip_id: c for c in manifest.clips}
    plan = write_comedic_script(manifest, style_prompt, llm_model, api_key)

    # Load Pocket-TTS once in memory and precompute the voice state
    print(f"\nLoading Pocket-TTS model & voice ('{voice_prompt}')...")
    tts_model = TTSModel.load_model()
    voice_state = tts_model.get_state_for_audio_prompt(voice_prompt)

    work_dir = "temp_dub_build"
    os.makedirs(work_dir, exist_ok=True)
    rendered_parts = []

    print(f"Rendering '{plan.title}' ({len(plan.segments)} dubbed scenes)...\n")
    for idx, seg in enumerate(plan.segments):
        clip = clip_map.get(seg.clip_id)
        if not clip or not os.path.exists(clip.clip_path):
            continue

        # Trim silent outro tail based on last spoken word
        # usable_vid_dur = round(clip.medium_words[-1].end + 0.5, 2) if clip.medium_words else clip.duration_sec
        
        usable_vid_dur = round(min(clip.duration_sec, clip.medium_words[-1].end + 1.5), 2) if clip.medium_words else clip.duration_sec

        usable_vid_dur = min(usable_vid_dur, clip.duration_sec)

        tts_path = os.path.join(work_dir, f"vo_{idx+1:03d}.wav")
        part_path = os.path.join(work_dir, f"part_{idx+1:03d}.mp4")

        # Synthesize local WAV with Pocket-TTS
        audio_tensor = tts_model.generate_audio(voice_state, seg.commentary_line)
        scipy.io.wavfile.write(tts_path, tts_model.sample_rate, audio_tensor.numpy())
        vo_dur = get_audio_duration(tts_path)

        print(f"  [{idx+1:02d} | {clip.clip_id} | VO {vo_dur:.1f}s / Clip {usable_vid_dur:.1f}s]: {seg.commentary_line}")

        # Sync video length to voiceover
        if usable_vid_dur >= vo_dur:
            vf_filter = "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=30"
        else:
            stretch_factor = vo_dur / max(0.5, usable_vid_dur)
            vf_filter = f"setpts={stretch_factor:.4f}*PTS,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=30"

        # Mux video with Pocket-TTS WAV audio (encoded to AAC for MP4 compatibility)
        run_cmd([
            "ffmpeg", "-y",
            "-t", str(usable_vid_dur), "-i", clip.clip_path,
            "-i", tts_path,
            "-filter_complex", f"[0:v]{vf_filter}[v]",
            "-map", "[v]", "-map", "1:a",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "aac", "-ar", "44100", "-ac", "2",
            "-t", str(vo_dur + 0.15),
            "-loglevel", "error",
            part_path
        ])
        rendered_parts.append(os.path.abspath(part_path))

    # Concatenate all dubbed clips into the final video
    concat_list = os.path.join(work_dir, "concat.txt")
    with open(concat_list, "w", encoding="utf-8") as cf:
        for p in rendered_parts:
            cf.write(f"file '{p}'\n")

    run_cmd([
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", concat_list,
        "-c", "copy",
        "-loglevel", "error",
        output_video
    ])

    script_out = os.path.splitext(output_video)[0] + "_script.json"
    with open(script_out, "w", encoding="utf-8") as sf:
        sf.write(plan.model_dump_json(indent=2))

    print(f"\nDone! Final dubbed video saved to: {output_video}")
    print(f"Generated commentary script saved to: {script_out}")








if __name__ == "__main__":
    pass
    # MANIFEST_FILE = "output_semantic/manifest.json"
    # FINAL_VIDEO = "final_comedic_recap.mp4"

    # COMEDY_STYLE = (
    #     "Sarcastic, deadpan true-crime podcaster roasting the absurd small-town soap opera drama, "
    #     "terrible life choices, and chaotic plot twists with dry wit and punchy one-liners."
    # )

    # # Built-in Pocket-TTS presets: "alba", "azelma", "cosette", "eponine", "fantine", "javert", "jean", "marius"
    # # OR pass a local 5-10s WAV file path for voice cloning, e.g., "my_comedian_voice.wav"
    # VOICE = "stuart_bell"

    # if os.path.exists(MANIFEST_FILE):
    #     render_dubbed_video(MANIFEST_FILE, FINAL_VIDEO, style_prompt=COMEDY_STYLE, voice_prompt=VOICE)
    # else:
        # print(f"Error: Could not find '{MANIFEST_FILE}'")
   
    