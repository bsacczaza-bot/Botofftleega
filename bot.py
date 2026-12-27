import asyncio
import logging
import os
import sqlite3
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
DB_PATH = os.getenv("DB_PATH", "offers.sqlite3")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing. Add it to the environment.")
if not ADMIN_IDS:
    raise RuntimeError("ADMIN_IDS is missing. Add your numeric Telegram user ID.")

logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN)
dp = Dispatcher()


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
        CREATE TABLE IF NOT EXISTS offers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER NOT NULL,
            nft_ref TEXT NOT NULL,
            recipient TEXT NOT NULL,
            stars INTEGER NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'created',
            created_at TEXT NOT NULL
        )
        """)


class OfferForm(StatesGroup):
    nft_ref = State()
    recipient = State()
    stars = State()
    note = State()


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def offer_keyboard(offer_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Принять предложение", callback_data=f"accept:{offer_id}"),
        InlineKeyboardButton(text="Отклонить", callback_data=f"decline:{offer_id}")
    ]])


@dp.message(CommandStart())
async def start(message: Message):
    if is_admin(message.from_user.id):
        await message.answer(
            "NFT Offer Manager готов.\n\n"
            "Команды:\n"
            "/new — создать предложение\n"
            "/offers — последние предложения\n"
            "/help — справка\n\n"
            "Важно: бот формирует предложение и фиксирует ответ. "
            "Он не создаёт официальный Telegram NFT-оффер и не переводит NFT/Stars."
        )
    else:
        await message.answer(
            "Это бот для просмотра предложений. Если у вас есть ссылка-приглашение "
            "на предложение, откройте её и нажмите кнопку в сообщении."
        )


@dp.message(Command("help"))
async def help_cmd(message: Message):
    await message.answer(
        "Создание предложения:\n"
        "1) /new\n2) Укажите ссылку или идентификатор NFT.\n"
        "3) Укажите получателя: @username или числовой Telegram ID.\n"
        "4) Укажите желаемое количество Stars.\n"
        "5) Добавьте комментарий (или -).\n\n"
        "Сумма Stars здесь является заявленной суммой, а не платежом. "
        "Бот не списывает Stars и не может гарантировать оплату."
    )


@dp.message(Command("new"))
async def new_offer(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return await message.answer("Эта команда доступна только администратору.")
    await state.set_state(OfferForm.nft_ref)
    await message.answer("Отправьте ссылку или уникальный идентификатор NFT.")


@dp.message(OfferForm.nft_ref)
async def set_nft(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not value or len(value) > 500:
        return await message.answer("Укажите корректную ссылку или ID (до 500 символов).")
    await state.update_data(nft_ref=value)
    await state.set_state(OfferForm.recipient)
    await message.answer("Кому отправить предложение? Укажите @username или числовой Telegram ID.")


@dp.message(OfferForm.recipient)
async def set_recipient(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not value or len(value) > 100:
        return await message.answer("Укажите @username или числовой Telegram ID.")
    await state.update_data(recipient=value)
    await state.set_state(OfferForm.stars)
    await message.answer("Какое количество Stars предложить? Введите целое число больше нуля.")


@dp.message(OfferForm.stars)
async def set_stars(message: Message, state: FSMContext):
    try:
        amount = int((message.text or "").strip())
        if amount <= 0 or amount > 2_000_000_000:
            raise ValueError()
    except ValueError:
        return await message.answer("Введите целое число Stars больше нуля.")
    await state.update_data(stars=amount)
    await state.set_state(OfferForm.note)
    await message.answer("Комментарий к предложению (или отправьте -).")


@dp.message(OfferForm.note)
async def set_note(message: Message, state: FSMContext):
    data = await state.get_data()
    note = (message.text or "").strip()
    if note == "-":
        note = ""
    created = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO offers(admin_id,nft_ref,recipient,stars,note,status,created_at) "
            "VALUES(?,?,?,?,?,'created',?)",
            (message.from_user.id, data["nft_ref"], data["recipient"], data["stars"], note, created)
        )
        offer_id = cur.lastrowid

    await state.clear()
    text = (
        f"⭐ Предложение #{offer_id}\n\n"
        f"NFT: {data['nft_ref']}\n"
        f"Предлагаемая сумма: {data['stars']:,} Stars\n"
        f"Отправитель: администратор\n"
    )
    if note:
        text += f"\nКомментарий: {note}\n"
    text += (
        "\nЭто пользовательское предложение, а не официальный оффер Telegram. "
        "Нажатие кнопки фиксирует ответ и не переводит NFT или Stars."
    )

    recipient = data["recipient"]
    sent = False
    if recipient.lstrip("-").isdigit():
        try:
            await bot.send_message(int(recipient), text, reply_markup=offer_keyboard(offer_id))
            sent = True
        except Exception as exc:
            logging.warning("Could not message recipient: %s", exc)
    else:
        # Bots cannot initiate a private conversation with a user by username.
        pass

    await message.answer(
        f"Предложение #{offer_id} сохранено.\n"
        + ("Сообщение отправлено получателю." if sent else
           "Не удалось отправить автоматически. Получатель должен сначала открыть бота; "
           "для отправки используйте его числовой Telegram ID.")
    )


@dp.callback_query(F.data.startswith("accept:"))
async def accept_offer(callback: CallbackQuery):
    offer_id = int(callback.data.split(":", 1)[1])
    with db() as conn:
        row = conn.execute("SELECT * FROM offers WHERE id=?", (offer_id,)).fetchone()
        if not row:
            await callback.answer("Предложение не найдено.", show_alert=True)
            return
        if row["status"] != "created":
            await callback.answer("Предложение уже обработано.", show_alert=True)
            return
        conn.execute("UPDATE offers SET status='accepted_response' WHERE id=?", (offer_id,))
    await callback.message.answer(
        "Ваш ответ «Принять» записан. Это не выполняет передачу NFT или оплату Stars. "
        "Для реальной сделки стороны должны завершить перевод через официальные средства Telegram."
    )
    try:
        await bot.send_message(
            row["admin_id"],
            f"Пользователь {callback.from_user.id} принял предложение #{offer_id}. "
            "Ответ записан; автоматического перевода NFT/Stars не было."
        )
    except Exception:
        pass
    await callback.answer("Ответ записан.")


@dp.callback_query(F.data.startswith("decline:"))
async def decline_offer(callback: CallbackQuery):
    offer_id = int(callback.data.split(":", 1)[1])
    with db() as conn:
        row = conn.execute("SELECT * FROM offers WHERE id=?", (offer_id,)).fetchone()
        if not row:
            await callback.answer("Предложение не найдено.", show_alert=True)
            return
        if row["status"] != "created":
            await callback.answer("Предложение уже обработано.", show_alert=True)
            return
        conn.execute("UPDATE offers SET status='declined' WHERE id=?", (offer_id,))
    try:
        await bot.send_message(row["admin_id"], f"Предложение #{offer_id} отклонено.")
    except Exception:
        pass
    await callback.message.answer("Предложение отклонено.")
    await callback.answer("Ответ записан.")


@dp.message(Command("offers"))
async def list_offers(message: Message):
    if not is_admin(message.from_user.id):
        return await message.answer("Эта команда доступна только администратору.")
    with db() as conn:
        rows = conn.execute("SELECT id,nft_ref,stars,status FROM offers ORDER BY id DESC LIMIT 15").fetchall()
    if not rows:
        return await message.answer("Пока предложений нет.")
    lines = ["Последние предложения:"]
    for r in rows:
        lines.append(f"#{r['id']} | {r['stars']:,} Stars | {r['status']} | {r['nft_ref']}")
    await message.answer("\n".join(lines))


async def main():
    init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
