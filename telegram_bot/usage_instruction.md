# Beginner's Guide: Telegram Bot API Client

A step-by-step guide to installing, configuring, testing, and writing code with your single-file Telegram bot API client (`telegram_bot.py`).

---

## Table of Contents

1. [Prerequisites & Initial Setup](#1-prerequisites--initial-setup)
2. [Getting Your Telegram Credentials](#2-getting-your-telegram-credentials)
3. [Setting Up and Checking the `.env` File](#3-setting-up-and-checking-the-env-file)
4. [Using the Built-In Terminal Commands (CLI)](#4-using-the-built-in-terminal-commands-cli)
5. [Using the Bot in Python Code](#5-using-the-bot-in-python-code)
   - [Pattern 1: Simple One-Line Alerts (`Notifier`)](#pattern-1-simple-one-line-alerts-notifier)
   - [Pattern 2: Advanced Messages & Media (`TelegramClient`)](#pattern-2-advanced-messages--media-telegramclient)
   - [Pattern 3: Interactive Bot with Commands & Buttons (`PollingBot`)](#pattern-3-interactive-bot-with-commands--buttons-pollingbot)
   - [Pattern 4: Webhook Integration (FastAPI / Flask)](#pattern-4-webhook-integration-fastapi--flask)
6. [Common Issues & Troubleshooting](#6-common-issues--troubleshooting)

---

## 1. Prerequisites & Initial Setup

You only need **Python 3.12+** and two lightweight libraries: `requests` and `python-dotenv`.

### Step 1.1: Create a Project Directory

Open your terminal or command prompt:

```bash
mkdir my_telegram_bot
cd my_telegram_bot
```

### Step 1.2: Set Up a Virtual Environment

Isolate your project dependencies from the rest of your system:

**On Linux / macOS:**
```bash
python3 -m venv venv
source venv/bin/activate
```

**On Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### Step 1.3: Install Dependencies

```bash
pip install requests python-dotenv
```

---

## 2. Getting Your Telegram Credentials

You need two values: your **Bot Token** and your target **Chat ID**.

### 1. Bot Token (`TELEGRAM_BOT_TOKEN`)
1. Open the Telegram app and search for `@BotFather`.
2. Start the chat and send:
   ```text
   /newbot
   ```
3. Follow the prompts: choose a display name (e.g., `My Alert Bot`) and a unique username ending in `bot` (e.g., `my_sample_alert_bot`).
4. `@BotFather` will reply with an HTTP API token that looks like:
   ```text
   123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ_example
   ```
   Keep this token private.

### 2. Chat ID (`TELEGRAM_CHAT_ID`)
The bot needs to know where to send messages (your private chat, a group, or a channel):

* **For Direct / Private Messages:**
  1. Open Telegram and search for your newly created bot username.
  2. Click **Start** (or send `/start`) so the bot is allowed to message you.
  3. Search for the utility bot `@userinfobot` and click **Start**. It will reply with your personal numerical `Id` (e.g., `987654321`).
* **For Groups:**
  1. Add your bot to the target group.
  2. Add `@userinfobot` or `@RawDataBot` to the group to inspect the group's ID (group IDs typically start with a minus sign, e.g., `-1001234567890`).
  3. Remove the info bot once you have the ID.

---

## 3. Setting Up and Checking the `.env` File

### Step 3.1: Create the `.env` File

Create a file named `.env` in the root folder alongside `telegram_bot.py`:

```env
TELEGRAM_BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ_example
TELEGRAM_CHAT_ID=987654321
TELEGRAM_TIMEOUT=30
TELEGRAM_LOG_LEVEL=INFO
```

> **Why is there a dot in `.env`?**  
> Operating systems treat filenames starting with a dot as **hidden files**. This keeps sensitive credentials tucked away so you don't accidentally share them or commit them to public version control.

### Step 3.2: Inspecting and Verifying Your `.env` File

#### On Linux / macOS:
```bash
# Check if the file exists (the -a flag reveals hidden files)
ls -la .env

# Print the contents
cat .env

# Edit the file in the terminal
nano .env
```

#### On Windows:
```powershell
# In PowerShell:
Get-ChildItem -Force .env
Get-Content .env
notepad .env
```

#### Test if Python Can Read It:
Run this one-liner in your terminal to verify that `python-dotenv` loads the file correctly:

```bash
python -c "import os; from dotenv import load_dotenv; load_dotenv(); print('Token loaded:', bool(os.getenv('TELEGRAM_BOT_TOKEN'))); print('Chat ID:', os.getenv('TELEGRAM_CHAT_ID'))"
```

If configured correctly, you will see:
```text
Token loaded: True
Chat ID: 987654321
```

---

## 4. Using the Built-In Terminal Commands (CLI)

`telegram_bot.py` has a built-in command-line interface. You can test your setup directly from the terminal without writing separate scripts.

### 1. Verify Bot Credentials
Test if your token connects to Telegram:
```bash
python telegram_bot.py me
```
*Output:*
```text
Bot Identity: ID=123456789, Username=@my_sample_alert_bot, Name=My Alert Bot
```

### 2. Send a Quick Notification
Send a message using the default `TELEGRAM_CHAT_ID` set in your `.env`:
```bash
python telegram_bot.py send "Hello from the command line!"
```

### 3. Send Attachments (Files, PDFs, Images)
Pass one or more `-a` (attachment) flags:
```bash
python telegram_bot.py send "Server report" -a ./report.pdf -a ./diagram.png
```

### 4. Start the Interactive Polling Engine
Start listening for messages, commands, and button clicks:
```bash
python telegram_bot.py poll
```
While running, open Telegram and send your bot `/start` or `/ping`. Press `Ctrl + C` in the terminal to stop.

### 5. Inspect Webhook Status
```bash
python telegram_bot.py webhook-info
```

### 6. Run the Built-In Self Tests
Verify that all dataclasses, parsers, and token masking logic work:
```bash
python telegram_bot.py test
```

---

## 5. Using the Bot in Python Code

### Pattern 1: Simple One-Line Alerts (`Notifier`)

If you want a drop-in alert system for existing scripts, backups, or cron jobs, use `Notifier`. It automatically reads credentials from your `.env` file:

```python
from telegram_bot import Notifier

# Send a basic text alert
Notifier.send("Backup completed successfully!")

# Send formatted messages with Markdown
Notifier.send(
    "*Warning:* High CPU usage detected on web-01!",
    parse_mode="Markdown"
)

# Send alerts with file attachments (PDFs, logs, images)
Notifier.send(
    "Weekly metrics attached.",
    attachments=["/var/logs/summary.pdf", "/tmp/graph.png"]
)
```

---

### Pattern 2: Advanced Messages & Media (`TelegramClient`)

Use `TelegramClient` when you need direct access to chat operations, inline buttons, or message editing:

```python
from telegram_bot import (
    TelegramClient,
    InlineKeyboardMarkupBuilder,
    InlineKeyboardButtonBuilder,
)

# Initialize client (uses values from .env by default)
client = TelegramClient()

# 1. Send a text message
sent_msg = client.send_message(
    chat_id=987654321,
    text="Deploying version 2.4.0..."
)

# 2. Edit that message in-place
client.edit_message(
    chat_id=987654321,
    message_id=sent_msg.message_id,
    text="Deployment finished successfully!"
)

# 3. Send inline buttons
buttons = (
    InlineKeyboardMarkupBuilder()
    .row(
        InlineKeyboardButtonBuilder.callback("Approve", "btn_approve"),
        InlineKeyboardButtonBuilder.callback("Reject", "btn_reject"),
    )
    .add_button("View Logs", url="https://status.example.com")
)

client.send_message(
    chat_id=987654321,
    text="Authorize production rollout?",
    reply_markup=buttons
)

# 4. Send media (supports local file paths, web URLs, or Telegram file IDs)
client.send_photo("https://picsum.photos/600/400", caption="Remote photo test")
client.send_document("./invoice.pdf", caption="Your requested invoice")
```

---

### Pattern 3: Interactive Bot with Commands & Buttons (`PollingBot`)

Create an interactive bot that responds to commands (`/start`, `/status`) and handles button presses:

```python
from telegram_bot import (
    TelegramClient,
    Router,
    PollingBot,
    Update,
    InlineKeyboardMarkupBuilder,
    InlineKeyboardButtonBuilder,
)

client = TelegramClient()
router = Router()

# Command Handler: /start
@router.command("start")
def handle_start(update: Update, bot_client: TelegramClient):
    if update.message:
        user_name = update.message.from_user.first_name if update.message.from_user else "there"
        bot_client.send_message(
            chat_id=update.message.chat.id,
            text=f"Welcome, {user_name}! Type /help for options."
        )

# Command Handler: /menu (sends inline keyboard)
@router.command("menu")
def handle_menu(update: Update, bot_client: TelegramClient):
    if update.message:
        keyboard = (
            InlineKeyboardMarkupBuilder()
            .row(
                InlineKeyboardButtonBuilder.callback("Option A", "opt_a"),
                InlineKeyboardButtonBuilder.callback("Option B", "opt_b"),
            )
        )
        bot_client.send_message(
            chat_id=update.message.chat.id,
            text="Select an action:",
            reply_markup=keyboard
        )

# Callback Handler: triggered when a user clicks an inline button
@router.callback()
def handle_callbacks(update: Update, bot_client: TelegramClient):
    if update.callback_query:
        query_data = update.callback_query.data
        
        # Acknowledge the button press (removes the loading spinner on the button)
        bot_client.answer_callback_query(
            callback_query_id=update.callback_query.id,
            text=f"Selected: {query_data}",
            show_alert=False
        )

# Catch-all Handler: echoes plain text messages
@router.message()
def handle_messages(update: Update, bot_client: TelegramClient):
    if update.message and update.message.text:
        bot_client.send_message(
            chat_id=update.message.chat.id,
            text=f"You said: {update.message.text}"
        )

# Run the polling loop
if __name__ == "__main__":
    bot = PollingBot(client=client, router=router)
    print("Bot is listening for messages. Press Ctrl+C to stop.")
    bot.run()
```

---

### Pattern 4: Webhook Integration (FastAPI / Flask)

For production web services, use `WebhookProcessor` to convert raw HTTP POST payloads into updates without long polling:

#### FastAPI Example:
```python
from fastapi import FastAPI, Request
from telegram_bot import TelegramClient, Router, WebhookProcessor

app = FastAPI()
client = TelegramClient()
router = Router()
processor = WebhookProcessor(client, router)

@router.command("ping")
def ping_cmd(update, client):
    if update.message:
        client.send_message(chat_id=update.message.chat.id, text="Pong!")

@app.post("/telegram-webhook")
async def telegram_webhook(request: Request):
    payload = await request.body()
    processor.process_raw_payload(payload.decode("utf-8"))
    return {"ok": True}
```

#### Flask Example:
```python
from flask import Flask, request, jsonify
from telegram_bot import TelegramClient, Router, WebhookProcessor

app = Flask(__name__)
client = TelegramClient()
router = Router()
processor = WebhookProcessor(client, router)

@router.command("ping")
def ping_cmd(update, client):
    if update.message:
        client.send_message(chat_id=update.message.chat.id, text="Pong!")

@app.route("/telegram-webhook", methods=["POST"])
def telegram_webhook():
    payload = request.get_data(as_text=True)
    processor.process_raw_payload(payload)
    return jsonify({"ok": True}), 200
```

---

## 6. Common Issues & Troubleshooting

| Error / Symptom | Probable Cause | Solution |
| :--- | :--- | :--- |
| **`TelegramAuthError: HTTP 401 Unauthorized`** | The bot token in `.env` is incorrect or was revoked. | Verify the token with `@BotFather` and check for trailing spaces in `.env`. |
| **`TelegramApiError [400]: chat not found`** | The `TELEGRAM_CHAT_ID` is wrong, or you haven't messaged the bot yet. | Telegram bots cannot message users first. Open your bot in Telegram and click **Start** or send `/start`. |
| **`TelegramApiError [409]: Conflict: can't use getUpdates while webhook is active`** | A webhook was previously configured on this token. | Delete the active webhook with `python telegram_bot.py delete-webhook` before using polling. |
| **`Configuration Error: Missing required environment variable`** | Python cannot find your `.env` file. | Ensure the `.env` file is in the same directory where you run the script, or pass the path to `Config.from_env(".env")`. |
| **`TelegramRateLimitError: HTTP 429`** | You sent too many messages in a short time window. | The client automatically backs off and retries, but make sure not to exceed Telegram's rate limit of ~30 messages per second across chats. |