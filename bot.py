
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
    raise RuntimeError(
        "Не задан BOT_TOKEN. Укажи новый токен через переменную окружения."
    )

API = f"https://api.telegram.org/bot{TOKEN}/"
DB_FILE = "offers.db"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

# =====================================
# DATABASE
# =====================================

db = sqlite3.connect(
    DB_FILE,
    check_same_thread=False
)

db.row_factory = sqlite3.Row

db.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL,
    username TEXT
);

CREATE TABLE IF NOT EXISTS states (
    user_id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL,
    stage TEXT NOT NULL,
    recipient TEXT,
    amount INTEGER
);

CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    owner_chat_id INTEGER NOT NULL,
    owner_username TEXT,
    recipient TEXT NOT NULL,
    amount INTEGER NOT NULL,
    nft_url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    accepted_by INTEGER,
    accepted_username TEXT
);
""")

db.commit()


def query(sql, params=()):
    cur = db.execute(sql, params)
    db.commit()
    return cur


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
        raise RuntimeError(
            "Telegram вернул некорректный ответ"
        )

    if not result.get("ok"):
        raise RuntimeError(
            result.get("description", "Telegram API error")
        )

    return result["result"]


def send_message(chat_id, text, keyboard=None):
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


def edit_message(chat_id, message_id, text):
    return tg("editMessageText", {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text
    })


def answer_callback(callback_id, text):
    return tg("answerCallbackQuery", {
        "callback_query_id": callback_id,
        "text": text
    })


# =====================================
# VALIDATION
# =====================================

def validate_nft_link(value):
    value = value.strip()

    if not re.fullmatch(
        r"https://t\.me/nft/[A-Za-z0-9_-]+",
        value
    ):
        return None

    return value


def normalize_username(value):
    value = value.strip().lstrip("@")

    if not re.fullmatch(
        r"[A-Za-z0-9_]{5,32}",
        value
    ):
        return None

    return value


# =====================================
# USERS
# =====================================

def remember_user(user, chat_id):
    query("""
        INSERT OR REPLACE INTO users
        (user_id, chat_id, username)
        VALUES (?, ?, ?)
    """, (
        user["id"],
        chat_id,
        user.get("username")
    ))


# =====================================
# OFFER TEXT
# =====================================

def offer_text(offer):
    return (
        f"NFT-ОФФЕР от "
        f"@{offer['owner_username'] or 'пользователь'}\n\n"

        f"Получатель: @{offer['recipient']}\n"

        f"Предложение: {offer['amount']} ⭐\n\n"

        f"NFT:\n{offer['nft_url']}\n\n"

        "Нажмите «Принять», если согласны.\n\n"

        "Принятие оффера не переводит NFT автоматически. "
        "Передача должна быть подтверждена владельцем "
        "через официальный интерфейс Telegram."
    )


def offer_keyboard(offer_id, nft_url):
    return {
        "inline_keyboard": [
            [
                {
                    "text": "Принять",
                    "callback_data": f"accept:{offer_id}"
                },
                {
                    "text": "Отклонить",
                    "callback_data": f"reject:{offer_id}"
                }
            ],
            [
                {
                    "text": "Открыть NFT",
                    "url": nft_url
                }
            ]
        ]
    }


# =====================================
# CREATE OFFER
# =====================================

def start_offer(chat_id, user):
    query("""
        INSERT OR REPLACE INTO states
        (user_id, chat_id, stage, recipient, amount)
        VALUES (?, ?, 'recipient', NULL, NULL)
    """, (
        user["id"],
        chat_id
    ))

    send_message(
        chat_id,
        "Создание NFT-оффера.\n\n"
        "Кому предназначен оффер?\n"
        "Отправь username получателя, например @username."
    )


def handle_private_message(message):
    chat_id = message["chat"]["id"]
    user = message.get("from", {})

    text = (
        message.get("text") or ""
    ).strip()

    if not user:
        return

    remember_user(user, chat_id)

    # START
    if text == "/start":
        send_message(
            chat_id,
            "NFT Offer Bot активен!\n\n"

            "Команды:\n"
            "/new — создать оффер\n"
            "/cancel — отменить создание\n\n"

            "После создания бот пришлёт готовое "
            "сообщение тебе в этот чат.\n\n"

            "Ты сможешь переслать его получателю.\n\n"

            "Telegram Business не требуется."
        )
        return

    # NEW
    if text in ("/new", "new"):
        start_offer(chat_id, user)
        return

    # CANCEL
    if text == "/cancel":
        query(
            "DELETE FROM states WHERE user_id=?",
            (user["id"],)
        )

        send_message(
            chat_id,
            "Создание оффера отменено."
        )
        return

    state = db.execute("""
        SELECT * FROM states
        WHERE user_id=?
    """, (
        user["id"],
    )).fetchone()

    if not state:
        send_message(
            chat_id,
            "Напиши /new, чтобы создать NFT-оффер."
        )
        return

    # RECIPIENT
    if state["stage"] == "recipient":
        recipient = normalize_username(text)

        if not recipient:
            send_message(
                chat_id,
                "Некорректный username.\n"
                "Пример: @username"
            )
            return

        query("""
            UPDATE states
            SET recipient=?, stage='amount'
            WHERE user_id=?
        """, (
            recipient,
            user["id"]
        ))

        send_message(
            chat_id,
            "Получатель сохранён.\n\n"
            "Теперь отправь сумму предложения в Stars."
        )
        return

    # AMOUNT
    if state["stage"] == "amount":
        if not re.fullmatch(
            r"[1-9][0-9]{0,8}",
            text
        ):
            send_message(
                chat_id,
                "Введи целое положительное число Stars."
            )
            return

        amount = int(text)

        query("""
            UPDATE states
            SET amount=?, stage='nft'
            WHERE user_id=?
        """, (
            amount,
            user["id"]
        ))

        send_message(
            chat_id,
            "Сумма сохранена.\n\n"
            "Теперь отправь ссылку на NFT:\n"
            "https://t.me/nft/Название-123"
        )
        return

    # NFT LINK
    if state["stage"] == "nft":
        nft_url = validate_nft_link(text)

        if not nft_url:
            send_message(
                chat_id,
                "Ссылка не распознана.\n\n"
                "Нужен формат:\n"
                "https://t.me/nft/Название-123"
            )
            return

        cur = query("""
            INSERT INTO offers (
                owner_id,
                owner_chat_id,
                owner_username,
                recipient,
                amount,
                nft_url,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, 'pending')
        """, (
            user["id"],
            chat_id,
            user.get("username"),
            state["recipient"],
            state["amount"],
            nft_url
        ))

        offer_id = cur.lastrowid

        query(
            "DELETE FROM states WHERE user_id=?",
            (user["id"],)
        )

        offer = db.execute("""
            SELECT * FROM offers WHERE id=?
        """, (
            offer_id,
        )).fetchone()

        send_message(
            chat_id,

            "ОФФЕР СОЗДАН!\n\n"

            "Это сообщение можно переслать получателю.\n"
            "Бот никому автоматически его не отправляет.\n\n"

            + offer_text(offer),

            offer_keyboard(
                offer_id,
                nft_url
            )
        )


# =====================================
# ACCEPT / REJECT
# =====================================

def handle_callback(callback):
    callback_id = callback["id"]

    data = callback.get(
        "data",
        ""
    )

    if ":" not in data:
        answer_callback(
            callback_id,
            "Неизвестное действие."
        )
        return

    action, raw_id = data.split(":", 1)

    if action not in ("accept", "reject"):
        answer_callback(
            callback_id,
            "Неизвестное действие."
        )
        return

    if not raw_id.isdigit():
        answer_callback(
            callback_id,
            "Некорректный оффер."
        )
        return

    offer_id = int(raw_id)

    offer = db.execute("""
        SELECT * FROM offers
        WHERE id=?
    """, (
        offer_id,
    )).fetchone()

    if not offer:
        answer_callback(
            callback_id,
            "Оффер не найден."
        )
        return

    user = callback.get("from", {})

    user_id = user.get("id")

    username = (
        user.get("username")
        or user.get("first_name")
        or str(user_id)
    )

    # Нельзя принять собственный оффер
    if user_id == offer["owner_id"]:
        answer_callback(
            callback_id,
            "Нельзя принять собственный оффер."
        )
        return

    # Проверяем статус
    if offer["status"] != "pending":
        answer_callback(
            callback_id,
            "Этот оффер уже обработан."
        )
        return

    # Проверяем username получателя
    expected = (
        offer["recipient"] or ""
    ).lower()

    actual = (
        user.get("username") or ""
    ).lower()

    if expected and actual != expected:
        answer_callback(
            callback_id,
            "Этот оффер предназначен другому пользователю."
        )
        return

    new_status = (
        "accepted"
        if action == "accept"
        else "rejected"
    )

    cur = query("""
        UPDATE offers
        SET status=?,
            accepted_by=?,
            accepted_username=?
        WHERE id=?
        AND status='pending'
    """, (
        new_status,
        user_id,
        username,
        offer_id
    ))

    if cur.rowcount != 1:
        answer_callback(
            callback_id,
            "Оффер уже обработан."
        )
        return

    callback_message = callback.get(
        "message",
        {}
    )

    callback_chat_id = (
        callback_message.get("chat", {}).get("id")
    )

    message_id = callback_message.get(
        "message_id"
    )

    # REJECT
    if action == "reject":
        answer_callback(
            callback_id,
            "Оффер отклонён."
        )

        if callback_chat_id and message_id:
            try:
                edit_message(
                    callback_chat_id,
                    message_id,
                    "Оффер отклонён."
                )
            except Exception:
                logging.exception(
                    "Could not edit rejected offer"
                )

        send_message(
            offer["owner_chat_id"],

            f"ОФФЕР №{offer_id} ОТКЛОНЁН.\n\n"

            f"Получатель: @{username}\n"
            f"ID: {user_id}"
        )

        return

    # ACCEPT
    answer_callback(
        callback_id,
        "Оффер принят. Владелец уведомлён."
    )

    if callback_chat_id and message_id:
        try:
            edit_message(
                callback_chat_id,
                message_id,

                "ОФФЕР ПРИНЯТ!\n\n"

                "Владелец NFT уведомлён.\n"
                "Передача NFT требует подтверждения владельца."
            )
        except Exception:
            logging.exception(
                "Could not edit accepted offer"
            )

    send_message(
        offer["owner_chat_id"],

        f"ОФФЕР №{offer_id} ПРИНЯТ!\n\n"

        f"Получатель: @{username}\n"
        f"Telegram ID: {user_id}\n\n"

        f"NFT:\n{offer['nft_url']}\n\n"

        "Теперь открой NFT и заверши передачу "
        "через официальный механизм Telegram.\n\n"

        "Бот не может самостоятельно подтвердить "
        "или выполнить передачу NFT."
    )


# =====================================
# MAIN POLLING
# =====================================

def main():
    logging.info(
        "NFT Offer Bot started (no Business API)"
    )

    tg(
        "deleteWebhook",
        {
            "drop_pending_updates": False
        }
    )

    offset = None

    while True:
        try:
            params = {
                "timeout": 30,
                "allowed_updates": [
                    "message",
                    "callback_query"
                ]
            }

            if offset is not None:
                params["offset"] = offset

            updates = tg(
                "getUpdates",
                params
            )

            for update in updates:
                offset = update["update_id"] + 1

                try:
                    if "callback_query" in update:
                        handle_callback(
                            update["callback_query"]
                        )

                    elif "message" in update:
                        handle_private_message(
                            update["message"]
                        )

                except Exception:
                    logging.exception(
                        "Update handling error"
                    )

        except KeyboardInterrupt:
            logging.info("Bot stopped")
            break

        except Exception:
            logging.exception("Polling error")
            time.sleep(3)


if __name__ == "__main__":
    main()
