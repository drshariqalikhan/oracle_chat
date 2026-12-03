# =============================================================================
# Imports
# =============================================================================

from __future__ import annotations

import argparse
import inspect
import json
import logging
import mimetypes
import os
import re
import signal
import sys
import time
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Pattern,
    Sequence,
    Tuple,
    Union,
)
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

# =============================================================================
# Exceptions
# =============================================================================


class TelegramError(Exception):
    """Base exception for all Telegram-related operations."""

    def __init__(self, message: str, raw_response: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.message: str = message
        self.raw_response: Optional[Dict[str, Any]] = raw_response

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(message={self.message!r}, raw_response={self.raw_response!r})"


class TelegramNetworkError(TelegramError):
    """Raised when low-level network connectivity or HTTP protocol errors occur."""

    def __init__(
        self,
        message: str,
        original_exception: Optional[Exception] = None,
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message, raw_response=raw_response)
        self.original_exception: Optional[Exception] = original_exception

    def __repr__(self) -> str:
        return (
            f"TelegramNetworkError(message={self.message!r}, "
            f"original_exception={self.original_exception!r})"
        )


class TelegramApiError(TelegramError):
    """Raised when Telegram API returns an error response ('ok': False)."""

    def __init__(
        self,
        message: str,
        error_code: int,
        description: str,
        parameters: Optional[Dict[str, Any]] = None,
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> None:
        full_message = f"Telegram API error {error_code}: {description}"
        super().__init__(full_message, raw_response=raw_response)
        self.error_code: int = error_code
        self.description: str = description
        self.parameters: Dict[str, Any] = parameters or {}

    def __repr__(self) -> str:
        return (
            f"TelegramApiError(error_code={self.error_code!r}, "
            f"description={self.description!r}, parameters={self.parameters!r})"
        )


class TelegramAuthError(TelegramApiError):
    """Raised when Telegram returns HTTP 401 Unauthorized (invalid bot token)."""

    def __init__(
        self,
        message: str = "Invalid or revoked bot token (HTTP 401 Unauthorized)",
        error_code: int = 401,
        description: str = "Unauthorized",
        parameters: Optional[Dict[str, Any]] = None,
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            message=message,
            error_code=error_code,
            description=description,
            parameters=parameters,
            raw_response=raw_response,
        )


class TelegramRateLimitError(TelegramApiError):
    """Raised when Telegram API limits requests (HTTP 429 Too Many Requests)."""

    def __init__(
        self,
        message: str,
        retry_after: int,
        error_code: int = 429,
        description: str = "Too Many Requests: retry after",
        parameters: Optional[Dict[str, Any]] = None,
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            message=message,
            error_code=error_code,
            description=description,
            parameters=parameters,
            raw_response=raw_response,
        )
        self.retry_after: int = retry_after

    def __repr__(self) -> str:
        return (
            f"TelegramRateLimitError(retry_after={self.retry_after!r}, "
            f"error_code={self.error_code!r}, description={self.description!r})"
        )


# =============================================================================
# Logging
# =============================================================================


class SensitiveTokenFilter(logging.Filter):
    """Log filter that masks Telegram bot tokens across all log record messages and arguments."""

    TOKEN_REGEX: Pattern[str] = re.compile(r"bot\d{6,13}:[A-Za-z0-9_-]{35,}")
    STANDALONE_TOKEN_REGEX: Pattern[str] = re.compile(r"\b\d{6,13}:[A-Za-z0-9_-]{35,}\b")

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.mask_token(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: self.mask_token(str(v)) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    self.mask_token(str(v)) if isinstance(v, str) else v
                    for v in record.args
                )
        return True

    @classmethod
    def mask_token(cls, text: str) -> str:
        """Mask bot token strings inside arbitrary text."""
        def _replace_bot_token(match: re.Match[str]) -> str:
            full = match.group(0)
            prefix = "bot"
            token_part = full[3:]
            parts = token_part.split(":", 1)
            bot_id = parts[0]
            secret = parts[1] if len(parts) > 1 else ""
            masked_secret = secret[:3] + "..." + secret[-3:] if len(secret) > 6 else "..."
            return f"{prefix}{bot_id}:{masked_secret}"

        def _replace_bare_token(match: re.Match[str]) -> str:
            full = match.group(0)
            parts = full.split(":", 1)
            bot_id = parts[0]
            secret = parts[1] if len(parts) > 1 else ""
            masked_secret = secret[:3] + "..." + secret[-3:] if len(secret) > 6 else "..."
            return f"{bot_id}:{masked_secret}"

        text = cls.TOKEN_REGEX.sub(_replace_bot_token, text)
        return cls.STANDALONE_TOKEN_REGEX.sub(_replace_bare_token, text)


def setup_logging(log_level: str = "INFO") -> logging.Logger:
    """Configure and return root/module logger with masked token security and structured format."""
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)
    logger = logging.getLogger("telegram_bot")
    logger.setLevel(numeric_level)

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(numeric_level)
        formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SensitiveTokenFilter())
        logger.addHandler(handler)
        logger.propagate = False

    return logger


logger = setup_logging()

# =============================================================================
# Configuration
# =============================================================================


@dataclass(frozen=True)
class Config:
    """Immutable environment-driven configuration model."""

    bot_token: str
    default_chat_id: Optional[str] = None
    timeout: float = 30.0
    webhook_url: Optional[str] = None
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env_path: Optional[str] = None) -> Config:
        """Load configuration from environment variables or optional .env file."""
        if env_path:
            load_dotenv(dotenv_path=env_path)
        else:
            load_dotenv()

        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise ValueError(
                "Missing required environment variable: TELEGRAM_BOT_TOKEN. "
                "Ensure it is defined in your environment or .env file."
            )

        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip() or None
        timeout_str = os.environ.get("TELEGRAM_TIMEOUT", "30").strip()
        try:
            timeout = float(timeout_str)
        except ValueError:
            timeout = 30.0

        webhook_url = os.environ.get("TELEGRAM_WEBHOOK_URL", "").strip() or None
        log_level = os.environ.get("TELEGRAM_LOG_LEVEL", "INFO").strip().upper()

        return cls(
            bot_token=token,
            default_chat_id=chat_id,
            timeout=timeout,
            webhook_url=webhook_url,
            log_level=log_level,
        )

    def mask_token(self) -> str:
        """Return masked representation of bot token for safe reporting."""
        if ":" in self.bot_token:
            bot_id, secret = self.bot_token.split(":", 1)
            masked = secret[:3] + "..." + secret[-3:] if len(secret) > 6 else "..."
            return f"{bot_id}:{masked}"
        return "******"


# =============================================================================
# Dataclasses
# =============================================================================


@dataclass
class User:
    """Represents a Telegram user or bot."""

    id: int
    is_bot: bool
    first_name: str
    last_name: Optional[str] = None
    username: Optional[str] = None
    language_code: Optional[str] = None
    can_join_groups: Optional[bool] = None
    can_read_all_group_messages: Optional[bool] = None
    supports_inline_queries: Optional[bool] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[User]:
        if not data:
            return None
        return cls(
            id=data["id"],
            is_bot=data.get("is_bot", False),
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name"),
            username=data.get("username"),
            language_code=data.get("language_code"),
            can_join_groups=data.get("can_join_groups"),
            can_read_all_group_messages=data.get("can_read_all_group_messages"),
            supports_inline_queries=data.get("supports_inline_queries"),
            raw_data=data,
        )


@dataclass
class ChatPhoto:
    """Represents chat photo identifiers."""

    small_file_id: str
    small_file_unique_id: str
    big_file_id: str
    big_file_unique_id: str
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[ChatPhoto]:
        if not data:
            return None
        return cls(
            small_file_id=data.get("small_file_id", ""),
            small_file_unique_id=data.get("small_file_unique_id", ""),
            big_file_id=data.get("big_file_id", ""),
            big_file_unique_id=data.get("big_file_unique_id", ""),
            raw_data=data,
        )


@dataclass
class Chat:
    """Represents a Telegram chat (private, group, supergroup, channel)."""

    id: int
    type: str
    title: Optional[str] = None
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    photo: Optional[ChatPhoto] = None
    description: Optional[str] = None
    invite_link: Optional[str] = None
    slow_mode_delay: Optional[int] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[Chat]:
        if not data:
            return None
        return cls(
            id=data["id"],
            type=data.get("type", "private"),
            title=data.get("title"),
            username=data.get("username"),
            first_name=data.get("first_name"),
            last_name=data.get("last_name"),
            photo=ChatPhoto.from_dict(data.get("photo")),
            description=data.get("description"),
            invite_link=data.get("invite_link"),
            slow_mode_delay=data.get("slow_mode_delay"),
            raw_data=data,
        )


@dataclass
class PhotoSize:
    """Represents one size of a photo or a file / sticker thumbnail."""

    file_id: str
    file_unique_id: str
    width: int
    height: int
    file_size: Optional[int] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[PhotoSize]:
        if not data:
            return None
        return cls(
            file_id=data.get("file_id", ""),
            file_unique_id=data.get("file_unique_id", ""),
            width=data.get("width", 0),
            height=data.get("height", 0),
            file_size=data.get("file_size"),
            raw_data=data,
        )


@dataclass
class Document:
    """Represents a general file (as opposed to photos or audio)."""

    file_id: str
    file_unique_id: str
    thumbnail: Optional[PhotoSize] = None
    file_name: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[Document]:
        if not data:
            return None
        thumb_dict = data.get("thumbnail") or data.get("thumb")
        return cls(
            file_id=data.get("file_id", ""),
            file_unique_id=data.get("file_unique_id", ""),
            thumbnail=PhotoSize.from_dict(thumb_dict),
            file_name=data.get("file_name"),
            mime_type=data.get("mime_type"),
            file_size=data.get("file_size"),
            raw_data=data,
        )


@dataclass
class Video:
    """Represents a video file."""

    file_id: str
    file_unique_id: str
    width: int
    height: int
    duration: int
    thumbnail: Optional[PhotoSize] = None
    file_name: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[Video]:
        if not data:
            return None
        thumb_dict = data.get("thumbnail") or data.get("thumb")
        return cls(
            file_id=data.get("file_id", ""),
            file_unique_id=data.get("file_unique_id", ""),
            width=data.get("width", 0),
            height=data.get("height", 0),
            duration=data.get("duration", 0),
            thumbnail=PhotoSize.from_dict(thumb_dict),
            file_name=data.get("file_name"),
            mime_type=data.get("mime_type"),
            file_size=data.get("file_size"),
            raw_data=data,
        )


@dataclass
class Audio:
    """Represents an audio file to be treated as music."""

    file_id: str
    file_unique_id: str
    duration: int
    performer: Optional[str] = None
    title: Optional[str] = None
    file_name: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    thumbnail: Optional[PhotoSize] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[Audio]:
        if not data:
            return None
        thumb_dict = data.get("thumbnail") or data.get("thumb")
        return cls(
            file_id=data.get("file_id", ""),
            file_unique_id=data.get("file_unique_id", ""),
            duration=data.get("duration", 0),
            performer=data.get("performer"),
            title=data.get("title"),
            file_name=data.get("file_name"),
            mime_type=data.get("mime_type"),
            file_size=data.get("file_size"),
            thumbnail=PhotoSize.from_dict(thumb_dict),
            raw_data=data,
        )


@dataclass
class Animation:
    """Represents an animation file (GIF or H.264/MPEG-4 AVC video without sound)."""

    file_id: str
    file_unique_id: str
    width: int
    height: int
    duration: int
    thumbnail: Optional[PhotoSize] = None
    file_name: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[Animation]:
        if not data:
            return None
        thumb_dict = data.get("thumbnail") or data.get("thumb")
        return cls(
            file_id=data.get("file_id", ""),
            file_unique_id=data.get("file_unique_id", ""),
            width=data.get("width", 0),
            height=data.get("height", 0),
            duration=data.get("duration", 0),
            thumbnail=PhotoSize.from_dict(thumb_dict),
            file_name=data.get("file_name"),
            mime_type=data.get("mime_type"),
            file_size=data.get("file_size"),
            raw_data=data,
        )


@dataclass
class MessageEntity:
    """Represents one special entity in a text message (e.g. hashtags, commands)."""

    type: str
    offset: int
    length: int
    url: Optional[str] = None
    user: Optional[User] = None
    language: Optional[str] = None
    custom_emoji_id: Optional[str] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[MessageEntity]:
        if not data:
            return None
        return cls(
            type=data.get("type", ""),
            offset=data.get("offset", 0),
            length=data.get("length", 0),
            url=data.get("url"),
            user=User.from_dict(data.get("user")),
            language=data.get("language"),
            custom_emoji_id=data.get("custom_emoji_id"),
            raw_data=data,
        )


@dataclass
class Message:
    """Represents a Telegram message."""

    message_id: int
    date: int
    chat: Chat
    from_user: Optional[User] = None
    text: Optional[str] = None
    entities: List[MessageEntity] = field(default_factory=list)
    caption: Optional[str] = None
    caption_entities: List[MessageEntity] = field(default_factory=list)
    document: Optional[Document] = None
    photo: List[PhotoSize] = field(default_factory=list)
    video: Optional[Video] = None
    audio: Optional[Audio] = None
    animation: Optional[Animation] = None
    reply_to_message: Optional[Message] = None
    forward_from: Optional[User] = None
    forward_date: Optional[int] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[Message]:
        if not data:
            return None

        entities_raw = data.get("entities") or []
        caption_entities_raw = data.get("caption_entities") or []
        photo_raw = data.get("photo") or []

        entities = [
            MessageEntity.from_dict(e) for e in entities_raw if e is not None
        ]
        entities_filtered = [e for e in entities if e is not None]

        caption_entities = [
            MessageEntity.from_dict(e) for e in caption_entities_raw if e is not None
        ]
        caption_entities_filtered = [e for e in caption_entities if e is not None]

        photos = [PhotoSize.from_dict(p) for p in photo_raw if p is not None]
        photos_filtered = [p for p in photos if p is not None]

        reply_raw = data.get("reply_to_message")
        reply_obj = cls.from_dict(reply_raw) if reply_raw else None

        chat_dict = data.get("chat")
        if not chat_dict:
            return None
        chat_obj = Chat.from_dict(chat_dict)
        if not chat_obj:
            return None

        return cls(
            message_id=data["message_id"],
            date=data.get("date", 0),
            chat=chat_obj,
            from_user=User.from_dict(data.get("from")),
            text=data.get("text"),
            entities=entities_filtered,
            caption=data.get("caption"),
            caption_entities=caption_entities_filtered,
            document=Document.from_dict(data.get("document")),
            photo=photos_filtered,
            video=Video.from_dict(data.get("video")),
            audio=Audio.from_dict(data.get("audio")),
            animation=Animation.from_dict(data.get("animation")),
            reply_to_message=reply_obj,
            forward_from=User.from_dict(data.get("forward_from")),
            forward_date=data.get("forward_date"),
            raw_data=data,
        )


@dataclass
class CallbackQuery:
    """Represents an incoming callback query from a callback button in an inline keyboard."""

    id: str
    from_user: User
    chat_instance: str
    message: Optional[Message] = None
    data: Optional[str] = None
    inline_message_id: Optional[str] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[CallbackQuery]:
        if not data:
            return None
        user = User.from_dict(data.get("from"))
        if not user:
            return None
        return cls(
            id=data["id"],
            from_user=user,
            chat_instance=data.get("chat_instance", ""),
            message=Message.from_dict(data.get("message")),
            data=data.get("data"),
            inline_message_id=data.get("inline_message_id"),
            raw_data=data,
        )


@dataclass
class ChatMember:
    """Represents information about one member of a chat."""

    user: User
    status: str
    custom_title: Optional[str] = None
    until_date: Optional[int] = None
    can_be_edited: Optional[bool] = None
    can_manage_chat: Optional[bool] = None
    can_change_info: Optional[bool] = None
    can_post_messages: Optional[bool] = None
    can_edit_messages: Optional[bool] = None
    can_delete_messages: Optional[bool] = None
    can_invite_users: Optional[bool] = None
    can_restrict_members: Optional[bool] = None
    can_pin_messages: Optional[bool] = None
    can_promote_members: Optional[bool] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[ChatMember]:
        if not data:
            return None
        user = User.from_dict(data.get("user"))
        if not user:
            return None
        return cls(
            user=user,
            status=data.get("status", "member"),
            custom_title=data.get("custom_title"),
            until_date=data.get("until_date"),
            can_be_edited=data.get("can_be_edited"),
            can_manage_chat=data.get("can_manage_chat"),
            can_change_info=data.get("can_change_info"),
            can_post_messages=data.get("can_post_messages"),
            can_edit_messages=data.get("can_edit_messages"),
            can_delete_messages=data.get("can_delete_messages"),
            can_invite_users=data.get("can_invite_users"),
            can_restrict_members=data.get("can_restrict_members"),
            can_pin_messages=data.get("can_pin_messages"),
            can_promote_members=data.get("can_promote_members"),
            raw_data=data,
        )


@dataclass
class WebhookInfo:
    """Represents the current status of a webhook."""

    url: str
    has_custom_certificate: bool
    pending_update_count: int
    ip_address: Optional[str] = None
    last_error_date: Optional[int] = None
    last_error_message: Optional[str] = None
    max_connections: Optional[int] = None
    allowed_updates: List[str] = field(default_factory=list)
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional[WebhookInfo]:
        if not data:
            return None
        return cls(
            url=data.get("url", ""),
            has_custom_certificate=data.get("has_custom_certificate", False),
            pending_update_count=data.get("pending_update_count", 0),
            ip_address=data.get("ip_address"),
            last_error_date=data.get("last_error_date"),
            last_error_message=data.get("last_error_message"),
            max_connections=data.get("max_connections"),
            allowed_updates=data.get("allowed_updates") or [],
            raw_data=data,
        )


@dataclass
class Update:
    """Represents an incoming update from Telegram."""

    update_id: int
    message: Optional[Message] = None
    edited_message: Optional[Message] = None
    channel_post: Optional[Message] = None
    edited_channel_post: Optional[Message] = None
    callback_query: Optional[CallbackQuery] = None
    raw_data: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Update:
        return cls(
            update_id=data["update_id"],
            message=Message.from_dict(data.get("message")),
            edited_message=Message.from_dict(data.get("edited_message")),
            channel_post=Message.from_dict(data.get("channel_post")),
            edited_channel_post=Message.from_dict(data.get("edited_channel_post")),
            callback_query=CallbackQuery.from_dict(data.get("callback_query")),
            raw_data=data,
        )


# =============================================================================
# Inline Keyboard Builders
# =============================================================================


class InlineKeyboardButtonBuilder:
    """Constructs inline keyboard button specifications."""

    @staticmethod
    def callback(text: str, callback_data: str) -> Dict[str, str]:
        """Construct a callback button that triggers a callback query."""
        return {"text": text, "callback_data": callback_data}

    @staticmethod
    def url(text: str, target_url: str) -> Dict[str, str]:
        """Construct a URL button that opens a browser link."""
        return {"text": text, "url": target_url}

    @staticmethod
    def switch_inline(text: str, query: str = "") -> Dict[str, str]:
        """Construct a button that prompts user to select a chat and inserts inline query."""
        return {"text": text, "switch_inline_query": query}

    @staticmethod
    def switch_inline_current_chat(text: str, query: str = "") -> Dict[str, str]:
        """Construct a button that inserts the inline query into current chat's input field."""
        return {"text": text, "switch_inline_query_current_chat": query}


class InlineKeyboardMarkupBuilder:
    """Fluent builder for creating Telegram InlineKeyboardMarkup objects."""

    def __init__(self) -> None:
        self._rows: List[List[Dict[str, Any]]] = []

    def row(self, *buttons: Dict[str, Any]) -> InlineKeyboardMarkupBuilder:
        """Append a row of buttons to the inline keyboard."""
        filtered_buttons = [b for b in buttons if b]
        if filtered_buttons:
            self._rows.append(filtered_buttons)
        return self

    def add_button(
        self,
        text: str,
        callback_data: Optional[str] = None,
        url: Optional[str] = None,
    ) -> InlineKeyboardMarkupBuilder:
        """Add a single button on a new row."""
        button: Dict[str, Any] = {"text": text}
        if callback_data is not None:
            button["callback_data"] = callback_data
        elif url is not None:
            button["url"] = url
        else:
            raise ValueError("Either callback_data or url must be provided.")
        self._rows.append([button])
        return self

    def build(self) -> Dict[str, Any]:
        """Generate the final JSON-serializable Telegram inline keyboard dictionary."""
        return {"inline_keyboard": self._rows}

    def to_json(self) -> str:
        """Generate JSON string representation of inline keyboard."""
        return json.dumps(self.build())


# =============================================================================
# Telegram API Transport
# =============================================================================


class TelegramTransport:
    """Robust HTTP transport layer for Telegram Bot API with retries and exponential backoff."""

    BASE_URL: str = "https://api.telegram.org/bot"

    def __init__(
        self,
        bot_token: str,
        timeout: float = 30.0,
        max_retries: int = 4,
        backoff_factor: float = 1.5,
        session: Optional[requests.Session] = None,
    ) -> None:
        if not bot_token or not bot_token.strip():
            raise ValueError("bot_token must not be empty.")
        self._bot_token: str = bot_token.strip()
        self._timeout: float = timeout
        self._max_retries: int = max_retries
        self._backoff_factor: float = backoff_factor
        self._session: requests.Session = session or requests.Session()

    @property
    def endpoint_base(self) -> str:
        """Return base URL containing token for request execution."""
        return f"{self.BASE_URL}{self._bot_token}"

    def close(self) -> None:
        """Close the underlying requests Session."""
        self._session.close()

    def _parse_telegram_response(self, response: requests.Response) -> Dict[str, Any]:
        """Inspect HTTP response and parse Telegram API payload or raise corresponding exceptions."""
        try:
            payload: Dict[str, Any] = response.json()
        except Exception as exc:
            if response.status_code == 401:
                raise TelegramAuthError(
                    message="Unauthorized: Invalid bot token",
                    error_code=401,
                    description="Unauthorized",
                ) from exc
            raise TelegramNetworkError(
                f"Failed to decode Telegram JSON response (HTTP {response.status_code}): {response.text}",
                original_exception=exc,
            ) from exc

        if not payload.get("ok", False):
            error_code = payload.get("error_code", response.status_code)
            description = payload.get("description", "Unknown Telegram API Error")
            parameters = payload.get("parameters", {})

            if error_code == 401:
                raise TelegramAuthError(
                    message=f"Unauthorized: {description}",
                    error_code=error_code,
                    description=description,
                    parameters=parameters,
                    raw_response=payload,
                )
            if error_code == 429:
                retry_after = parameters.get("retry_after", 1)
                raise TelegramRateLimitError(
                    message=f"Rate limit exceeded. Retry after {retry_after} seconds. Description: {description}",
                    retry_after=retry_after,
                    error_code=error_code,
                    description=description,
                    parameters=parameters,
                    raw_response=payload,
                )
            raise TelegramApiError(
                message=f"Telegram API Error [{error_code}]: {description}",
                error_code=error_code,
                description=description,
                parameters=parameters,
                raw_response=payload,
            )

        return payload

    def request(
        self,
        method: str,
        telegram_method: str,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Execute HTTP request against Telegram API with automated exponential retry and backoff."""
        url = f"{self.endpoint_base}/{telegram_method}"
        req_timeout = timeout if timeout is not None else self._timeout
        attempt = 0

        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        clean_data = {k: v for k, v in (data or {}).items() if v is not None}

        # Convert complex objects inside data to JSON strings
        for k, v in list(clean_data.items()):
            if isinstance(v, (dict, list)):
                clean_data[k] = json.dumps(v)

        while True:
            attempt += 1
            try:
                logger.debug(
                    "Executing Telegram request method=%s endpoint=%s attempt=%d",
                    telegram_method,
                    method.upper(),
                    attempt,
                )

                response = self._session.request(
                    method=method.upper(),
                    url=url,
                    params=clean_params or None,
                    data=clean_data or None,
                    files=files,
                    timeout=req_timeout,
                )

                return self._parse_telegram_response(response)

            except TelegramRateLimitError as rate_err:
                logger.warning(
                    "Telegram rate limited us on %s: sleeping for %d seconds",
                    telegram_method,
                    rate_err.retry_after,
                )
                if attempt > self._max_retries:
                    raise
                time.sleep(rate_err.retry_after)

            except (requests.RequestException, TelegramNetworkError) as net_err:
                logger.warning(
                    "Network error during Telegram %s request (attempt %d/%d): %s",
                    telegram_method,
                    attempt,
                    self._max_retries,
                    str(net_err),
                )
                if attempt >= self._max_retries:
                    raise TelegramNetworkError(
                        f"Max retries ({self._max_retries}) exceeded for {telegram_method}: {net_err}",
                        original_exception=net_err,
                    ) from net_err

                sleep_time = self._backoff_factor ** attempt
                time.sleep(sleep_time)

    def get(
        self,
        telegram_method: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Issue an HTTP GET request to Telegram API."""
        return self.request("GET", telegram_method, params=params, timeout=timeout)

    def post(
        self,
        telegram_method: str,
        data: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Issue an HTTP POST request to Telegram API."""
        return self.request(
            "POST",
            telegram_method,
            data=data,
            files=files,
            timeout=timeout,
        )


# =============================================================================
# Telegram Client
# =============================================================================


class TelegramClient:
    """Production Telegram Bot API Client providing comprehensive messaging and administration methods."""

    def __init__(
        self,
        bot_token: Optional[str] = None,
        timeout: Optional[float] = None,
        default_chat_id: Optional[Union[int, str]] = None,
        transport: Optional[TelegramTransport] = None,
    ) -> None:
        if transport is not None:
            self.transport: TelegramTransport = transport
            self.default_chat_id: Optional[str] = (
                str(default_chat_id) if default_chat_id else None
            )
        else:
            token = bot_token or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
            if not token:
                raise ValueError("A valid bot_token must be provided or set in TELEGRAM_BOT_TOKEN.")
            req_timeout = timeout or float(os.environ.get("TELEGRAM_TIMEOUT", "30"))
            self.transport = TelegramTransport(bot_token=token, timeout=req_timeout)
            env_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip() or None
            self.default_chat_id = str(default_chat_id) if default_chat_id else env_chat_id

    def _resolve_chat_id(self, chat_id: Optional[Union[int, str]]) -> Union[int, str]:
        """Resolve explicitly supplied chat ID or fallback to configured default."""
        target = chat_id if chat_id is not None else self.default_chat_id
        if target is None:
            raise ValueError(
                "No chat_id provided and default_chat_id is not configured."
            )
        return target

    def _prepare_media_payload(
        self,
        media_field_name: str,
        media_input: Union[str, Path, bytes, Tuple[str, bytes]],
    ) -> Tuple[Dict[str, Any], Dict[str, Any], List[Any]]:
        """
        Analyze media input (path, URL, file_id, raw bytes) and prepare payload and files dict.
        Returns: (data_dict, files_dict, list_of_opened_file_handles)
        """
        data: Dict[str, Any] = {}
        files: Dict[str, Any] = {}
        opened_handles: List[Any] = []

        if isinstance(media_input, (str, Path)):
            path_str = str(media_input)
            parsed_url = urlparse(path_str)

            # Check if it's an HTTP/HTTPS URL
            if parsed_url.scheme in ("http", "https"):
                data[media_field_name] = path_str
                return data, files, opened_handles

            local_path = Path(path_str)
            if local_path.is_file():
                # Multipart local file upload
                mime, _ = mimetypes.guess_type(local_path.name)
                mime = mime or "application/octet-stream"
                handle = open(local_path, "rb")
                opened_handles.append(handle)
                files[media_field_name] = (local_path.name, handle, mime)
                return data, files, opened_handles

            # Otherwise, treat as Telegram existing file_id
            data[media_field_name] = path_str
            return data, files, opened_handles

        if isinstance(media_input, tuple):
            filename, file_bytes = media_input
            mime, _ = mimetypes.guess_type(filename)
            mime = mime or "application/octet-stream"
            files[media_field_name] = (filename, file_bytes, mime)
            return data, files, opened_handles

        if isinstance(media_input, bytes):
            files[media_field_name] = ("file.bin", media_input, "application/octet-stream")
            return data, files, opened_handles

        raise ValueError(f"Unsupported media input type: {type(media_input)}")

    # -------------------------------------------------------------------------
    # Bot Information
    # -------------------------------------------------------------------------

    def get_me(self) -> User:
        """Fetch bot identity and details via getMe."""
        res = self.transport.get("getMe")
        user = User.from_dict(res.get("result"))
        if not user:
            raise TelegramError("Malformed response payload from getMe", raw_response=res)
        return user

    def set_my_commands(
        self,
        commands: List[Dict[str, str]],
        scope: Optional[Dict[str, Any]] = None,
        language_code: Optional[str] = None,
    ) -> bool:
        """Update bot command menu via setMyCommands."""
        payload: Dict[str, Any] = {"commands": json.dumps(commands)}
        if scope:
            payload["scope"] = json.dumps(scope)
        if language_code:
            payload["language_code"] = language_code
        res = self.transport.post("setMyCommands", data=payload)
        return bool(res.get("result", False))

    def delete_my_commands(
        self,
        scope: Optional[Dict[str, Any]] = None,
        language_code: Optional[str] = None,
    ) -> bool:
        """Delete bot command menu via deleteMyCommands."""
        payload: Dict[str, Any] = {}
        if scope:
            payload["scope"] = json.dumps(scope)
        if language_code:
            payload["language_code"] = language_code
        res = self.transport.post("deleteMyCommands", data=payload)
        return bool(res.get("result", False))

    # -------------------------------------------------------------------------
    # Messaging
    # -------------------------------------------------------------------------

    def send_message(
        self,
        text: str,
        chat_id: Optional[Union[int, str]] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[Union[Dict[str, Any], InlineKeyboardMarkupBuilder, str]] = None,
        reply_to_message_id: Optional[int] = None,
        disable_web_page_preview: Optional[bool] = None,
        disable_notification: Optional[bool] = None,
    ) -> Message:
        """Send text message via sendMessage."""
        cid = self._resolve_chat_id(chat_id)
        payload: Dict[str, Any] = {
            "chat_id": cid,
            "text": text,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_to_message_id:
            payload["reply_to_message_id"] = reply_to_message_id
        if disable_web_page_preview is not None:
            payload["disable_web_page_preview"] = disable_web_page_preview
        if disable_notification is not None:
            payload["disable_notification"] = disable_notification
        if reply_markup is not None:
            if isinstance(reply_markup, InlineKeyboardMarkupBuilder):
                payload["reply_markup"] = reply_markup.build()
            else:
                payload["reply_markup"] = reply_markup

        res = self.transport.post("sendMessage", data=payload)
        msg = Message.from_dict(res.get("result"))
        if not msg:
            raise TelegramError("Malformed response payload from sendMessage", raw_response=res)
        return msg

    def edit_message(
        self,
        text: str,
        chat_id: Optional[Union[int, str]] = None,
        message_id: Optional[int] = None,
        inline_message_id: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[Union[Dict[str, Any], InlineKeyboardMarkupBuilder, str]] = None,
        disable_web_page_preview: Optional[bool] = None,
    ) -> Message:
        """Edit text message or inline message via editMessageText."""
        payload: Dict[str, Any] = {"text": text}
        if inline_message_id:
            payload["inline_message_id"] = inline_message_id
        else:
            payload["chat_id"] = self._resolve_chat_id(chat_id)
            if not message_id:
                raise ValueError("message_id is required when inline_message_id is not specified.")
            payload["message_id"] = message_id

        if parse_mode:
            payload["parse_mode"] = parse_mode
        if disable_web_page_preview is not None:
            payload["disable_web_page_preview"] = disable_web_page_preview
        if reply_markup is not None:
            if isinstance(reply_markup, InlineKeyboardMarkupBuilder):
                payload["reply_markup"] = reply_markup.build()
            else:
                payload["reply_markup"] = reply_markup

        res = self.transport.post("editMessageText", data=payload)
        msg = Message.from_dict(res.get("result"))
        if not msg:
            raise TelegramError("Malformed response payload from editMessageText", raw_response=res)
        return msg

    def delete_message(
        self,
        message_id: int,
        chat_id: Optional[Union[int, str]] = None,
    ) -> bool:
        """Delete message via deleteMessage."""
        cid = self._resolve_chat_id(chat_id)
        payload = {"chat_id": cid, "message_id": message_id}
        res = self.transport.post("deleteMessage", data=payload)
        return bool(res.get("result", False))

    def forward_message(
        self,
        from_chat_id: Union[int, str],
        message_id: int,
        chat_id: Optional[Union[int, str]] = None,
        disable_notification: Optional[bool] = None,
    ) -> Message:
        """Forward message via forwardMessage."""
        cid = self._resolve_chat_id(chat_id)
        payload: Dict[str, Any] = {
            "chat_id": cid,
            "from_chat_id": from_chat_id,
            "message_id": message_id,
        }
        if disable_notification is not None:
            payload["disable_notification"] = disable_notification
        res = self.transport.post("forwardMessage", data=payload)
        msg = Message.from_dict(res.get("result"))
        if not msg:
            raise TelegramError("Malformed response payload from forwardMessage", raw_response=res)
        return msg

    def copy_message(
        self,
        from_chat_id: Union[int, str],
        message_id: int,
        chat_id: Optional[Union[int, str]] = None,
        caption: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[Union[Dict[str, Any], InlineKeyboardMarkupBuilder, str]] = None,
    ) -> int:
        """Copy message via copyMessage and return newly created message ID."""
        cid = self._resolve_chat_id(chat_id)
        payload: Dict[str, Any] = {
            "chat_id": cid,
            "from_chat_id": from_chat_id,
            "message_id": message_id,
        }
        if caption is not None:
            payload["caption"] = caption
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup is not None:
            if isinstance(reply_markup, InlineKeyboardMarkupBuilder):
                payload["reply_markup"] = reply_markup.build()
            else:
                payload["reply_markup"] = reply_markup

        res = self.transport.post("copyMessage", data=payload)
        result = res.get("result", {})
        return int(result.get("message_id", 0))

    # -------------------------------------------------------------------------
    # Media Transmission
    # -------------------------------------------------------------------------

    def send_document(
        self,
        document: Union[str, Path, bytes, Tuple[str, bytes]],
        chat_id: Optional[Union[int, str]] = None,
        caption: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[Union[Dict[str, Any], InlineKeyboardMarkupBuilder, str]] = None,
        disable_notification: Optional[bool] = None,
    ) -> Message:
        """Send generic file/document via sendDocument."""
        cid = self._resolve_chat_id(chat_id)
        data, files, opened_handles = self._prepare_media_payload("document", document)
        data["chat_id"] = cid
        if caption:
            data["caption"] = caption
        if parse_mode:
            data["parse_mode"] = parse_mode
        if disable_notification is not None:
            data["disable_notification"] = disable_notification
        if reply_markup is not None:
            if isinstance(reply_markup, InlineKeyboardMarkupBuilder):
                data["reply_markup"] = reply_markup.build()
            else:
                data["reply_markup"] = reply_markup

        try:
            res = self.transport.post("sendDocument", data=data, files=files or None)
            msg = Message.from_dict(res.get("result"))
            if not msg:
                raise TelegramError("Malformed response payload from sendDocument", raw_response=res)
            return msg
        finally:
            for handle in opened_handles:
                handle.close()

    def send_photo(
        self,
        photo: Union[str, Path, bytes, Tuple[str, bytes]],
        chat_id: Optional[Union[int, str]] = None,
        caption: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[Union[Dict[str, Any], InlineKeyboardMarkupBuilder, str]] = None,
        disable_notification: Optional[bool] = None,
    ) -> Message:
        """Send image via sendPhoto."""
        cid = self._resolve_chat_id(chat_id)
        data, files, opened_handles = self._prepare_media_payload("photo", photo)
        data["chat_id"] = cid
        if caption:
            data["caption"] = caption
        if parse_mode:
            data["parse_mode"] = parse_mode
        if disable_notification is not None:
            data["disable_notification"] = disable_notification
        if reply_markup is not None:
            if isinstance(reply_markup, InlineKeyboardMarkupBuilder):
                data["reply_markup"] = reply_markup.build()
            else:
                data["reply_markup"] = reply_markup

        try:
            res = self.transport.post("sendPhoto", data=data, files=files or None)
            msg = Message.from_dict(res.get("result"))
            if not msg:
                raise TelegramError("Malformed response payload from sendPhoto", raw_response=res)
            return msg
        finally:
            for handle in opened_handles:
                handle.close()

    def send_video(
        self,
        video: Union[str, Path, bytes, Tuple[str, bytes]],
        chat_id: Optional[Union[int, str]] = None,
        duration: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        caption: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[Union[Dict[str, Any], InlineKeyboardMarkupBuilder, str]] = None,
        disable_notification: Optional[bool] = None,
    ) -> Message:
        """Send video file via sendVideo."""
        cid = self._resolve_chat_id(chat_id)
        data, files, opened_handles = self._prepare_media_payload("video", video)
        data["chat_id"] = cid
        if duration is not None:
            data["duration"] = duration
        if width is not None:
            data["width"] = width
        if height is not None:
            data["height"] = height
        if caption:
            data["caption"] = caption
        if parse_mode:
            data["parse_mode"] = parse_mode
        if disable_notification is not None:
            data["disable_notification"] = disable_notification
        if reply_markup is not None:
            if isinstance(reply_markup, InlineKeyboardMarkupBuilder):
                data["reply_markup"] = reply_markup.build()
            else:
                data["reply_markup"] = reply_markup

        try:
            res = self.transport.post("sendVideo", data=data, files=files or None)
            msg = Message.from_dict(res.get("result"))
            if not msg:
                raise TelegramError("Malformed response payload from sendVideo", raw_response=res)
            return msg
        finally:
            for handle in opened_handles:
                handle.close()

    def send_audio(
        self,
        audio: Union[str, Path, bytes, Tuple[str, bytes]],
        chat_id: Optional[Union[int, str]] = None,
        caption: Optional[str] = None,
        duration: Optional[int] = None,
        performer: Optional[str] = None,
        title: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[Union[Dict[str, Any], InlineKeyboardMarkupBuilder, str]] = None,
    ) -> Message:
        """Send audio file via sendAudio."""
        cid = self._resolve_chat_id(chat_id)
        data, files, opened_handles = self._prepare_media_payload("audio", audio)
        data["chat_id"] = cid
        if caption:
            data["caption"] = caption
        if duration is not None:
            data["duration"] = duration
        if performer:
            data["performer"] = performer
        if title:
            data["title"] = title
        if parse_mode:
            data["parse_mode"] = parse_mode
        if reply_markup is not None:
            if isinstance(reply_markup, InlineKeyboardMarkupBuilder):
                data["reply_markup"] = reply_markup.build()
            else:
                data["reply_markup"] = reply_markup

        try:
            res = self.transport.post("sendAudio", data=data, files=files or None)
            msg = Message.from_dict(res.get("result"))
            if not msg:
                raise TelegramError("Malformed response payload from sendAudio", raw_response=res)
            return msg
        finally:
            for handle in opened_handles:
                handle.close()

    def send_animation(
        self,
        animation: Union[str, Path, bytes, Tuple[str, bytes]],
        chat_id: Optional[Union[int, str]] = None,
        duration: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        caption: Optional[str] = None,
        parse_mode: Optional[str] = None,
        reply_markup: Optional[Union[Dict[str, Any], InlineKeyboardMarkupBuilder, str]] = None,
    ) -> Message:
        """Send animation (GIF/H.264) via sendAnimation."""
        cid = self._resolve_chat_id(chat_id)
        data, files, opened_handles = self._prepare_media_payload("animation", animation)
        data["chat_id"] = cid
        if duration is not None:
            data["duration"] = duration
        if width is not None:
            data["width"] = width
        if height is not None:
            data["height"] = height
        if caption:
            data["caption"] = caption
        if parse_mode:
            data["parse_mode"] = parse_mode
        if reply_markup is not None:
            if isinstance(reply_markup, InlineKeyboardMarkupBuilder):
                data["reply_markup"] = reply_markup.build()
            else:
                data["reply_markup"] = reply_markup

        try:
            res = self.transport.post("sendAnimation", data=data, files=files or None)
            msg = Message.from_dict(res.get("result"))
            if not msg:
                raise TelegramError("Malformed response payload from sendAnimation", raw_response=res)
            return msg
        finally:
            for handle in opened_handles:
                handle.close()

    # -------------------------------------------------------------------------
    # Chat Information
    # -------------------------------------------------------------------------

    def get_chat(self, chat_id: Optional[Union[int, str]] = None) -> Chat:
        """Fetch up-to-date chat details via getChat."""
        cid = self._resolve_chat_id(chat_id)
        res = self.transport.get("getChat", params={"chat_id": cid})
        chat = Chat.from_dict(res.get("result"))
        if not chat:
            raise TelegramError("Malformed response payload from getChat", raw_response=res)
        return chat

    def get_chat_member(self, user_id: int, chat_id: Optional[Union[int, str]] = None) -> ChatMember:
        """Fetch chat member status via getChatMember."""
        cid = self._resolve_chat_id(chat_id)
        res = self.transport.get("getChatMember", params={"chat_id": cid, "user_id": user_id})
        member = ChatMember.from_dict(res.get("result"))
        if not member:
            raise TelegramError("Malformed response payload from getChatMember", raw_response=res)
        return member

    def get_chat_administrators(self, chat_id: Optional[Union[int, str]] = None) -> List[ChatMember]:
        """Fetch list of chat administrators via getChatAdministrators."""
        cid = self._resolve_chat_id(chat_id)
        res = self.transport.get("getChatAdministrators", params={"chat_id": cid})
        results = res.get("result") or []
        admins = [ChatMember.from_dict(item) for item in results]
        return [a for a in admins if a is not None]

    # -------------------------------------------------------------------------
    # Updates and Polling
    # -------------------------------------------------------------------------

    def get_updates(
        self,
        offset: Optional[int] = None,
        limit: int = 100,
        timeout: int = 20,
        allowed_updates: Optional[List[str]] = None,
    ) -> List[Update]:
        """Retrieve incoming updates via long polling using getUpdates."""
        params: Dict[str, Any] = {
            "limit": limit,
            "timeout": timeout,
        }
        if offset is not None:
            params["offset"] = offset
        if allowed_updates:
            params["allowed_updates"] = json.dumps(allowed_updates)

        # Allow extra time for HTTP read beyond Telegram long poll timeout
        http_timeout = float(timeout) + 15.0
        res = self.transport.get("getUpdates", params=params, timeout=http_timeout)
        results = res.get("result") or []
        return [Update.from_dict(item) for item in results]

    # -------------------------------------------------------------------------
    # Webhooks
    # -------------------------------------------------------------------------

    def set_webhook(
        self,
        url: str,
        certificate: Optional[Union[str, Path, bytes]] = None,
        ip_address: Optional[str] = None,
        max_connections: Optional[int] = None,
        allowed_updates: Optional[List[str]] = None,
        drop_pending_updates: Optional[bool] = None,
        secret_token: Optional[str] = None,
    ) -> bool:
        """Register webhook URL with Telegram via setWebhook."""
        data: Dict[str, Any] = {"url": url}
        files: Dict[str, Any] = {}
        opened_handles: List[Any] = []

        if ip_address:
            data["ip_address"] = ip_address
        if max_connections:
            data["max_connections"] = max_connections
        if allowed_updates:
            data["allowed_updates"] = json.dumps(allowed_updates)
        if drop_pending_updates is not None:
            data["drop_pending_updates"] = drop_pending_updates
        if secret_token:
            data["secret_token"] = secret_token

        if certificate is not None:
            if isinstance(certificate, (str, Path)) and Path(str(certificate)).is_file():
                h = open(certificate, "rb")
                opened_handles.append(h)
                files["certificate"] = ("cert.pem", h, "application/x-pem-file")
            elif isinstance(certificate, bytes):
                files["certificate"] = ("cert.pem", certificate, "application/x-pem-file")

        try:
            res = self.transport.post("setWebhook", data=data, files=files or None)
            return bool(res.get("result", False))
        finally:
            for handle in opened_handles:
                handle.close()

    def delete_webhook(self, drop_pending_updates: bool = False) -> bool:
        """Remove webhook integration via deleteWebhook."""
        payload = {"drop_pending_updates": drop_pending_updates}
        res = self.transport.post("deleteWebhook", data=payload)
        return bool(res.get("result", False))

    def get_webhook_info(self) -> WebhookInfo:
        """Fetch current webhook configuration and error status via getWebhookInfo."""
        res = self.transport.get("getWebhookInfo")
        info = WebhookInfo.from_dict(res.get("result"))
        if not info:
            raise TelegramError("Malformed response payload from getWebhookInfo", raw_response=res)
        return info

    # -------------------------------------------------------------------------
    # Callbacks
    # -------------------------------------------------------------------------

    def answer_callback_query(
        self,
        callback_query_id: str,
        text: Optional[str] = None,
        show_alert: bool = False,
        url: Optional[str] = None,
        cache_time: int = 0,
    ) -> bool:
        """Send response to an incoming callback query via answerCallbackQuery."""
        payload: Dict[str, Any] = {
            "callback_query_id": callback_query_id,
            "show_alert": show_alert,
            "cache_time": cache_time,
        }
        if text:
            payload["text"] = text
        if url:
            payload["url"] = url
        res = self.transport.post("answerCallbackQuery", data=payload)
        return bool(res.get("result", False))


# =============================================================================
# Router
# =============================================================================

HandlerFunc = Callable[..., Any]


class Router:
    """Decorator-driven update routing engine for commands, messages, and callbacks."""

    def __init__(self) -> None:
        self._command_handlers: Dict[str, HandlerFunc] = {}
        self._message_handlers: List[Tuple[Optional[Callable[[Message], bool]], HandlerFunc]] = []
        self._callback_handlers: List[Tuple[Optional[Callable[[CallbackQuery], bool]], HandlerFunc]] = []
        self._error_handlers: List[Callable[[Exception, Update, TelegramClient], None]] = []

    def command(self, cmd_name: str) -> Callable[[HandlerFunc], HandlerFunc]:
        """Decorator to register a handler for a specific bot command (e.g., /start, /help)."""
        clean_name = cmd_name.lstrip("/").strip().lower()

        def decorator(func: HandlerFunc) -> HandlerFunc:
            self._command_handlers[clean_name] = func
            return func

        return decorator

    def message(
        self,
        predicate: Optional[Callable[[Message], bool]] = None,
    ) -> Callable[[HandlerFunc], HandlerFunc]:
        """Decorator to register a generic message handler with optional filter predicate."""
        def decorator(func: HandlerFunc) -> HandlerFunc:
            self._message_handlers.append((predicate, func))
            return func

        return decorator

    def callback(
        self,
        filter_fn: Optional[Union[str, Callable[[CallbackQuery], bool]]] = None,
    ) -> Callable[[HandlerFunc], HandlerFunc]:
        """Decorator to register an inline button callback handler with optional string or predicate match."""
        def decorator(func: HandlerFunc) -> HandlerFunc:
            if isinstance(filter_fn, str):
                predicate = lambda q: bool(q.data == filter_fn)  # noqa: E731
            elif callable(filter_fn):
                predicate = filter_fn
            else:
                predicate = None
            self._callback_handlers.append((predicate, func))
            return func

        return decorator

    def error(self, func: Callable[[Exception, Update, TelegramClient], None]) -> Callable[..., Any]:
        """Register a custom error handler for unhandled dispatch exceptions."""
        self._error_handlers.append(func)
        return func

    def _invoke(self, func: HandlerFunc, update: Update, client: TelegramClient) -> None:
        """Inspect handler signature and invoke with supported arguments."""
        sig = inspect.signature(func)
        param_count = len(sig.parameters)
        if param_count == 1:
            func(update)
        else:
            func(update, client)

    def dispatch(self, update: Update, client: TelegramClient) -> bool:
        """Route an incoming Update instance to registered handlers. Returns True if handled."""
        try:
            # 1. Process Callback Queries
            if update.callback_query:
                cb = update.callback_query
                for predicate, handler in self._callback_handlers:
                    if predicate is None or predicate(cb):
                        logger.debug("Dispatching callback query %s to %s", cb.id, handler.__name__)
                        self._invoke(handler, update, client)
                        return True
                return False

            # 2. Process Messages
            msg = update.message or update.channel_post
            if msg and msg.text:
                text_clean = msg.text.strip()
                if text_clean.startswith("/"):
                    # Command parsing
                    command_part = text_clean.split()[0][1:]
                    # Strip bot mention (e.g., /start@MyBot -> start)
                    command_name = command_part.split("@")[0].lower()

                    if command_name in self._command_handlers:
                        handler = self._command_handlers[command_name]
                        logger.debug("Dispatching command /%s to %s", command_name, handler.__name__)
                        self._invoke(handler, update, client)
                        return True

            if msg:
                for predicate, handler in self._message_handlers:
                    if predicate is None or predicate(msg):
                        logger.debug("Dispatching message %s to %s", msg.message_id, handler.__name__)
                        self._invoke(handler, update, client)
                        return True

        except Exception as exc:
            logger.error("Exception encountered in handler dispatch: %s", exc, exc_info=True)
            if self._error_handlers:
                for eh in self._error_handlers:
                    eh(exc, update, client)
            else:
                raise exc

        return False


# =============================================================================
# Polling Engine
# =============================================================================


class PollingBot:
    """Long-polling update listener and dispatcher with graceful shutdown handling."""

    def __init__(
        self,
        client: TelegramClient,
        router: Router,
        poll_interval: float = 0.5,
        poll_timeout: int = 20,
    ) -> None:
        self.client: TelegramClient = client
        self.router: Router = router
        self.poll_interval: float = poll_interval
        self.poll_timeout: int = poll_timeout
        self.running: bool = False
        self._last_offset: Optional[int] = None

    def stop(self) -> None:
        """Signals the polling loop to shut down cleanly."""
        logger.info("Shutdown requested. Stopping polling loop...")
        self.running = False

    def _setup_signals(self) -> None:
        """Register signal handlers for SIGINT and SIGTERM."""
        def handle_signal(sig: int, frame: Optional[FrameType]) -> None:
            signame = signal.Signals(sig).name
            logger.info("Signal received: %s. Initiating graceful shutdown...", signame)
            self.stop()

        try:
            signal.signal(signal.SIGINT, handle_signal)
            signal.signal(signal.SIGTERM, handle_signal)
        except (ValueError, AttributeError):
            # In non-main threads or some environments, signal handling may be disallowed
            pass

    def run(self) -> None:
        """Start long-polling update loop until interrupted or stopped."""
        self._setup_signals()
        self.running = True

        logger.info("Starting Telegram long polling bot engine...")
        try:
            me = self.client.get_me()
            logger.info("Bot authenticated as @%s (id=%d)", me.username, me.id)
        except Exception as exc:
            logger.error("Failed to authenticate bot on startup: %s", exc)
            raise

        while self.running:
            try:
                updates = self.client.get_updates(
                    offset=self._last_offset,
                    timeout=self.poll_timeout,
                )

                for update in updates:
                    self._last_offset = update.update_id + 1
                    try:
                        self.router.dispatch(update, self.client)
                    except Exception as err:
                        logger.error(
                            "Unhandled exception while processing update %d: %s",
                            update.update_id,
                            err,
                            exc_info=True,
                        )

            except TelegramNetworkError as net_err:
                logger.warning("Network issue during poll: %s. Reconnecting in 3s...", net_err)
                time.sleep(3.0)
            except TelegramRateLimitError as rate_err:
                logger.warning("Polling rate limited: backoff for %d seconds", rate_err.retry_after)
                time.sleep(rate_err.retry_after)
            except Exception as exc:
                logger.error("Unexpected error in poll loop: %s", exc, exc_info=True)
                time.sleep(2.0)

            if self.poll_interval > 0:
                time.sleep(self.poll_interval)

        logger.info("Polling loop ended cleanly.")


# =============================================================================
# Webhook Support
# =============================================================================


class WebhookProcessor:
    """
    Framework-agnostic processor for raw incoming Telegram Webhook payloads.
    Deserializes JSON payloads into typed Update objects and dispatches them through a Router.

    Integration Examples:

    ---------------------------------------------------------------------------
    Flask Integration Example:
    ---------------------------------------------------------------------------
    ```python
    from flask import Flask, request, jsonify

    app = Flask(__name__)
    client = TelegramClient()
    router = Router()
    processor = WebhookProcessor(client, router)

    @app.route("/telegram-webhook", methods=["POST"])
    def telegram_webhook():
        secret_header = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        payload = request.get_data(as_text=True)
        success = processor.process_raw_payload(payload, secret_header=secret_header)
        return jsonify({"status": "ok" if success else "ignored"}), 200
    ```

    ---------------------------------------------------------------------------
    FastAPI Integration Example:
    ---------------------------------------------------------------------------
    ```python
    from fastapi import FastAPI, Request, Header, HTTPException, status

    app = FastAPI()
    client = TelegramClient()
    router = Router()
    processor = WebhookProcessor(client, router)

    @app.post("/telegram-webhook")
    async def telegram_webhook(
        request: Request,
        x_telegram_bot_api_secret_token: Optional[str] = Header(None)
    ):
        body_bytes = await request.body()
        payload = body_bytes.decode("utf-8")
        handled = processor.process_raw_payload(
            payload,
            secret_header=x_telegram_bot_api_secret_token
        )
        return {"ok": True, "handled": handled}
    ```
    """

    def __init__(
        self,
        client: TelegramClient,
        router: Router,
        secret_token: Optional[str] = None,
    ) -> None:
        self.client: TelegramClient = client
        self.router: Router = router
        self.secret_token: Optional[str] = secret_token

    def verify_secret(self, secret_header: Optional[str]) -> bool:
        """Validate optional secret header for webhook authentication."""
        if not self.secret_token:
            return True
        return self.secret_token == secret_header

    def process_raw_payload(
        self,
        payload: Union[str, bytes, Dict[str, Any]],
        secret_header: Optional[str] = None,
    ) -> bool:
        """Parse raw string/dict payload and route to handlers. Returns True if successfully handled."""
        if not self.verify_secret(secret_header):
            logger.warning("Rejecting webhook request: Invalid secret token.")
            return False

        try:
            if isinstance(payload, (str, bytes)):
                data = json.loads(payload)
            elif isinstance(payload, dict):
                data = payload
            else:
                raise ValueError(f"Unsupported payload type: {type(payload)}")

            update = Update.from_dict(data)
            return self.router.dispatch(update, self.client)

        except Exception as exc:
            logger.error("Failed to process webhook payload: %s", exc, exc_info=True)
            return False


# =============================================================================
# Notification Compatibility Layer
# =============================================================================


class Notifier:
    """
    Backward-compatible drop-in replacement for the legacy notification system.
    Supports:
        Notifier.send("message", attachments=["file.pdf"])
    """

    _client: Optional[TelegramClient] = None

    @classmethod
    def get_client(cls) -> TelegramClient:
        """Lazy initializer for shared singleton TelegramClient instance."""
        if cls._client is None:
            cls._client = TelegramClient()
        return cls._client

    @classmethod
    def set_client(cls, client: TelegramClient) -> None:
        """Explicitly override the underlying TelegramClient instance."""
        cls._client = client

    @classmethod
    def send(
        cls,
        message: str,
        attachments: Optional[Sequence[Union[str, Path, bytes, Tuple[str, bytes]]]] = None,
        chat_id: Optional[Union[int, str]] = None,
        parse_mode: Optional[str] = None,
    ) -> Message:
        """
        Send a notification message and optional attachments while preserving backwards compatibility.
        """
        client = cls.get_client()
        target_chat_id = chat_id if chat_id is not None else client.default_chat_id
        if not target_chat_id:
            raise ValueError(
                "No chat_id provided and TELEGRAM_CHAT_ID is not configured in environment."
            )

        sent_msg = client.send_message(
            text=message,
            chat_id=target_chat_id,
            parse_mode=parse_mode,
        )

        if attachments:
            for item in attachments:
                if isinstance(item, (str, Path)):
                    item_path = Path(str(item))
                    filename = item_path.name.lower()
                    if filename.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
                        client.send_photo(photo=item, chat_id=target_chat_id)
                    else:
                        client.send_document(document=item, chat_id=target_chat_id)
                elif isinstance(item, tuple):
                    # Tuple of (filename, bytes)
                    fname = item[0].lower()
                    if fname.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
                        client.send_photo(photo=item, chat_id=target_chat_id)
                    else:
                        client.send_document(document=item, chat_id=target_chat_id)
                elif isinstance(item, bytes):
                    client.send_document(document=item, chat_id=target_chat_id)

        return sent_msg


# =============================================================================
# Unit Tests
# =============================================================================


class TestTelegramBotSuite(unittest.TestCase):
    """Self-contained test suite verifying serialization, exceptions, router, and masking."""

    def test_sensitive_token_filter(self) -> None:
        """Ensure token masking correctly redacts bot tokens in logs."""
        raw = "Connecting to bot123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ_1234567/sendMessage"
        masked = SensitiveTokenFilter.mask_token(raw)
        self.assertNotIn("ABCdefGhIJKlmNoPQRsTUVwxyZ_1234567", masked)
        self.assertIn("123456789:ABC...567", masked)

    def test_dataclass_deserialization(self) -> None:
        """Ensure typed dataclasses accurately parse nested Telegram dictionary payloads."""
        payload = {
            "update_id": 9999,
            "message": {
                "message_id": 42,
                "date": 1600000000,
                "chat": {
                    "id": 123456,
                    "type": "supergroup",
                    "title": "Developers Lounge",
                },
                "from": {
                    "id": 7890,
                    "is_bot": False,
                    "first_name": "Ada",
                    "username": "adalovelace",
                },
                "text": "/start",
                "entities": [
                    {"type": "bot_command", "offset": 0, "length": 6}
                ],
            },
        }

        update = Update.from_dict(payload)
        self.assertEqual(update.update_id, 9999)
        self.assertIsNotNone(update.message)
        assert update.message is not None
        self.assertEqual(update.message.message_id, 42)
        self.assertEqual(update.message.chat.title, "Developers Lounge")
        self.assertIsNotNone(update.message.from_user)
        assert update.message.from_user is not None
        self.assertEqual(update.message.from_user.username, "adalovelace")
        self.assertEqual(len(update.message.entities), 1)
        self.assertEqual(update.message.entities[0].type, "bot_command")

    def test_router_dispatch_command(self) -> None:
        """Test command routing and execution."""
        router = Router()
        executed = []

        @router.command("ping")
        def handle_ping(upd: Update, cli: TelegramClient) -> None:
            executed.append("pong")

        dummy_client = TelegramClient(bot_token="123456:dummy_test_token_string_example1234")
        payload = {
            "update_id": 100,
            "message": {
                "message_id": 1,
                "date": 1600000000,
                "chat": {"id": 1000, "type": "private"},
                "text": "/ping@test_bot",
            },
        }
        update = Update.from_dict(payload)
        handled = router.dispatch(update, dummy_client)
        self.assertTrue(handled)
        self.assertEqual(executed, ["pong"])

    def test_router_dispatch_callback(self) -> None:
        """Test inline keyboard callback query routing."""
        router = Router()
        executed = []

        @router.callback("btn_ok")
        def handle_callback(upd: Update, cli: TelegramClient) -> None:
            executed.append("callback_handled")

        dummy_client = TelegramClient(bot_token="123456:dummy_test_token_string_example1234")
        payload = {
            "update_id": 101,
            "callback_query": {
                "id": "query_999",
                "from": {"id": 200, "is_bot": False, "first_name": "Bob"},
                "chat_instance": "inst_1",
                "data": "btn_ok",
            },
        }
        update = Update.from_dict(payload)
        handled = router.dispatch(update, dummy_client)
        self.assertTrue(handled)
        self.assertEqual(executed, ["callback_handled"])

    def test_inline_keyboard_builder(self) -> None:
        """Verify inline keyboard builder JSON structure."""
        builder = (
            InlineKeyboardMarkupBuilder()
            .row(
                InlineKeyboardButtonBuilder.callback("Accept", "action_accept"),
                InlineKeyboardButtonBuilder.callback("Decline", "action_decline"),
            )
            .add_button("Documentation", url="https://core.telegram.org/bots/api")
        )

        res = builder.build()
        self.assertIn("inline_keyboard", res)
        self.assertEqual(len(res["inline_keyboard"]), 2)
        self.assertEqual(res["inline_keyboard"][0][0]["text"], "Accept")
        self.assertEqual(res["inline_keyboard"][0][0]["callback_data"], "action_accept")
        self.assertEqual(res["inline_keyboard"][1][0]["url"], "https://core.telegram.org/bots/api")

    def test_notifier_interface(self) -> None:
        """Ensure Notifier delegates correctly to client."""
        dummy_client = TelegramClient(bot_token="123456:dummy_test_token_string_example1234", default_chat_id="12345")
        # Mock send_message on instance
        mock_msg = Message(message_id=99, date=1000, chat=Chat(id=12345, type="private"))
        dummy_client.send_message = lambda **kwargs: mock_msg  # type: ignore

        Notifier.set_client(dummy_client)
        msg = Notifier.send("Automated system alert")
        self.assertEqual(msg.message_id, 99)


# =============================================================================
# Command-Line Interface (Test & Operational Mode)
# =============================================================================


def build_cli_parser() -> argparse.ArgumentParser:
    """Build and configure the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="telegram_bot.py",
        description="Production Telegram Bot API Client & Polling Engine",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # Command: me
    subparsers.add_parser("me", help="Display authenticated bot details")

    # Command: send
    send_parser = subparsers.add_parser("send", help="Send a message or media notification")
    send_parser.add_argument("message", type=str, help="Text message content")
    send_parser.add_argument("--chat-id", type=str, default=None, help="Target Chat ID")
    send_parser.add_argument("--parse-mode", type=str, choices=["Markdown", "MarkdownV2", "HTML"], default=None)
    send_parser.add_argument("--attachment", "-a", action="append", help="Attachment file path(s)")

    # Command: poll
    poll_parser = subparsers.add_parser("poll", help="Start long polling bot engine")
    poll_parser.add_argument("--interval", type=float, default=0.5, help="Sleep interval between polls")
    poll_parser.add_argument("--timeout", type=int, default=20, help="Telegram long poll timeout")

    # Command: webhook-info
    subparsers.add_parser("webhook-info", help="Get current webhook diagnostic information")

    # Command: set-webhook
    set_wh_parser = subparsers.add_parser("set-webhook", help="Register a webhook URL")
    set_wh_parser.add_argument("url", type=str, help="HTTPS Webhook URL")
    set_wh_parser.add_argument("--drop-pending", action="store_true", help="Drop pending updates")

    # Command: delete-webhook
    del_wh_parser = subparsers.add_parser("delete-webhook", help="Delete active webhook")
    del_wh_parser.add_argument("--drop-pending", action="store_true", help="Drop pending updates")

    # Command: test
    subparsers.add_parser("test", help="Run internal unit tests")

    return parser


def main() -> None:
    """CLI execution entrypoint."""
    parser = build_cli_parser()
    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    if args.command == "test":
        suite = unittest.TestLoader().loadTestsFromTestCase(TestTelegramBotSuite)
        runner = unittest.TextTestRunner(verbosity=2)
        result = runner.run(suite)
        sys.exit(0 if result.wasSuccessful() else 1)

    try:
        config = Config.from_env()
        logger.setLevel(getattr(logging, config.log_level, logging.INFO))
    except Exception as exc:
        print(f"Configuration Error: {exc}", file=sys.stderr)
        sys.exit(1)

    client = TelegramClient(
        bot_token=config.bot_token,
        timeout=config.timeout,
        default_chat_id=config.default_chat_id,
    )

    try:
        if args.command == "me":
            user = client.get_me()
            print(f"Bot Identity: ID={user.id}, Username=@{user.username}, Name={user.first_name}")

        elif args.command == "send":
            msg = Notifier.send(
                message=args.message,
                attachments=args.attachment,
                chat_id=args.chat_id,
                parse_mode=args.parse_mode,
            )
            print(f"Message delivered successfully. ID: {msg.message_id}")

        elif args.command == "webhook-info":
            info = client.get_webhook_info()
            print("Webhook Info:")
            print(f"  URL: {info.url or '[None]'}")
            print(f"  Custom Cert: {info.has_custom_certificate}")
            print(f"  Pending Updates: {info.pending_update_count}")
            print(f"  Max Connections: {info.max_connections}")
            print(f"  Last Error: {info.last_error_message or '[None]'}")

        elif args.command == "set-webhook":
            success = client.set_webhook(
                url=args.url,
                drop_pending_updates=args.drop_pending,
            )
            print(f"Webhook registration result: {success}")

        elif args.command == "delete-webhook":
            success = client.delete_webhook(drop_pending_updates=args.drop_pending)
            print(f"Webhook deletion result: {success}")

        elif args.command == "poll":
            router = Router()

            @router.command("start")
            def on_start(update: Update, bot_client: TelegramClient) -> None:
                if update.message:
                    bot_client.send_message(
                        chat_id=update.message.chat.id,
                        text="Welcome! Bot is fully operational.",
                    )

            @router.command("ping")
            def on_ping(update: Update, bot_client: TelegramClient) -> None:
                if update.message:
                    keyboard = (
                        InlineKeyboardMarkupBuilder()
                        .row(
                            InlineKeyboardButtonBuilder.callback("Pong", "action_pong"),
                            InlineKeyboardButtonBuilder.url("Docs", "https://core.telegram.org"),
                        )
                    )
                    bot_client.send_message(
                        chat_id=update.message.chat.id,
                        text="Pong! Select an option:",
                        reply_markup=keyboard,
                    )

            @router.callback()
            def on_callback(update: Update, bot_client: TelegramClient) -> None:
                if update.callback_query:
                    bot_client.answer_callback_query(
                        callback_query_id=update.callback_query.id,
                        text=f"Received: {update.callback_query.data}",
                    )

            @router.message()
            def on_any_message(update: Update, bot_client: TelegramClient) -> None:
                if update.message and update.message.text:
                    logger.info("Received message from chat %d: %s", update.message.chat.id, update.message.text)

            engine = PollingBot(
                client=client,
                router=router,
                poll_interval=args.interval,
                poll_timeout=args.timeout,
            )
            engine.run()

    except Exception as exc:
        logger.error("Command '%s' failed: %s", args.command, exc, exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
