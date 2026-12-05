# Oracle VM Deployment, Cron Job Setup & Troubleshooting Guide

This guide covers everything needed to run your `recap` video pipeline (`pipeline.py`) cleanly across your development environment (**Google Cloud Shell**) and production environment (**Oracle VM**), including isolated `cookies.txt` management, `.env` API key loading, automated `cron` scheduling, and common troubleshooting steps.

---

## 1. Environment Isolation (`.gitignore`)

Never commit sensitive credentials (`cookies.txt` or `.env`) to your Git repository. Sharing a single `cookies.txt` across different cloud IPs (Google Cloud Shell and Oracle Cloud) triggers YouTube bot detection and immediately invalidates your session tokens.

Run these commands once in your repository root (`~/oracle_chat/recap`):

```bash
cd ~/oracle_chat/recap

# Stop tracking cookies.txt if it was previously committed
git rm --cached cookies.txt 2>/dev/null || true

# Add secrets to .gitignore
echo "cookies.txt" >> .gitignore
echo ".env" >> .gitignore

# Commit and push the updated .gitignore
git add .gitignore
git commit -m "Ignore cookies.txt and .env in Git"
git push
```

---

## 2. Managing `cookies.txt` Per Environment

Each environment must maintain its own independent YouTube session cookies:

1. **Generate Separate Cookie Files Locally:**
   * Open an **Incognito / Private** browser window, log into a secondary/burner Google account, go to `youtube.com`, and export cookies as `cookies_cloudshell.txt`. **Close the Incognito window immediately** without logging out so the session token stays frozen.
   * Open a **brand-new Incognito / Private** browser window, log into the burner account again, export cookies as `cookies_oracle.txt`, and **close the window immediately**.

2. **Upload to Google Cloud Shell (Dev):**
   * Use the **three-dot menu (`⋮`) → Upload** in Cloud Shell.
   * Move and rename the file into place (watch out for double extensions like `.txt.txt` on Windows):
     ```bash
     mv ~/cookies_cloudshell.txt* ~/oracle_chat/recap/cookies.txt
     ```

3. **Upload to Oracle VM (Production):**
   * From your local Windows terminal using your saved `vm` SSH shortcut:
     ```powershell
     scp "C:\Users\shariq\Downloads\cookies_oracle.txt.txt" vm:~/oracle_chat/recap/cookies.txt
     ```
   * Delete the local `.txt` files from your Windows `Downloads` folder afterward.

---

## 3. Setting Up API Keys via `.env` (Cron-Safe)

`cron` runs in a minimal, non-interactive shell and **ignores `~/.bashrc`**. To ensure `GEMINI_API_KEY` loads reliably during both manual terminal runs and automated `cron` jobs, store it in a local `.env` file and load it relative to your Python script's directory.

### A. Create `.env` on Both Machines
Run this inside `~/oracle_chat/recap/` on both Google Cloud Shell and your Oracle VM:

```bash
cat << 'EOF' > ~/oracle_chat/recap/.env
GEMINI_API_KEY="YOUR_ACTUAL_GEMINI_API_KEY"
EOF
```

### B. Install `python-dotenv` in Your Virtual Environment
Activate your `(pipeline)` virtual environment and install `python-dotenv` (and `pocket-tts` if missing):

```bash
python3 -m pip install python-dotenv pocket-tts
```

### C. Load `.env` Safely in Python
At the top of your Python scripts (`pipeline.py` and your semantic splitter module), load `.env` using `Path(__file__).resolve().parent` so it works regardless of what directory `cron` executes from:

```python
import os
from pathlib import Path
from dotenv import load_dotenv

# Always loads .env from the script's own folder, even when run by cron
load_dotenv(Path(__file__).resolve().parent / ".env")
```

In your function definition, default `api_key` to read from the loaded environment variable:

```python
def split_video_semantically(
    input_path,
    output_dir,
    api_key=None,
    fast_model="tiny",
    accurate_model="small",
    llm_model="gemini/gemini-3.1-flash-lite-preview",
):
    api_key = api_key or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing. Check your .env file.")
```

---

## 4. Setting Up the Cron Job on Oracle VM

### Step 1: Find Your Virtual Environment's Python Path
SSH into your Oracle VM (`ssh vm`), activate your `(pipeline)` virtual environment, and find the exact path to the Python executable:

```bash
which python3
```
*(Example output: `/home/ubuntu/oracle_chat/recap/venv/bin/python3` or `/home/ubuntu/.venv/bin/python3` — note your exact path).*

### Step 2: Check Your System `PATH` (for `ffmpeg` / `ffprobe`)
`cron` uses a restricted `PATH` (`/usr/bin:/bin`). Confirm where `ffmpeg` lives so `subprocess` calls inside your script can find it:

```bash
which ffmpeg
```
*(Usually `/usr/bin/ffmpeg`. If it is in `/usr/local/bin/ffmpeg`, add `PATH=/usr/local/bin:/usr/bin:/bin` at the top of your crontab).*

### Step 3: Edit Your Crontab
Open the cron scheduler on your Oracle VM:

```bash
crontab -e
```

Add the `PATH` declaration and your scheduled job at the bottom of the file. Always `cd` into your project folder first so relative paths (like `cookies.txt` and `output_semantic`) resolve properly, and redirect all output (`>> ... 2>&1`) to a log file:

```cron
PATH=/usr/local/bin:/usr/bin:/bin

# Example: Run every hour at minute 0
0 * * * * cd /home/ubuntu/oracle_chat/recap && /FULL/PATH/TO/YOUR/VENV/bin/python3 pipeline.py "https://www.youtube.com/watch?v=VIDEO_ID" >> /home/ubuntu/oracle_chat/recap/cron.log 2>&1
```

#### Common Cron Schedule Examples
| Schedule | Cron Expression | Meaning |
| :--- | :--- | :--- |
| Every hour | `0 * * * *` | Runs at minute 0 of every hour |
| Every 6 hours | `0 */6 * * *` | Runs at 00:00, 06:00, 12:00, and 18:00 |
| Daily at 2:30 AM | `30 2 * * *` | Runs once per day at 2:30 AM (VM system time) |
| Every 15 minutes | `*/15 * * * *` | Runs at :00, :15, :30, and :45 |

### Step 4: Verify Cron Is Active and Watch Logs
Check that your cron job was saved and monitor the log file during runs:

```bash
# List active cron jobs
crontab -l

# Watch live cron output
tail -f /home/ubuntu/oracle_chat/recap/cron.log
```

---

## 5. Troubleshooting Guide

### Issue 1: `ModuleNotFoundError` (e.g., `No module named 'pocket_tts'`)
* **Cause:** The package was installed globally or in another environment, not inside your `(pipeline)` virtual environment—or `cron` ran the system `/usr/bin/python3` instead of your venv Python.
* **Fix:**
  1. Ensure your `crontab` explicitly calls `/path/to/your/venv/bin/python3`.
  2. Install missing packages directly into that environment:
     ```bash
     /path/to/your/venv/bin/python3 -m pip install pocket-tts python-dotenv
     ```
  3. Test the import directly:
     ```bash
     /path/to/your/venv/bin/python3 -c "from pocket_tts import TTSModel; print('OK')"
     ```

### Issue 2: `GEMINI_API_KEY` Missing / Authentication Error Under Cron
* **Cause:** `cron` does not load `~/.bashrc`, or `load_dotenv()` looked in `/home/ubuntu` (cron's default working directory) instead of `/home/ubuntu/oracle_chat/recap`.
* **Fix:**
  1. Confirm `.env` exists inside `/home/ubuntu/oracle_chat/recap/.env`.
  2. Ensure your code uses `load_dotenv(Path(__file__).resolve().parent / ".env")`.
  3. Ensure your cron command starts with `cd /home/ubuntu/oracle_chat/recap && ...`.

### Issue 3: YouTube Bot Detection / "Sign in to confirm you're not a bot"
* **Cause:** Your Oracle VM's `cookies.txt` expired, was rotated by simultaneous use in another environment, or YouTube flagged the data-center IP.
* **Fix:**
  1. Open a fresh **Incognito** window locally, sign into your burner YouTube account, export a fresh `cookies_oracle.txt`, and immediately close the window.
  2. Upload the replacement to Oracle VM via `scp`:
     ```powershell
     scp "C:\Users\shariq\Downloads\cookies_oracle.txt.txt" vm:~/oracle_chat/recap/cookies.txt
     ```
  3. Verify the file updated on the VM:
     ```bash
     ls -lh ~/oracle_chat/recap/cookies.txt && head -n 5 ~/oracle_chat/recap/cookies.txt
     ```

### Issue 4: `FileNotFoundError: [Errno 2] No such file or directory: 'ffmpeg'`
* **Cause:** `cron` runs with a bare `PATH` that excludes custom binary directories.
* **Fix:** Add `PATH=/usr/local/bin:/usr/bin:/bin` at the very top of your `crontab -e` file.

### Issue 5: Overlapping Cron Runs (Pipeline Takes Longer Than Cron Interval)
* **Cause:** Whisper transcription and FFmpeg encoding can take several minutes. If `cron` triggers a new run while the previous one is still active, CPU/RAM spikes can crash the VM.
* **Fix:** Wrap your cron command with `flock` (a built-in Linux file lock) so a new run skips if the previous one is still running:
  ```cron
  0 * * * * /usr/bin/flock -n /tmp/recap_pipeline.lock -c "cd /home/ubuntu/oracle_chat/recap && /FULL/PATH/TO/YOUR/VENV/bin/python3 pipeline.py 'https://www.youtube.com/watch?v=VIDEO_ID' >> /home/ubuntu/oracle_chat/recap/cron.log 2>&1"
  ```

### Issue 6: Cron Job Runs at the Wrong Time of Day
* **Cause:** Oracle Cloud VMs default to **UTC** timezone.
* **Fix:** Check your VM's current time and timezone with `timedatectl`, or convert your desired local schedule to UTC before adding it to `crontab -e`.
