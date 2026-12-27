
import os
import sqlite3
import logging
import html
from datetime import datetime, timezone

import telebot
from telebot import types

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip()
}

if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN")

if not ADMIN_IDS:
    raise RuntimeError("Не задан ADMIN_IDS")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
DB_PATH = "offers.sqlite3"
drafts = {}


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS offers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_id INTEGER NOT NULL,
                recipient_id INTEGER NOT NULL,
                nft_name TEXT NOT NULL,
                stars INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                answered_at TEXT
            )
        """)


def is_admin(user_id):
    return user_id in ADMIN_IDS


def cancel_keyboard():
    markup = types.ReplyKeyboardMarkup(
        resize_keyboard=True,
        one_time_keyboard=True
    )
    markup.add(types.KeyboardButton("/cancel"))
    return markup


@bot.message_handler(commands=["start"])
def start(message):
    if is_admin(message.from_user.id):
        bot.reply_to(
            message,
            "Бот предложений NFT запущен.\n\n"
            "/new — создать предложение\n"
            "/cancel — отменить создание"
        )
    else:
        bot.reply_to(
            message,
            "Привет! Здесь можно получить предложение о подарке NFT."
        )


@bot.message_handler(commands=["new"])
def new_offer(message):
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "Команда доступна только администратору.")
        return

    drafts[message.from_user.id] = {"step": "nft"}

    bot.send_message(
        message.chat.id,
        "Шаг 1/3.\n"
        "Напиши название NFT или подарка:",
        reply_markup=cancel_keyboard()
    )


@bot.message_handler(commands=["cancel"])
def cancel(message):
    drafts.pop(message.from_user.id, None)
    bot.send_message(
        message.chat.id,
        "Создание отменено.",
        reply_markup=types.ReplyKeyboardRemove()
    )


@bot.message_handler(
    func=lambda m: m.from_user.id in drafts,
    content_types=["text"]
)
def create_offer_step(message):
    user_id = message.from_user.id

    if not is_admin(user_id):
        return

    draft = drafts[user_id]
    value = message.text.strip()

    if value.startswith("/"):
        bot.reply_to(message, "Введи значение или нажми /cancel.")
        return

    if draft["step"] == "nft":
        if not value:
            bot.reply_to(message, "Название не должно быть пустым.")
            return

        draft["nft"] = value[:200]
        draft["step"] = "recipient"

        bot.send_message(
            message.chat.id,
            "Шаг 2/3.\n"
            "Отправь числовой Telegram ID получателя:"
        )
        return

    if draft["step"] == "recipient":
        try:
            recipient_id = int(value)
            if recipient_id <= 0:
                raise ValueError
        except ValueError:
            bot.reply_to(message, "Нужен корректный числовой Telegram ID.")
            return

        draft["recipient"] = recipient_id
        draft["step"] = "stars"

        bot.send_message(
            message.chat.id,
            "Шаг 3/3.\n"
            "Укажи количество Stars (целое положительное число):"
        )
        return

    if draft["step"] == "stars":
        try:
            stars = int(value)
            if stars <= 0:
                raise ValueError
        except ValueError:
            bot.reply_to(message, "Укажи положительное целое число.")
            return

        nft = draft["nft"]
        recipient = draft["recipient"]

        try:
            with connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO offers
                    (admin_id, recipient_id, nft_name, stars,
                     status, created_at)
                    VALUES (?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        user_id,
                        recipient,
                        nft,
                        stars,
                        datetime.now(timezone.utc).isoformat()
                    )
                )
                offer_id = cursor.lastrowid

            markup = types.InlineKeyboardMarkup()
            markup.row(
                types.InlineKeyboardButton(
                    "Принять",
                    callback_data=f"accept:{offer_id}"
                ),
                types.InlineKeyboardButton(
                    "Отклонить",
                    callback_data=f"decline:{offer_id}"
                )
            )

            bot.send_message(
                recipient,
                "🎁 <b>Предложение по NFT</b>\n\n"
                f"Подарок: <b>{html.escape(nft)}</b>\n"
                f"Предлагаемая сумма: <b>{stars:,} Stars</b>\n\n"
                "Это предложение отправлено через бота, а не является "
                "системным уведомлением Telegram. Нажатие «Принять» "
                "фиксирует согласие, но не передаёт NFT и не выполняет "
                "оплату автоматически. Передачу и расчёт необходимо "
                "завершить отдельно через согласованный вами порядок.\n\n"
                f"<i>Предложение №{offer_id}</i>",
                reply_markup=markup
            )

            bot.send_message(
                message.chat.id,
                f"Предложение №{offer_id} отправлено.",
                reply_markup=types.ReplyKeyboardRemove()
            )

        except Exception:
            logging.exception("Ошибка отправки предложения")
            bot.send_message(
                message.chat.id,
                "Не удалось отправить предложение. "
                "Проверь Telegram ID и убедись, что получатель "
                "запустил бота командой /start.",
                reply_markup=types.ReplyKeyboardRemove()
            )
        finally:
            drafts.pop(user_id, None)


def notify_admins(offer, accepted, actor_id):
    status = "ПРИНЯТО" if accepted else "ОТКЛОНЕНО"

    text = (
        f"📬 <b>Предложение {status}</b>\n\n"
        f"Номер: #{offer['id']}\n"
        f"NFT: <b>{html.escape(offer['nft_name'])}</b>\n"
        f"Stars: <b>{offer['stars']:,}</b>\n"
        f"Получатель ID: <code>{offer['recipient_id']}</code>\n"
        f"Ответивший ID: <code>{actor_id}</code>\n\n"
        "Бот записал ответ. Передача NFT автоматически не выполнена."
    )

    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, text)
        except Exception:
            logging.exception("Не удалось уведомить администратора")


@bot.callback_query_handler(
    func=lambda call: call.data.startswith(("accept:", "decline:"))
)
def answer_offer(call):
    try:
        action, raw_id = call.data.split(":", 1)
        offer_id = int(raw_id)
    except (ValueError, AttributeError):
        bot.answer_callback_query(call.id, "Некорректная кнопка.")
        return

    with connect() as conn:
        offer = conn.execute(
            "SELECT * FROM offers WHERE id = ?",
            (offer_id,)
        ).fetchone()

        if not offer:
            bot.answer_callback_query(call.id, "Предложение не найдено.")
            return

        if call.from_user.id != offer["recipient_id"]:
            bot.answer_callback_query(
                call.id,
                "Это предложение адресовано другому пользователю.",
                show_alert=True
            )
            return

        if offer["status"] != "pending":
            bot.answer_callback_query(
                call.id,
                "На это предложение уже ответили."
            )
            return

        accepted = action == "accept"
        status = "accepted" if accepted else "declined"

        cursor = conn.execute(
            """
            UPDATE offers
            SET status = ?, answered_at = ?
            WHERE id = ? AND status = 'pending'
            """,
            (
                status,
                datetime.now(timezone.utc).isoformat(),
                offer_id
            )
        )

        if cursor.rowcount != 1:
            bot.answer_callback_query(
                call.id,
                "На это предложение уже ответили."
            )
            return

    try:
        bot.edit_message_reply_markup(
            call.message.chat.id,
            call.message.message_id,
            reply_markup=None
        )
    except Exception:
        pass

    if accepted:
        bot.answer_callback_query(call.id, "Согласие записано.")
        bot.send_message(
            call.message.chat.id,
            "✅ <b>Ты принял(а) предложение.</b>\n\n"
            "Отправитель уведомлён. Теперь, если вы договорились, "
            "завершите передачу подарка отдельно через официальный "
            "интерфейс Telegram. Само нажатие NFT не передаёт."
        )
    else:
        bot.answer_callback_query(call.id, "Предложение отклонено.")
        bot.send_message(call.message.chat.id, "Предложение отклонено.")

    notify_admins(offer, accepted, call.from_user.id)


@bot.message_handler(func=lambda m: True)
def fallback(message):
    if is_admin(message.from_user.id):
        bot.reply_to(message, "Используй /new или /cancel.")


if __name__ == "__main__":
    init_db()
    logging.info("NFT offer bot started")
    bot.infinity_polling(
        skip_pending=True,
        timeout=30,
        long_polling_timeout=30
    )
