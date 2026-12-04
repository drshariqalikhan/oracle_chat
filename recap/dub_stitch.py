import os, subprocess, random
import cv2
import numpy as np
import scipy.io.wavfile
from typing import Literal
from pydantic import BaseModel
from litellm import completion
from pocket_tts import TTSModel

class WordTiming(BaseModel):
    word: str; start: float; end: float

class ClipRecord(BaseModel):
    clip_id: str; clip_path: str; source_start_sec: float; source_end_sec: float
    duration_sec: float; word_index_range: list[int]; semantic_group_text: str
    small_transcript: str; medium_words: list[WordTiming]

class VideoManifest(BaseModel):
    source_video: str; source_duration_sec: float; total_clips: int; clips: list[ClipRecord]

class DubbedSegment(BaseModel):
    clip_id: str
    expression: Literal["deadpan", "shocked", "smug", "angry", "confused"]
    commentary_line: str

class ComedicDubPlan(BaseModel):
    title: str
    segments: list[DubbedSegment]

def run_cmd(cmd, capture=False):
    return subprocess.run(cmd, stdout=subprocess.PIPE if capture else None, text=True, check=True)

def write_comedic_script(manifest: VideoManifest, style: str, llm_model: str, api_key: str) -> ComedicDubPlan:
    catalog = [
        f"- {c.clip_id} ({(d := round(min(c.duration_sec, c.medium_words[-1].end + 1.5), 2) if c.medium_words else c.duration_sec)}s, "
        f"~{max(12, int(d * 2.6))} words): {c.small_transcript}" for c in manifest.clips
    ]
    prompt = (
        f"You are a comedy writer creating a dubbed recap video AT LEAST 5 MINUTES LONG (750-900 words total).\n"
        f"STYLE: {style}\nRULES:\n"
        f"1. Include ALL {len(manifest.clips)} clips in order (`clip_001` to `clip_{len(manifest.clips):03d}`). Do NOT skip clips.\n"
        f"2. Open `clip_001` with a punchy 1-sentence intro hook before diving into the plot.\n"
        f"3. Match the suggested word count (~2.5 words/sec) for every clip with jokes and dry wit.\n"
        f"4. Set `expression` ('deadpan', 'shocked', 'smug', 'angry', 'confused') to fit each line's emotion.\n"
        f"5. End `clip_{len(manifest.clips):03d}` by wrapping up with a funny call to like and subscribe. Never mention the original channel.\n\n"
        f"Clips:\n" + "\n".join(catalog)
    )
    res = completion(model=llm_model, messages=[{"role": "user", "content": prompt}], response_format=ComedicDubPlan, api_key=api_key)
    return ComedicDubPlan.model_validate_json(res.choices[0].message.content)

def render_eye_base_video(avatar_path: str, out_mp4: str, dur: float, expr: str = "deadpan", fps: int = 30, pip_size=(250, 250)):
    raw = cv2.imread(avatar_path)
    if raw is None:
        raise FileNotFoundError(f"Missing avatar: '{avatar_path}'")
    base = cv2.resize(raw, (1024, 1024), interpolation=cv2.INTER_AREA)
    skin = tuple(int(c) for c in base[280, 512])
    cv2.rectangle(base, (365, 315), (660, 365), skin, -1)  # Mask static brows

    frames = max(1, int(np.ceil(dur * fps)))
    eyes, axes = [(438, 395, -16, 14), (586, 395, 16, -14)], (68, 60 if expr == "shocked" else 54)
    blinks = {f for b in range(random.randint(35, 80), frames, random.randint(65, 120)) for f in range(b, min(frames, b + 4))}
    gaze, next_gaze = (0, 0), 0
    writer = cv2.VideoWriter(out_mp4, cv2.VideoWriter_fourcc(*"mp4v"), fps, pip_size)

    for f in range(frames):
        img = base.copy()
        if f >= next_gaze:
            gaze = random.choice({"confused": [(-12, -6), (12, 4)], "smug": [(-10, -4), (10, -4)], "shocked": [(0, 0)]}.get(expr, [(-6, 0), (0, 0), (6, 2)]))
            next_gaze = f + random.randint(24, 60)

        for cx, cy, ang, dx in eyes:
            cv2.ellipse(img, (cx + 2, cy + 4), axes, ang, 0, 360, (170, 185, 215), -1, cv2.LINE_AA)
            cv2.ellipse(img, (cx, cy), axes, ang, 0, 360, (248, 248, 248), -1, cv2.LINE_AA)
            cv2.ellipse(img, (cx, cy), axes, ang, 0, 360, (90, 90, 90), 2, cv2.LINE_AA)
            if f not in blinks:
                cv2.circle(img, (cx + dx + gaze[0], cy + gaze[1]), 7 if expr == "shocked" else 9, (25, 25, 25), -1, cv2.LINE_AA)

        if f in blinks:
            for cx, cy, ang, _ in eyes:
                cv2.ellipse(img, (cx, cy), axes, ang, 0, 360, skin, -1, cv2.LINE_AA)
            for x1, x2 in [(372, 502), (522, 652)]:
                cv2.line(img, (x1, 398), (x2, 398), (60, 50, 45), 4, cv2.LINE_AA)
        elif expr in ("deadpan", "smug"):
            yl = 380 if expr == "deadpan" else 376
            cv2.rectangle(img, (358, 325), (665, yl), skin, -1)
            cv2.line(img, (372, yl), (504, 380), (75, 65, 60), 4, cv2.LINE_AA)
            cv2.line(img, (520, 380), (652, yl), (75, 65, 60), 4, cv2.LINE_AA)
        elif expr == "angry":
            cv2.fillPoly(img, [np.array([[358, 325], [510, 325], [510, 395], [358, 360]]), np.array([[514, 325], [665, 325], [665, 360], [514, 395]])], skin)
            cv2.line(img, (372, 362), (508, 395), (65, 50, 40), 7, cv2.LINE_AA)
            cv2.line(img, (652, 362), (516, 395), (65, 50, 40), 7, cv2.LINE_AA)
        elif expr == "confused":
            cv2.rectangle(img, (358, 325), (508, 380), skin, -1)
            cv2.line(img, (372, 380), (504, 380), (75, 65, 60), 4, cv2.LINE_AA)
            cv2.line(img, (522, 330), (650, 322), (75, 65, 60), 6, cv2.LINE_AA)

        pip = cv2.resize(img[60:930, 100:924], pip_size, interpolation=cv2.INTER_AREA)
        cv2.rectangle(pip, (0, 0), (pip_size[0] - 1, pip_size[1] - 1), (35, 35, 35), 4)
        writer.write(pip)
    writer.release()

def render_dubbed_video(manifest_path, output_video, style_prompt, avatar_path="avatar.jpg", llm_model="gemini/gemini-3.1-flash-lite-preview", voice_prompt="javert"):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Missing GEMINI_API_KEY")

    manifest = VideoManifest.model_validate_json(open(manifest_path, encoding="utf-8").read())
    clip_map = {c.clip_id: c for c in manifest.clips}
    plan = write_comedic_script(manifest, style_prompt, llm_model, api_key)

    tts = TTSModel.load_model()
    voice_state = tts.get_state_for_audio_prompt(voice_prompt)
    os.makedirs(work_dir := "temp_dub_build", exist_ok=True)
    rendered_parts = []

    for idx, seg in enumerate(plan.segments):
        clip = clip_map.get(seg.clip_id)
        if not clip or not os.path.exists(clip.clip_path):
            continue

        usable_dur = round(min(clip.duration_sec, clip.medium_words[-1].end + 1.5), 2) if clip.medium_words else clip.duration_sec
        wav, mouth, eyes, part = [os.path.join(work_dir, f"{p}_{idx+1:03d}.{ext}") for p, ext in [("vo", "wav"), ("mouth", "webm"), ("eyes", "mp4"), ("part", "mp4")]]

        scipy.io.wavfile.write(wav, tts.sample_rate, tts.generate_audio(voice_state, seg.commentary_line).numpy())
        vo_dur = float(run_cmd(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", wav], capture=True).stdout.strip())
        target_dur = vo_dur + 0.15

        run_cmd(["mouthpark", wav, mouth, "--fps", "30"])
        render_eye_base_video(avatar_path, eyes, target_dur, expr=seg.expression)

        stretch = f"setpts={vo_dur / max(0.5, usable_dur):.4f}*PTS," if usable_dur < vo_dur else ""
        vf = f"[0:v]{stretch}scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=30[bg];[2:v]scale=48:36[m];[1:v][m]overlay=(W-w)/2:144[pip];[bg][pip]overlay=W-w-24:H-h-24:shortest=1[v]"
        run_cmd(["ffmpeg", "-y", "-t", str(usable_dur), "-i", clip.clip_path, "-i", eyes, "-c:v", "libvpx-vp9", "-i", mouth, "-i", wav, "-filter_complex", vf, "-map", "[v]", "-map", "3:a", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-t", str(target_dur), "-loglevel", "error", part])

        rendered_parts.append(os.path.abspath(part))
        for tmp in (wav, mouth, eyes):
            os.remove(tmp)
        print(f"[{idx+1:02d}/{len(plan.segments)}] {clip.clip_id} ({seg.expression}) - {vo_dur:.1f}s")

    concat_file = os.path.join(work_dir, "concat.txt")
    open(concat_file, "w", encoding="utf-8").writelines(f"file '{p}'\n" for p in rendered_parts)
    run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_file, "-c", "copy", "-loglevel", "error", output_video])
    open(os.path.splitext(output_video)[0] + "_script.json", "w", encoding="utf-8").write(plan.model_dump_json(indent=2))
    print(f"\nDone! Saved: {output_video}")

if __name__ == "__main__":
    if os.path.exists(MANIFEST := "output_semantic/manifest.json"):
        render_dubbed_video(
            MANIFEST, "final_comedic_recap.mp4",
            style_prompt="Sarcastic, deadpan true-crime podcaster roasting absurd small-town soap opera drama with dry wit.",
            avatar_path="avatar.jpg",
            voice_prompt="stuart_bell.wav" if os.path.exists("stuart_bell.wav") else "javert"
        )
