
import os
import re
import time
import sqlite3
import logging
import requests

# =====================================
# CONFIG
# =====================================

TOKEN = os.getenv("9218235320:AAG8tMxC5F7KvvKCaBqJsmcckoBTObkfWOQ", "").strip()

if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN")

API = f"https://api.telegram.org/bot{9218235320:AAG8tMxC5F7KvvKCaBqJsmcckoBTObkfWOQ}/"
DB_FILE = "offers.db"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

# =====================================
# DATABASE
# =====================================

db = sqlite3.connect(DB_FILE, check_same_thread=False)
db.row_factory = sqlite3.Row

db.executescript("""
CREATE TABLE IF NOT EXISTS connections (
    connection_id TEXT PRIMARY KEY,
    owner_id INTEGER NOT NULL,
    owner_chat_id INTEGER NOT NULL,
    username TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    can_reply INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS states (
    connection_id TEXT NOT NULL,
    chat_id INTEGER NOT NULL,
    stage TEXT NOT NULL,
    amount INTEGER,
    PRIMARY KEY(connection_id, chat_id)
);

CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    connection_id TEXT NOT NULL,
    owner_id INTEGER NOT NULL,
    owner_chat_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    username TEXT NOT NULL,
    amount INTEGER NOT NULL,
    nft_url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
);
""")
db.commit()


def query(sql, params=()):
    result = db.execute(sql, params)
    db.commit()
    return result


# =====================================
# TELEGRAM API
# =====================================

def tg(method, data=None):
    response = requests.post(
        API + method,
        json=data or {},
        timeout=45
    )

    try:
        result = response.json()
    except Exception:
        raise RuntimeError("Telegram вернул некорректный ответ")

    if not result.get("ok"):
        raise RuntimeError(
            result.get("description", "Telegram API error")
        )

    return result["result"]


def bot_message(chat_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "text": text,
        "link_preview_options": {
            "is_disabled": False
        }
    }

    if keyboard:
        data["reply_markup"] = keyboard

    return tg("sendMessage", data)


def business_message(connection_id, chat_id, text, keyboard=None):
    data = {
        "business_connection_id": connection_id,
        "chat_id": chat_id,
        "text": text,
        "link_preview_options": {
            "is_disabled": False
        }
    }

    if keyboard:
        data["reply_markup"] = keyboard

    return tg("sendMessage", data)


def edit_bot_message(chat_id, message_id, text):
    return tg("editMessageText", {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text
    })


def callback_answer(callback_id, text):
    return tg("answerCallbackQuery", {
        "callback_query_id": callback_id,
        "text": text
    })


# =====================================
# NFT LINK VALIDATION
# =====================================

def validate_nft_link(value):
    value = value.strip()

    if not value.startswith("https://"):
        return None

    match = re.fullmatch(
        r"https://t\.me/nft/([A-Za-z0-9_-]+)",
        value
    )

    if not match:
        return None

    return value


# =====================================
# CONNECTION MANAGEMENT
# =====================================

def save_connection(connection):
    connection_id = connection["id"]
    owner = connection["user"]

    owner_id = owner["id"]
    owner_chat_id = connection["user_chat_id"]
    username = owner.get("username") or owner.get("first_name") or "user"

    rights = connection.get("rights") or {}
    can_reply = bool(rights.get("can_reply", False))
    enabled = bool(connection.get("is_enabled", False))

    query("""
        INSERT OR REPLACE INTO connections
        (connection_id, owner_id, owner_chat_id,
         username, enabled, can_reply)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        connection_id,
        owner_id,
        owner_chat_id,
        username,
        int(enabled),
        int(can_reply)
    ))

    logging.info(
        "Business connection updated: %s enabled=%s can_reply=%s",
        connection_id,
        enabled,
        can_reply
    )


def get_connection(connection_id):
    return db.execute("""
        SELECT * FROM connections
        WHERE connection_id=?
    """, (connection_id,)).fetchone()


# =====================================
# OFFER TEXT
# =====================================

def make_offer_text(username, amount, nft_url):
    return (
        f"@{username} предлагает вам {amount} ⭐\n\n"
        "Указанное количество Stars является условием "
        "предложения. Stars не списаны и не зарезервированы.\n\n"
        f"NFT:\n{nft_url}"
    )


def recipient_keyboard(nft_url, offer_id):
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


def owner_keyboard(offer_id):
    return {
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


# =====================================
# START COMMAND
# =====================================

def handle_private_message(message):
    text = (message.get("text") or "").strip()
    chat_id = message["chat"]["id"]

    if text == "/start":
        bot_message(
            chat_id,
            "NFT Offer Bot активен.\n\n"
            "Подключи меня через Telegram Business "
            "и используй /new непосредственно в нужном чате."
        )


# =====================================
# BUSINESS MESSAGE HANDLER
# =====================================

def handle_business_message(message):
    connection_id = message.get("business_connection_id")

    if not connection_id:
        return

    connection = get_connection(connection_id)

    if not connection or not connection["enabled"]:
        return

    # Только владелец подключённого Business-аккаунта
    sender = message.get("from", {})

    if sender.get("id") != connection["owner_id"]:
        return

    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()

    username = connection["username"] or "user"

    state = db.execute("""
        SELECT * FROM states
        WHERE connection_id=? AND chat_id=?
    """, (connection_id, chat_id)).fetchone()

    # Start creation
    if text == "/new":
        query("""
            INSERT OR REPLACE INTO states
            (connection_id, chat_id, stage, amount)
            VALUES (?, ?, 'amount', NULL)
        """, (connection_id, chat_id))

        business_message(
            connection_id,
            chat_id,
            "Введите количество Stars для предложения:"
        )
        return

    if not state:
        return

    # Amount
    if state["stage"] == "amount":
        if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
            business_message(
                connection_id,
                chat_id,
                "Введите целое положительное количество Stars."
            )
            return

        amount = int(text)

        query("""
            UPDATE states
            SET stage='nft', amount=?
            WHERE connection_id=? AND chat_id=?
        """, (amount, connection_id, chat_id))

        business_message(
            connection_id,
            chat_id,
            "Теперь отправьте ссылку на NFT:\n"
            "https://t.me/nft/Название-123"
        )
        return

    # NFT link
    if state["stage"] == "nft":
        nft_url = validate_nft_link(text)

        if not nft_url:
            business_message(
                connection_id,
                chat_id,
                "Ссылка не распознана.\n"
                "Нужен формат https://t.me/nft/..."
            )
            return

        cur = query("""
            INSERT INTO offers (
                connection_id,
                owner_id,
                owner_chat_id,
                chat_id,
                username,
                amount,
                nft_url,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
        """, (
            connection_id,
            connection["owner_id"],
            connection["owner_chat_id"],
            chat_id,
            username,
            state["amount"],
            nft_url
        ))

        offer_id = cur.lastrowid

        query("""
            DELETE FROM states
            WHERE connection_id=? AND chat_id=?
        """, (connection_id, chat_id))

        send_preview(offer_id)


# =====================================
# OWNER PREVIEW
# =====================================

def send_preview(offer_id):
    offer = db.execute("""
        SELECT * FROM offers WHERE id=?
    """, (offer_id,)).fetchone()

    if not offer:
        return

    text = (
        "ПРЕДПРОСМОТР ПРЕДЛОЖЕНИЯ\n\n"
        + make_offer_text(
            offer["username"],
            offer["amount"],
            offer["nft_url"]
        )
        + "\n\nСобеседнику пока ничего не отправлено."
    )

    try:
        bot_message(
            offer["owner_chat_id"],
            text,
            owner_keyboard(offer_id)
        )
    except Exception:
        logging.exception("Cannot send preview to owner")
        raise


# =====================================
# CALLBACK HANDLER
# =====================================

def handle_callback(callback):
    data = callback.get("data", "")
    callback_id = callback["id"]

    if ":" not in data:
        callback_answer(callback_id, "Неизвестная команда.")
        return

    action, raw_id = data.split(":", 1)

    if not raw_id.isdigit():
        callback_answer(callback_id, "Некорректный оффер.")
        return

    offer_id = int(raw_id)

    offer = db.execute("""
        SELECT * FROM offers WHERE id=?
    """, (offer_id,)).fetchone()

    if not offer:
        callback_answer(callback_id, "Оффер не найден.")
        return

    callback_user = callback["from"]
    callback_chat = callback.get("message", {}).get("chat", {})
    callback_chat_id = callback_chat.get("id")

    # =================================
    # OWNER CONFIRMATION
    # =================================

    if action in ("confirm", "cancel"):
        if callback_user["id"] != offer["owner_id"]:
            callback_answer(callback_id, "Нет доступа.")
            return

        if callback_chat_id != offer["owner_chat_id"]:
            callback_answer(callback_id, "Неверный чат.")
            return

        if offer["status"] != "pending":
            callback_answer(callback_id, "Оффер уже обработан.")
            return

        if action == "cancel":
            query("""
                UPDATE offers SET status='cancelled'
                WHERE id=? AND status='pending'
            """, (offer_id,))

            callback_answer(callback_id, "Оффер отменён.")

            edit_bot_message(
                callback_chat_id,
                callback["message"]["message_id"],
                "Предложение отменено. Собеседнику ничего не отправлено."
            )
            return

        connection = get_connection(offer["connection_id"])

        if not connection or not connection["enabled"]:
            callback_answer(callback_id, "Business Connection отключён.")
            return

        if not connection["can_reply"]:
            callback_answer(
                callback_id,
                "У Business Connection нет разрешения can_reply."
            )
            return

        # Send only after owner's explicit confirmation
        text = make_offer_text(
            offer["username"],
            offer["amount"],
            offer["nft_url"]
        )

        keyboard = recipient_keyboard(
            offer["nft_url"],
            offer_id
        )

        try:
            business_message(
                offer["connection_id"],
                offer["chat_id"],
                text,
                keyboard
            )

            query("""
                UPDATE offers SET status='sent'
                WHERE id=? AND status='pending'
            """, (offer_id,))

            callback_answer(callback_id, "Предложение отправлено.")

            edit_bot_message(
                callback_chat_id,
                callback["message"]["message_id"],
                "Предложение отправлено собеседнику."
            )

        except Exception as error:
            logging.exception("Offer sending failed")

            callback_answer(
                callback_id,
                "Telegram не разрешил отправку."
            )

            bot_message(
                offer["owner_chat_id"],
                f"Ошибка отправки:\n{error}"
            )

        return

    # =================================
    # RECIPIENT REJECTION
    # =================================

    if action == "reject":
        if callback_chat_id != offer["chat_id"]:
            callback_answer(callback_id, "Неверный чат.")
            return

        if offer["status"] != "sent":
            callback_answer(callback_id, "Предложение недоступно.")
            return

        connection = get_connection(offer["connection_id"])

        if not connection or not connection["enabled"]:
            callback_answer(callback_id, "Подключение отключено.")
            return

        rejection = (
            f"Вы отказались от предложения на "
            f"{offer['amount']} Stars. Удачной жизни!"
        )

        try:
            business_message(
                offer["connection_id"],
                offer["chat_id"],
                rejection
            )

            query("""
                UPDATE offers SET status='rejected'
                WHERE id=? AND status='sent'
            """, (offer_id,))

            callback_answer(callback_id, "Предложение отклонено.")

        except Exception:
            logging.exception("Reject processing failed")
            callback_answer(callback_id, "Не удалось обработать отказ.")

        return

    callback_answer(callback_id, "Неизвестное действие.")


# =====================================
# MAIN POLLING
# =====================================

def main():
    logging.info("NFT Offer Bot started")

    # Удаляем webhook для использования polling
    tg("deleteWebhook", {
        "drop_pending_updates": False
    })

    offset = None

    while True:
        try:
            params = {
                "timeout": 30,
                "allowed_updates": [
                    "message",
                    "business_connection",
                    "business_message",
                    "callback_query"
                ]
            }

            if offset is not None:
                params["offset"] = offset

            result = tg("getUpdates", params)

            for update in result:
                offset = update["update_id"] + 1

                try:
                    if "business_connection" in update:
                        save_connection(
                            update["business_connection"]
                        )

                    elif "business_message" in update:
                        handle_business_message(
                            update["business_message"]
                        )

                    elif "callback_query" in update:
                        handle_callback(
                            update["callback_query"]
                        )

                    elif "message" in update:
                        handle_private_message(
                            update["message"]
                        )

                except Exception:
                    logging.exception("Update handling error")

        except KeyboardInterrupt:
            logging.info("Bot stopped")
            break

        except Exception:
            logging.exception("Polling error")
            time.sleep(3)


if __name__ == "__main__":
    main()
