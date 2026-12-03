import os
import time
import requests
from telegram_bot import TelegramClient, Router, PollingBot, Update

client = TelegramClient()
router = Router()

# Directories for pipeline output files
PIPELINE_DIR = "./pipeline_data"
os.makedirs(PIPELINE_DIR, exist_ok=True)

# State stores
USER_STATES = {}         # { chat_id: "AWAITING_TEXT" }
PENDING_REVIEWS = {}     # { review_msg_id: { "chat_id": ..., "file_path": ..., "text": ... } }
CHAT_AWAITING_FILE = {}  # { chat_id: review_msg_id }
RECENT_FILES = {}        # { chat_id: { "file_id": ..., "file_name": ..., "time": ... } }

# Create the bot instance globally so handlers can signal it to stop
bot = PollingBot(client=client, router=router)


# =============================================================================
# Pipeline Function
# =============================================================================

def run_dummy_pipeline(user_text: str, chat_id: int) -> str:
    """Calculates metrics, writes report to file, and returns file path."""
    words = user_text.strip().split()
    word_count = len(words)
    char_count = len(user_text)

    filename = f"pipeline_run_{chat_id}_{int(time.time())}.txt"
    filepath = os.path.join(PIPELINE_DIR, filename)

    content = (
        f"========================================\n"
        f"        PIPELINE OUTPUT REPORT          \n"
        f"========================================\n"
        f"Generated At    : {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"Word Count      : {word_count}\n"
        f"Character Count : {char_count}\n"
        f"========================================\n"
        f"\n[RAW USER CONTENT]\n"
        f"{user_text}\n"
    )

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)

    print(f"\n[PIPELINE EXECUTED] Created file: {filepath}")
    return filepath


def show_final_pipeline_output(chat_id: int, file_path: str, bot_client: TelegramClient, source: str = "approved"):
    """
    Final step:
    1. Reads and displays output in terminal.
    2. Sends final file to user.
    3. Stops the bot polling loop so the thread exits.
    """
    with open(file_path, "r", encoding="utf-8") as f:
        file_contents = f.read()

    print("\n" + "=" * 50)
    print(f"FINAL PIPELINE OUTPUT ({source.upper()}):")
    print("=" * 50)
    print(file_contents)
    print("=" * 50 + "\n")

    # Send the final document back to Telegram as official finished output
    bot_client.send_message(
        chat_id=chat_id,
        text=f"🏁 **Pipeline Finished!** Here is the finalized output ({source}).\n*Bot is now shutting down.*",
        parse_mode="Markdown"
    )
    bot_client.send_document(
        chat_id=chat_id,
        document=file_path,
        caption="Official finalized pipeline artifact."
    )

    # -------------------------------------------------------------------------
    # STOP POLLING AND FREE THE THREAD
    # -------------------------------------------------------------------------
    print("[SYSTEM] Pipeline workflow finished. Stopping bot polling engine...")
    bot.stop()


def download_telegram_file(file_id: str, destination_path: str):
    """Downloads a file uploaded by the user from Telegram's servers."""
    res = client.transport.get("getFile", params={"file_id": file_id})
    file_path = res["result"]["file_path"]
    download_url = f"https://api.telegram.org/file/bot{client.transport._bot_token}/{file_path}"
    
    response = requests.get(download_url)
    response.raise_for_status()
    with open(destination_path, "wb") as f:
        f.write(response.content)


# =============================================================================
# Bot Command Handlers
# =============================================================================

@router.command("start")
def handle_start(update: Update, bot_client: TelegramClient):
    """Starts the pipeline workflow by asking for text input."""
    if not update.message:
        return
    chat_id = update.message.chat.id
    USER_STATES[chat_id] = "AWAITING_TEXT"

    bot_client.send_message(
        chat_id=chat_id,
        text=(
            "👋 **Pipeline Ready!**\n\n"
            "Please send me any text message you want to process.\n"
            "I will generate an analysis report with word counts for your review."
        ),
        parse_mode="Markdown"
    )


# =============================================================================
# Main Message Handler (State Machine)
# =============================================================================

@router.message()
def handle_messages(update: Update, bot_client: TelegramClient):
    msg = update.message
    if not msg:
        return

    chat_id = msg.chat.id
    raw_text = (msg.text or msg.caption or "").strip()
    lowered_text = raw_text.lower()

    # Track uploaded files (to handle iOS sending attachments right before text)
    if msg.document:
        RECENT_FILES[chat_id] = {
            "file_id": msg.document.file_id,
            "file_name": msg.document.file_name or "edited_pipeline_file.txt",
            "time": time.time(),
        }
    elif msg.photo:
        RECENT_FILES[chat_id] = {
            "file_id": msg.photo[-1].file_id,
            "file_name": f"photo_{msg.message_id}.jpg",
            "time": time.time(),
        }

    # -------------------------------------------------------------------------
    # STAGE 3: User uploads edited file after saying "my edit"
    # -------------------------------------------------------------------------
    if chat_id in CHAT_AWAITING_FILE and (msg.document or msg.photo):
        parent_id = CHAT_AWAITING_FILE.pop(chat_id)
        file_info = RECENT_FILES[chat_id]
        save_path = os.path.join(PIPELINE_DIR, f"final_edited_{file_info['file_name']}")

        download_telegram_file(file_info["file_id"], save_path)
        PENDING_REVIEWS.pop(parent_id, None)

        bot_client.send_message(chat_id=chat_id, text="📥 Received your edited file!")
        show_final_pipeline_output(chat_id, save_path, bot_client, source="user-edited")
        return

    # -------------------------------------------------------------------------
    # STAGE 2: User reviews the generated file (replying 'yes' / 'no' / 'my edit')
    # -------------------------------------------------------------------------
    if msg.reply_to_message and msg.reply_to_message.message_id in PENDING_REVIEWS:
        review_msg_id = msg.reply_to_message.message_id
        review_data = PENDING_REVIEWS[review_msg_id]
        pipeline_file = review_data["file_path"]

        # Option A: Approved (accepts "yes", "y", "ok")
        if lowered_text in ["yes", "y", "ok"]:
            del PENDING_REVIEWS[review_msg_id]
            bot_client.send_message(chat_id=chat_id, text="✅ **Approved!** Finalizing pipeline output...", parse_mode="Markdown")
            show_final_pipeline_output(chat_id, pipeline_file, bot_client, source="approved")
            return

        # Option B: Rejected (accepts "no", "n")
        elif lowered_text in ["no", "n"]:
            del PENDING_REVIEWS[review_msg_id]
            bot_client.send_message(
                chat_id=chat_id,
                text="❌ **Pipeline output was rejected.** Shutting down bot.",
                parse_mode="Markdown"
            )
            # Also stop polling on rejection if you want the pipeline process to terminate
            print("[SYSTEM] Pipeline was rejected. Stopping bot polling engine...")
            bot.stop()
            return

        # Option C: User submits their edit
        elif lowered_text == "my edit":
            # If the file was sent in the same message or in the last 30s (iOS file picker)
            recent = RECENT_FILES.get(chat_id)
            if recent and (time.time() - recent["time"]) < 30:
                save_path = os.path.join(PIPELINE_DIR, f"final_edited_{recent['file_name']}")
                download_telegram_file(recent["file_id"], save_path)
                del PENDING_REVIEWS[review_msg_id]
                bot_client.send_message(chat_id=chat_id, text="📥 Received your edited file!")
                show_final_pipeline_output(chat_id, save_path, bot_client, source="user-edited")
                return

            # Otherwise, wait for user to upload the file
            CHAT_AWAITING_FILE[chat_id] = review_msg_id
            bot_client.send_message(
                chat_id=chat_id,
                text="👍 Ready for your edit! Please tap **📎 (Paperclip)** and upload your edited file now."
            )
            return

    # -------------------------------------------------------------------------
    # STAGE 1: User sends text -> Pipeline processes it -> sends file for review
    # -------------------------------------------------------------------------
    if USER_STATES.get(chat_id) == "AWAITING_TEXT" and msg.text and not msg.text.startswith("/"):
        USER_STATES.pop(chat_id, None)

        bot_client.send_message(chat_id=chat_id, text="⚙️ Running pipeline on your text...")

        # 1. Run pipeline function to generate file
        generated_file = run_dummy_pipeline(user_text=msg.text, chat_id=chat_id)

        # 2. Bot sends file to user for review
        review_msg = bot_client.send_document(
            chat_id=chat_id,
            document=generated_file,
            caption=(
                "📄 **Pipeline file ready for review!**\n\n"
                "Please swipe right to **Reply** to this message with:\n"
                "• `yes` (or `ok`) — if file is good\n"
                "• `no` — if file is bad\n"
                "• `my edit` — to provide an edited version"
            ),
            parse_mode="Markdown"
        )

        # 3. Track review state
        PENDING_REVIEWS[review_msg.message_id] = {
            "chat_id": chat_id,
            "file_path": generated_file,
            "original_text": msg.text,
        }
        return


if __name__ == "__main__":
    print("=" * 60)
    print("Pipeline Bot is running!")
    print("Open Telegram, message your bot, and send /start to begin.")
    print("=" * 60)
    
    # This call blocks execution until bot.stop() is triggered
    bot.run()

    # The code below only runs once bot.stop() is called
    print("\n[SUCCESS] bot.run() returned. Polling loop has ended, thread is freed, and script exits cleanly.")