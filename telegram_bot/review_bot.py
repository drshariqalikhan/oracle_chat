import os
import time
import requests
from telegram_bot import TelegramClient, Router, PollingBot, Update

client = TelegramClient()
router = Router()

# In-memory stores
PENDING_REVIEWS = {}     # { parent_msg_id: { "chat_id": ..., "file_name": ... } }
CHAT_AWAITING_FILE = {}  # { chat_id: parent_msg_id }
RECENT_FILES = {}        # { chat_id: { "file_id": ..., "file_name": ..., "timestamp": ... } }


def send_file_for_review(chat_id: int, file_path: str):
    """Sends a document for the user to review."""
    sent_msg = client.send_document(
        chat_id=chat_id,
        document=file_path,
        caption=(
            "📄 Please review this file!\n\n"
            "Reply to this message with:\n"
            "• 'ok' — to approve\n"
            "• 'no' — to reject\n"
            "• 'my edit' — to submit an edited version"
        )
    )
    PENDING_REVIEWS[sent_msg.message_id] = {
        "chat_id": chat_id,
        "file_name": os.path.basename(file_path),
        "status": "pending",
    }
    print(f"File sent. Waiting for review on message ID: {sent_msg.message_id}")


def download_telegram_file(file_id: str, destination_path: str):
    """Downloads a file or photo from Telegram servers."""
    res = client.transport.get("getFile", params={"file_id": file_id})
    file_path = res["result"]["file_path"]

    download_url = f"https://api.telegram.org/file/bot{client.transport._bot_token}/{file_path}"
    response = requests.get(download_url)
    response.raise_for_status()

    with open(destination_path, "wb") as f:
        f.write(response.content)


def finalize_revision(chat_id: int, parent_msg_id: int, file_id: str, filename: str, bot_client: TelegramClient):
    """Helper to save the edited file and notify the user."""
    os.makedirs("./downloads", exist_ok=True)
    save_path = f"./downloads/edited_{filename}"
    download_telegram_file(file_id, save_path)

    review_data = PENDING_REVIEWS.get(parent_msg_id, {})
    orig_name = review_data.get("file_name", "document")

    bot_client.send_message(
        chat_id=chat_id,
        text=f"✅ Received your edited file (`{filename}`) for **{orig_name}**!\nSaved to `./downloads/`.",
        parse_mode="Markdown"
    )

    # Clean up review state
    PENDING_REVIEWS.pop(parent_msg_id, None)
    CHAT_AWAITING_FILE.pop(chat_id, None)
    RECENT_FILES.pop(chat_id, None)


@router.command("sendtest")
def handle_send_test(update: Update, bot_client: TelegramClient):
    """Creates a sample file and triggers the review flow."""
    if not update.message:
        return
    sample_file = "document_to_review.txt"
    with open(sample_file, "w") as f:
        f.write("Quarterly review notes: please inspect.")
    send_file_for_review(update.message.chat.id, sample_file)


@router.message()
def handle_incoming_messages(update: Update, bot_client: TelegramClient):
    msg = update.message
    if not msg:
        return

    chat_id = msg.chat.id
    raw_text = (msg.text or msg.caption or "").strip().lower()

    # -------------------------------------------------------------------------
    # 1. Track any uploaded file/photo in case iOS sent it a second before text
    # -------------------------------------------------------------------------
    if msg.document:
        RECENT_FILES[chat_id] = {
            "file_id": msg.document.file_id,
            "file_name": msg.document.file_name or "edited_file.txt",
            "time": time.time(),
        }
    elif msg.photo:
        RECENT_FILES[chat_id] = {
            "file_id": msg.photo[-1].file_id,
            "file_name": f"photo_{msg.message_id}.jpg",
            "time": time.time(),
        }

    # -------------------------------------------------------------------------
    # 2. Check if this chat is waiting for an upload after saying "my edit"
    # -------------------------------------------------------------------------
    if chat_id in CHAT_AWAITING_FILE and (msg.document or msg.photo):
        parent_id = CHAT_AWAITING_FILE[chat_id]
        file_info = RECENT_FILES[chat_id]
        finalize_revision(chat_id, parent_id, file_info["file_id"], file_info["file_name"], bot_client)
        return

    # -------------------------------------------------------------------------
    # 3. Handle direct replies to the bot's review message
    # -------------------------------------------------------------------------
    if msg.reply_to_message and msg.reply_to_message.message_id in PENDING_REVIEWS:
        parent_msg_id = msg.reply_to_message.message_id
        review_data = PENDING_REVIEWS[parent_msg_id]

        if raw_text == "ok":
            bot_client.send_message(chat_id=chat_id, text=f"✅ **{review_data['file_name']}** marked as **approved**.", parse_mode="Markdown")
            del PENDING_REVIEWS[parent_msg_id]
            return

        elif raw_text == "no":
            bot_client.send_message(chat_id=chat_id, text=f"❌ **{review_data['file_name']}** marked as **rejected**.", parse_mode="Markdown")
            del PENDING_REVIEWS[parent_msg_id]
            return

        elif raw_text == "my edit":
            # Case A: File was attached directly in this message (Desktop/Android)
            if msg.document or msg.photo:
                file_info = RECENT_FILES[chat_id]
                finalize_revision(chat_id, parent_msg_id, file_info["file_id"], file_info["file_name"], bot_client)
                return

            # Case B: File was sent seconds ago via the iOS file picker
            recent = RECENT_FILES.get(chat_id)
            if recent and (time.time() - recent["time"]) < 30:
                finalize_revision(chat_id, parent_msg_id, recent["file_id"], recent["file_name"], bot_client)
                return

            # Case C: No file seen yet — ask user to send it now
            CHAT_AWAITING_FILE[chat_id] = parent_msg_id
            bot_client.send_message(
                chat_id=chat_id,
                text="👍 Ready for your edit! Please tap **📎 (Paperclip)** and send the file now.",
                reply_to_message_id=msg.message_id
            )
            return


if __name__ == "__main__":
    bot = PollingBot(client=client, router=router)
    print("Bot is running. Send /sendtest in Telegram to test!")
    bot.run()