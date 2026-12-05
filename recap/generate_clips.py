import os, json, wave, subprocess
import numpy as np
from pydantic import BaseModel
from faster_whisper import WhisperModel
from litellm import completion

# API_KEY =""

class SentenceClip(BaseModel):
    sentence_text: str
    start_word_index: int
    end_word_index: int

class SemanticSplitPlan(BaseModel):
    clips: list[SentenceClip]

def run_cmd(cmd, capture=False):
    return subprocess.run(cmd, stdout=subprocess.PIPE if capture else None, text=True, check=True)

def transcribe_media(media_path, model, temp_wav="temp_audio.wav"):
    """Extracts 16kHz mono audio via FFmpeg (bypassing PyAV) and returns text + word timings."""
    run_cmd(["ffmpeg", "-y", "-i", media_path, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", "-loglevel", "error", temp_wav])
    with wave.open(temp_wav, "rb") as wf:
        audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    if os.path.exists(temp_wav):
        os.remove(temp_wav)

    segments, _ = model.transcribe(audio, word_timestamps=True)
    text_parts, words = [], []
    for seg in segments:
        text_parts.append(seg.text.strip())
        for w in (seg.words or []):
            words.append({"index": len(words), "word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)})
    return " ".join(text_parts).strip(), words

def get_semantic_clips(words, llm_model, api_key):
    indexed = " ".join(f"{w['index']}:{w['word']}" for w in words)
#     prompt = f"""You are a video editor preparing raw source clips for a brand-new, comedic commentary dubbed video.
# Below is the complete transcript where every word is prefixed with its integer index (0 to {len(words)-1}).
# Group usable story/action words into logical, complete short sentences or distinct visual moments, while COMPLETELY EXCLUDING segments revealing the original video's creator, channel, or platform.

# Rules:
# 1. Each clip needs `start_word_index` and `end_word_index` (inclusive).
# 2. EXCLUDE and SKIP index ranges for YouTube channel names/intros ("Welcome back to...", "Hey guys..."), CTAs ("like and subscribe", "check the description"), sponsor reads/merch/Patreon/outros, and meta-references to filming/uploading.
# 3. Clips do NOT need to be contiguous—leave gaps wherever excluded segments occur, keeping included clips in ascending chronological order without overlap.
# 4. Keep each clip focused on a single short sentence, reaction, or distinct action; provide cleaned `sentence_text`.

# Indexed Transcript:
# {indexed}"""

    prompt = f"""
You are a video editor splitting a narrated video into short, self-contained semantic clips.
Below is the complete transcript where every word is prefixed with its integer index (0 to {len(words)-1}).

Group the words into logical, complete short sentences or distinct thoughts based on the overall context of the story.
Rules:

Rules:
1. Every clip must have a `start_word_index` and an `end_word_index` (inclusive).
2. EXCLUDE and SKIP index ranges for YouTube channel names/intros ("Welcome back to...", "Hey guys..."), CTAs ("like and subscribe", "check the description"), sponsor reads/merch/Patreon/outros.
3. Keep included clips in ascending chronological order without overlap (gaps in indices are expected where excluded segments were skipped).
4. Keep clips focused on single short sentences or distinct actions—do not merge unrelated thoughts into huge blocks, and do not split mid-phrase.
5. Provide the cleaned `sentence_text` for each clip.

Indexed Transcript:
{indexed}"""
    res = completion(model=llm_model, messages=[{"role": "user", "content": prompt}], response_format=SemanticSplitPlan, api_key=api_key)
    return SemanticSplitPlan.model_validate_json(res.choices[0].message.content).clips

def split_video_semantically(input_path, output_dir, api_key, fast_model="tiny", accurate_model="small", llm_model="gemini/gemini-3.1-flash-lite-preview"):
    api_key = api_key or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing. Check your .env file.")

    os.makedirs(output_dir, exist_ok=True)
    total_dur = float(run_cmd(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", input_path], capture=True).stdout.strip())

    # Step 1 & 2: Fast transcription + LLM semantic grouping
    print(f"Pass 1: Indexing words with '{fast_model}' Whisper...")
    _, words = transcribe_media(input_path, WhisperModel(fast_model, device="cpu", compute_type="int8"))
    if not words:
        return print("No spoken words found.")

    print(f"Grouping {len(words)} words with {llm_model}...")
    clips = get_semantic_clips(words, llm_model, api_key)

    # Step 3 & 4: Export clips at silence midpoints & re-transcribe with accurate model
    print(f"Exporting {len(clips)} clips & running '{accurate_model}' Whisper verification...")
    med_whisper = WhisperModel(accurate_model, device="cpu", compute_type="int8")
    max_idx, records = len(words) - 1, []

    for i, c in enumerate(clips):
        s_idx, e_idx = max(0, min(c.start_word_index, max_idx)), max(0, min(c.end_word_index, max_idx))
        start_t = 0.0 if s_idx == 0 else (words[s_idx - 1]["end"] + words[s_idx]["start"]) / 2.0
        end_t = total_dur if e_idx >= max_idx else (words[e_idx]["end"] + words[e_idx + 1]["start"]) / 2.0
        dur = max(0.1, end_t - start_t)
        clip_id, out_file = f"clip_{i+1:03d}", os.path.join(output_dir, f"semantic_scene_{i+1:03d}.mp4")

        run_cmd(["ffmpeg", "-y", "-ss", str(start_t), "-i", input_path, "-t", str(dur), "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-c:a", "aac", "-loglevel", "error", out_file])
        med_text, med_words = transcribe_media(out_file, med_whisper)
        print(f"  [{clip_id} | {dur:.1f}s] \"{med_text}\"")

        records.append({
            "clip_id": clip_id, "clip_path": out_file,
            "source_start_sec": round(start_t, 3), "source_end_sec": round(end_t, 3), "duration_sec": round(dur, 3),
            "word_index_range": [s_idx, e_idx], "semantic_group_text": c.sentence_text,
            "small_transcript": med_text, "medium_words": [{k: w[k] for k in ("word", "start", "end")} for w in med_words]
        })

    # Step 5: Save JSON and Markdown manifests
    with open(os.path.join(output_dir, "manifest.json"), "w", encoding="utf-8") as jf:
        json.dump({"source_video": input_path, "source_duration_sec": round(total_dur, 3), "total_clips": len(records), "clips": records}, jf, indent=2, ensure_ascii=False)

    md = [f"# Semantic Video Clips Manifest\n- **Source:** `{input_path}` (`{total_dur:.2f}s` | `{len(records)}` clips)\n",
          "| Clip ID | File | Window | Duration | Small Whisper Transcript |", "| :--- | :--- | :---: | :---: | :--- |"]
    md += [f"| `{r['clip_id']}` | `{r['clip_path']}` | {r['source_start_sec']:.2f}s–{r['source_end_sec']:.2f}s | {r['duration_sec']:.2f}s | {r['small_transcript'].replace('|', '\\|')} |" for r in records]
    md += ["\n## Detailed Clip Breakdown\n"] + [f"### {r['clip_id']} (`{os.path.basename(r['clip_path'])}`)\n- **Window:** `{r['source_start_sec']:.2f}s` -> `{r['source_end_sec']:.2f}s` (`{r['duration_sec']:.2f}s`)\n- **Transcript:** {r['small_transcript']}\n- **Grouping:** {r['semantic_group_text']}\n" for r in records]

    with open(os.path.join(output_dir, "manifest.md"), "w", encoding="utf-8") as mf:
        mf.write("\n".join(md))
    print(f"\nDone! Saved clips and manifests to '{output_dir}'.")

if __name__ == "__main__":
    # API_KEY = "PASTEKEY"
    # INPUT_VIDEO = "downloads/hunting_vid.mp4"
    # if os.path.exists(INPUT_VIDEO):
    #     split_video_semantically(INPUT_VIDEO, "output_semantic", api_key=API_KEY)
    # else:
    #     print(f"Error: Could not find '{INPUT_VIDEO}'")
    pass