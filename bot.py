
import os
import re
import html
import logging
from dotenv import load_dotenv

import telebot
from telebot import types

load_dotenv()

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}

if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN")

if not ADMIN_IDS:
    raise RuntimeError("Не задан ADMIN_IDS")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# Временные данные создания предложений
drafts = {}


def is_admin(user_id):
    return user_id in ADMIN_IDS


def cancel_keyboard():
    markup = types.ReplyKeyboardMarkup(
        resize_keyboard=True,
        one_time_keyboard=True
    )
    markup.add(types.KeyboardButton("/cancel"))
    return markup


def valid_nft_link(value):
    pattern = r"^https?://t\.me/nft/[A-Za-z0-9_-]+$"
    return re.match(pattern, value) is not None


@bot.message_handler(commands=["start"])
def start(message):
    if is_admin(message.from_user.id):
        bot.send_message(
            message.chat.id,
            "🎁 <b>Конструктор NFT-предложений</b>\n\n"
            "/new — создать предложение\n"
            "/cancel — отменить создание"
        )
    else:
        bot.send_message(
            message.chat.id,
            "Привет! Здесь можно посмотреть предложение "
            "по коллекционному подарку Telegram."
        )


@bot.message_handler(commands=["new"])
def new_offer(message):
    user_id = message.from_user.id

    if not is_admin(user_id):
        bot.reply_to(message, "Команда доступна только администраторам.")
        return

    drafts[user_id] = {"step": "nft"}

    bot.send_message(
        message.chat.id,
        "🎁 <b>Создание предложения</b>\n\n"
        "Шаг 1/3.\n"
        "Отправь ссылку на NFT в формате:\n"
        "<code>https://t.me/nft/Название-номер</code>",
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

    value = (message.text or "").strip()

    if value.startswith("/"):
        bot.reply_to(message, "Введи значение или нажми /cancel.")
        return

    draft = drafts[user_id]

    if draft["step"] == "nft":
        if not valid_nft_link(value):
            bot.reply_to(
                message,
                "Нужна корректная ссылка Telegram на NFT:\n"
                "<code>https://t.me/nft/Название-номер</code>"
            )
            return

        draft["nft_link"] = value
        draft["nft_name"] = value.rstrip("/").split("/")[-1]
        draft["step"] = "stars"

        bot.send_message(
            message.chat.id,
            "Шаг 2/3.\n"
            "Укажи количество Stars — положительное целое число:"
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

        draft["stars"] = stars
        draft["step"] = "recipient"

        bot.send_message(
            message.chat.id,
            "Шаг 3/3.\n"
            "Отправь числовой Telegram ID получателя:"
        )
        return

    if draft["step"] == "recipient":
        try:
            recipient_id = int(value)
            if recipient_id <= 0:
                raise ValueError
        except ValueError:
            bot.reply_to(
                message,
                "Нужен корректный числовой Telegram ID."
            )
            return

        nft_link = draft["nft_link"]
        nft_name = draft["nft_name"]
        stars = draft["stars"]

        safe_name = html.escape(nft_name)

        markup = types.InlineKeyboardMarkup(row_width=1)

        markup.add(
            types.InlineKeyboardButton(
                "Открыть NFT в Telegram",
                url=nft_link
            ),
            types.InlineKeyboardButton(
                "Отклонить",
                callback_data="decline"
            )
        )

        card = (
            "🎁 <b>Предложение по NFT</b>\n\n"
            f"Подарок: <b>{safe_name}</b>\n"
            f"Предлагаемая сумма: <b>{stars:,} Stars</b>\n\n"
            "Предложение отправлено через Telegram-бота. "
            "Сумма Stars указана в условиях предложения и "
            "не переводится автоматически.\n\n"
            "Проверь подарок и условия перед любыми действиями. "
            "Передача NFT возможна только через официальный "
            "интерфейс Telegram после твоего подтверждения."
        )

        try:
            bot.send_message(
                recipient_id,
                card,
                reply_markup=markup,
                disable_web_page_preview=False
            )

            bot.send_message(
                message.chat.id,
                "✅ Предложение отправлено.",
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


@bot.callback_query_handler(
    func=lambda call: call.data == "decline"
)
def decline_offer(call):
    try:
        bot.edit_message_reply_markup(
            call.message.chat.id,
            call.message.message_id,
            reply_markup=None
        )
    except Exception:
        pass

    bot.answer_callback_query(
        call.id,
        "Предложение отклонено."
    )

    bot.send_message(
        call.message.chat.id,
        "Предложение отклонено."
    )


@bot.message_handler(func=lambda m: True)
def fallback(message):
    if is_admin(message.from_user.id):
        bot.reply_to(
            message,
            "Используй /new или /cancel."
        )


if __name__ == "__main__":
    logging.info("NFT offer bot started")

    bot.infinity_polling(
        skip_pending=True,
        timeout=30,
        long_polling_timeout=30
    )
