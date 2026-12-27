
import os
import re
import html
import json
import time
import sqlite3
import logging
import requests

from urllib.parse import urlparse

# =========================
# CONFIGURATION
# =========================

TOKEN = os.getenv("BOT_TOKEN", "")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))

API = f"https://api.telegram.org/bot{TOKEN}/"
DB = "offers.db"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

if not TOKEN or not OWNER_ID:
    raise RuntimeError("Укажи BOT_TOKEN и OWNER_ID")

# =========================
# DATABASE
# =========================

db = sqlite3.connect(DB, check_same_thread=False)
db.row_factory = sqlite3.Row

db.execute("""
CREATE TABLE IF NOT EXISTS states (
    connection_id TEXT,
    chat_id INTEGER,
    stage TEXT,
    amount INTEGER,
    username TEXT,
    PRIMARY KEY(connection_id, chat_id)
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    connection_id TEXT,
    chat_id INTEGER,
    amount INTEGER,
    username TEXT,
    nft_url TEXT,
    image_url TEXT,
    photo_file_id TEXT,
    status TEXT DEFAULT 'pending'
)
""")

db.commit()


def execute(sql, params=()):
    cur = db.execute(sql, params)
    db.commit()
    return cur


# =========================
# TELEGRAM API
# =========================

def api(method, data=None):
    response = requests.post(
        API + method,
        json=data or {},
        timeout=40
    )

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))

    return result["result"]


def send_text(chat_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "text": text,
        "link_preview_options": {"is_disabled": False}
    }

    if keyboard:
        data["reply_markup"] = keyboard

    return api("sendMessage", data)


def send_business_text(connection_id, chat_id, text, keyboard=None):
    data = {
        "business_connection_id": connection_id,
        "chat_id": chat_id,
        "text": text,
        "link_preview_options": {"is_disabled": False}
    }

    if keyboard:
        data["reply_markup"] = keyboard

    return api("sendMessage", data)


def send_photo(chat_id, photo, caption, keyboard=None,
               connection_id=None):
    data = {
        "chat_id": chat_id,
        "photo": photo,
        "caption": caption
    }

    if connection_id:
        data["business_connection_id"] = connection_id

    if keyboard:
        data["reply_markup"] = keyboard

    return api("sendPhoto", data)


# =========================
# NFT LINK
# =========================

def validate_nft_url(value):
    value = value.strip()

    if not value.startswith(("https://", "http://")):
        value = "https://" + value

    parsed = urlparse(value)

    if parsed.hostname not in ("t.me", "www.t.me"):
        return None

    parts = parsed.path.strip("/").split("/")

    if len(parts) != 2 or parts[0] != "nft":
        return None

    return f"https://t.me/nft/{parts[1]}"


def get_nft_image(url):
    try:
        response = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15
        )

        response.raise_for_status()
        page = response.text

        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)'
        ]

        for pattern in patterns:
            match = re.search(pattern, page, re.I)

            if match:
                image_url = html.unescape(match.group(1))

                if image_url.startswith("https://"):
                    return image_url

    except Exception as error:
        logging.warning("NFT image unavailable: %s", error)

    return None


# =========================
# OFFER TEXT
# =========================

def offer_caption(username, amount, nft_url):
    return (
        f"@{username} предлагает вам {amount} ⭐\n\n"
        f"Это предложение, а не платёж: "
        f"Stars не списаны и не зарезервированы.\n\n"
        f"NFT:\n{nft_url}"
    )


def recipient_keyboard(offer_id, nft_url):
    return {
        "inline_keyboard": [
            [
                {
                    "text": "Принять",
                    "url": nft_url
                },
                {
                    "text": "Отклонить",
                    "callback_data": f"reject:{offer_id}"
                }
            ]
        ]
    }


# =========================
# START / OWNER
# =========================

def handle_private_message(message):
    chat_id = message["chat"]["id"]
    user_id = message["from"]["id"]
    text = (message.get("text") or "").strip()

    if user_id != OWNER_ID:
        return

    if text == "/start":
        send_text(
            chat_id,
            "NFT Offer Bot запущен.\n"
            "Открой Business-чат и введи /new."
        )

    elif text == "/id":
        send_text(chat_id, f"Твой Telegram ID: {user_id}")


# =========================
# BUSINESS COMMANDS
# =========================

def handle_business_message(message):
    connection_id = message.get("business_connection_id")

    if not connection_id:
        return

    sender = message.get("from", {})
    sender_id = sender.get("id")

    # Обрабатываем только сообщения владельца аккаунта.
    if sender_id != OWNER_ID:
        return

    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()

    username = sender.get("username") or sender.get("first_name", "user")

    state = db.execute(
        """
        SELECT * FROM states
        WHERE connection_id=? AND chat_id=?
        """,
        (connection_id, chat_id)
    ).fetchone()

    # Start new offer
    if text == "/new":
        execute(
            """
            INSERT OR REPLACE INTO states
            (connection_id, chat_id, stage, amount, username)
            VALUES (?, ?, 'amount', NULL, ?)
            """,
            (connection_id, chat_id, username)
        )

        send_business_text(
            connection_id,
            chat_id,
            "Введите количество Stars для предложения:"
        )
        return

    if not state:
        return

    # Amount input
    if state["stage"] == "amount":
        if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
            send_business_text(
                connection_id,
                chat_id,
                "Введите целое положительное количество Stars."
            )
            return

        amount = int(text)

        execute(
            """
            UPDATE states
            SET stage='nft', amount=?
            WHERE connection_id=? AND chat_id=?
            """,
            (amount, connection_id, chat_id)
        )

        send_business_text(
            connection_id,
            chat_id,
            "Теперь отправьте ссылку на NFT:\n"
            "https://t.me/nft/Название-123"
        )
        return

    # NFT input
    if state["stage"] == "nft":
        nft_url = validate_nft_url(text)

        if not nft_url:
            send_business_text(
                connection_id,
                chat_id,
                "Некорректная ссылка.\n"
                "Нужна ссылка формата https://t.me/nft/..."
            )
            return

        image_url = get_nft_image(nft_url)

        cur = execute(
            """
            INSERT INTO offers
            (connection_id, chat_id, amount, username,
             nft_url, image_url, status)
            VALUES (?, ?, ?, ?, ?, ?, 'pending')
            """,
            (
                connection_id,
                chat_id,
                state["amount"],
                state["username"],
                nft_url,
                image_url
            )
        )

        offer_id = cur.lastrowid

        execute(
            """
            DELETE FROM states
            WHERE connection_id=? AND chat_id=?
            """,
            (connection_id, chat_id)
        )

        create_preview(offer_id)

# =========================
# PREVIEW FOR OWNER
# =========================

def create_preview(offer_id):
    offer = db.execute(
        "SELECT * FROM offers WHERE id=?",
        (offer_id,)
    ).fetchone()

    if not offer:
        return

    caption = (
        "ПРЕДПРОСМОТР ОФФЕРА\n\n"
        + offer_caption(
            offer["username"],
            offer["amount"],
            offer["nft_url"]
        )
        + "\n\nПока не отправлено собеседнику."
    )

    keyboard = {
        "inline_keyboard": [
            [
                {
                    "text": "Подтвердить отправку",
                    "callback_data": f"confirm:{offer_id}"
                }
            ],
            [
                {
                    "text": "Отменить",
                    "callback_data": f"cancel:{offer_id}"
                }
            ]
        ]
    }

    if offer["image_url"]:
        try:
            result = send_photo(
                OWNER_ID,
                offer["image_url"],
                caption,
                keyboard
            )

            photos = result.get("photo", [])

            if photos:
                photo_id = photos[-1]["file_id"]

                execute(
                    "UPDATE offers SET photo_file_id=? WHERE id=?",
                    (photo_id, offer_id)
                )

            return

        except Exception as error:
            logging.warning("Preview photo failed: %s", error)

    send_text(OWNER_ID, caption, keyboard)


# =========================
# CALLBACKS
# =========================

def answer_callback(callback_id, text):
    try:
        api("answerCallbackQuery", {
            "callback_query_id": callback_id,
            "text": text
        })
    except Exception as error:
        logging.warning("Callback error: %s", error)


def handle_callback(callback):
    data = callback.get("data", "")
    user_id = callback["from"]["id"]
    callback_id = callback["id"]

    # Owner confirmation
    if data.startswith("confirm:") or data.startswith("cancel:"):
        if user_id != OWNER_ID:
            answer_callback(callback_id, "Нет доступа.")
            return

        action, raw_id = data.split(":", 1)
        offer_id = int(raw_id)

        offer = db.execute(
            "SELECT * FROM offers WHERE id=?",
            (offer_id,)
        ).fetchone()

        if not offer or offer["status"] != "pending":
            answer_callback(callback_id, "Оффер уже обработан.")
            return

        if action == "cancel":
            execute(
                "UPDATE offers SET status='cancelled' WHERE id=?",
                (offer_id,)
            )

            answer_callback(callback_id, "Оффер отменён.")

            try:
                send_text(OWNER_ID, "Создание оффера отменено.")
            except Exception:
                pass

            return

        # Confirm and send
        caption = offer_caption(
            offer["username"],
            offer["amount"],
            offer["nft_url"]
        )

        keyboard = recipient_keyboard(
            offer_id,
            offer["nft_url"]
        )

        try:
            if offer["photo_file_id"]:
                try:
                    send_photo(
                        offer["chat_id"],
                        offer["photo_file_id"],
                        caption,
                        keyboard,
                        offer["connection_id"]
                    )
                except Exception:
                    send_business_text(
                        offer["connection_id"],
                        offer["chat_id"],
                        caption,
                        keyboard
                    )
            else:
                send_business_text(
                    offer["connection_id"],
                    offer["chat_id"],
                    caption,
                    keyboard
                )

            execute(
                "UPDATE offers SET status='sent' WHERE id=?",
                (offer_id,)
            )

            answer_callback(callback_id, "Оффер отправлен.")

            send_text(
                OWNER_ID,
                f"Оффер #{offer_id} отправлен собеседнику."
            )

        except Exception as error:
            logging.exception("Offer sending failed")
            answer_callback(callback_id, "Ошибка отправки.")
            send_text(
                OWNER_ID,
                f"Не удалось отправить оффер:\n{error}"
            )

        return

    # Recipient rejection
    if data.startswith("reject:"):
        offer_id = int(data.split(":", 1)[1])

        offer = db.execute(
            "SELECT * FROM offers WHERE id=?",
            (offer_id,)
        ).fetchone()

        if not offer or offer["status"] != "sent":
            answer_callback(callback_id, "Предложение недоступно.")
            return

        callback_message = callback.get("message", {})

        if callback_message.get("chat", {}).get("id") != offer["chat_id"]:
            answer_callback(callback_id, "Неверный чат.")
            return

        rejection = (
            f"Вы отказались от предложения на "
            f"{offer['amount']} Stars. Удачной жизни!"
        )

        try:
            send_business_text(
                offer["connection_id"],
                offer["chat_id"],
                rejection
            )

            execute(
                "UPDATE offers SET status='rejected' WHERE id=?",
                (offer_id,)
            )

            answer_callback(callback_id, "Предложение отклонено.")

        except Exception as error:
            logging.exception("Rejection failed")
            answer_callback(callback_id, "Не удалось обработать отказ.")

# =========================
# POLLING
# =========================

def main():
    logging.info("NFT Offer Bot started")

    offset = None

    while True:
        try:
            params = {
                "timeout": 30,
                "allowed_updates": [
                    "message",
                    "business_message",
                    "business_connection",
                    "callback_query"
                ]
            }

            if offset is not None:
                params["offset"] = offset

            response = requests.get(
                API + "getUpdates",
                params=params,
                timeout=40
            ).json()

            if not response.get("ok"):
                logging.error("Polling error: %s", response)
                time.sleep(3)
                continue

            for update in response["result"]:
                offset = update["update_id"] + 1

                try:
                    if "message" in update:
                        handle_private_message(update["message"])

                    elif "business_message" in update:
                        handle_business_message(
                            update["business_message"]
                        )

                    elif "callback_query" in update:
                        handle_callback(update["callback_query"])

                except Exception:
                    logging.exception("Update processing error")

        except KeyboardInterrupt:
            logging.info("Bot stopped")
            break

        except Exception:
            logging.exception("Polling exception")
            time.sleep(3)


if __name__ == "__main__":
    main()
