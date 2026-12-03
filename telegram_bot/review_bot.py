import os
import requests
from telegram_bot import TelegramClient, Router, PollingBot, Update

# Initialize client and router
client = TelegramClient()
router = Router()

# In-memory store for pending reviews:
# Format: { sent_message_id: { "chat_id": chat_id, "file_name": "contract.pdf", "status": "pending" } }
PENDING_REVIEWS = {}


def send_file_for_review(chat_id: int, file_path: str):
    """Call this function whenever your bot needs to dispatch a file for user review."""
    sent_msg = client.send_document(
        chat_id=chat_id,
        document=file_path,
        caption=(
            "📄 Please review this file!\n\n"
            "Reply directly to this message with:\n"
            "• 'ok' — if approved\n"
            "• 'no' — if rejected\n"
            "• 'my edit' (with your edited file attached) — to submit revisions"
        )
    )
    # Save the message ID so we can match replies later
    PENDING_REVIEWS[sent_msg.message_id] = {
        "chat_id": chat_id,
        "file_name": os.path.basename(file_path),
        "status": "pending",
    }
    print(f"File sent! Awaiting review for message_id: {sent_msg.message_id}")


def download_telegram_file(file_id: str, destination_path: str):
    """Helper to download an edited file returned by the user."""
    # 1. Ask Telegram for file path
    res = client.transport.get("getFile", params={"file_id": file_id})
    file_path = res["result"]["file_path"]

    # 2. Download raw file content
    download_url = f"https://api.telegram.org/file/bot{client.transport._bot_token}/{file_path}"
    response = requests.get(download_url)
    response.raise_for_status()

    with open(destination_path, "wb") as f:
        f.write(response.content)


@router.command("sendtest")
def handle_send_test(update: Update, bot_client: TelegramClient):
    """Convenience command: type /sendtest to test sending a sample file."""
    if not update.message:
        return
    
    # Create a small dummy file to test with
    sample_file = "document_to_review.txt"
    with open(sample_file, "w") as f:
        f.write("Quarterly review notes: please inspect.")

    send_file_for_review(update.message.chat.id, sample_file)


@router.message()
def handle_review_reply(update: Update, bot_client: TelegramClient):
    """Listens for all incoming messages and checks if they reply to a pending file review."""
    msg = update.message
    if not msg:
        return

    # 1. Check if this is a reply to another message
    if not msg.reply_to_message:
        return

    parent_msg_id = msg.reply_to_message.message_id

    # 2. Check if the message replied to is in our pending review queue
    if parent_msg_id not in PENDING_REVIEWS:
        return

    review_data = PENDING_REVIEWS[parent_msg_id]
    chat_id = msg.chat.id

    # 3. Extract text (plain text messages use .text; messages with attachments use .caption)
    raw_content = (msg.text or msg.caption or "").strip().lower()

    # --- Choice 1: User says "ok" ---
    if raw_content == "ok":
        review_data["status"] = "approved"
        bot_client.send_message(
            chat_id=chat_id,
            text=f"✅ Thank you! **{review_data['file_name']}** has been marked as **approved**.",
            parse_mode="Markdown"
        )
        del PENDING_REVIEWS[parent_msg_id]

    # --- Choice 2: User says "no" ---
    elif raw_content == "no":
        review_data["status"] = "rejected"
        bot_client.send_message(
            chat_id=chat_id,
            text=f"❌ Understood. **{review_data['file_name']}** has been marked as **rejected**.",
            parse_mode="Markdown"
        )
        del PENDING_REVIEWS[parent_msg_id]

    # --- Choice 3: User says "my edit" ---
    elif raw_content == "my edit":
        # Check if the user attached a document or photo
        if msg.document:
            file_id = msg.document.file_id
            original_name = msg.document.file_name or "edited_file.bin"
            save_path = f"./downloads/edited_{original_name}"
            os.makedirs("./downloads", exist_ok=True)

            download_telegram_file(file_id, save_path)
            review_data["status"] = "revised"

            bot_client.send_message(
                chat_id=chat_id,
                text=f"📥 Received your edited file (`{original_name}`)! It has been saved for processing.",
                parse_mode="Markdown"
            )
            del PENDING_REVIEWS[parent_msg_id]

        elif msg.photo:
            # If the user sent an image instead of an uncompressed document
            highest_res_photo = msg.photo[-1]  # Last item is highest resolution
            save_path = f"./downloads/edited_photo_{parent_msg_id}.jpg"
            os.makedirs("./downloads", exist_ok=True)

            download_telegram_file(highest_res_photo.file_id, save_path)
            review_data["status"] = "revised"

            bot_client.send_message(
                chat_id=chat_id,
                text="📥 Received your edited photo! It has been saved for processing.",
            )
            del PENDING_REVIEWS[parent_msg_id]

        else:
            # User typed 'my edit' but forgot to attach the file
            bot_client.send_message(
                chat_id=chat_id,
                text="⚠️ You sent 'my edit', but forgot to attach the file. Please reply again with the edited file attached.",
                reply_to_message_id=msg.message_id
            )

    else:
        # User replied with something unexpected
        bot_client.send_message(
            chat_id=chat_id,
            text="Unrecognized response. Please reply with **'ok'**, **'no'**, or **'my edit'** (with file).",
            reply_to_message_id=msg.message_id,
            parse_mode="Markdown"
        )


if __name__ == "__main__":
    bot = PollingBot(client=client, router=router)
    print("Bot is running. Send /sendtest in Telegram to test the workflow!")
    bot.run()