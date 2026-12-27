import os
import json
import time
import sqlite3
import urllib.request
import urllib.parse
import urllib.error

# Настройки
def load_env():
    if os.path.exists(".env"):
        with open(".env", "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())

load_env()

TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = [
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
]

API = f"https://api.telegram.org/bot{TOKEN}/"

if not TOKEN:
    raise SystemExit("Ошибка: укажи BOT_TOKEN в файле .env")

# База данных
db = sqlite3.connect("offers.db")
db.execute("""
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nft TEXT,
    recipient TEXT,
    stars INTEGER,
    comment TEXT,
    status TEXT DEFAULT 'Отправлен'
)
""")
db.commit()

# Состояния создания оффера
states = {}

def api(method, data=None):
    url = API + method
    payload = urllib.parse.urlencode(data or {}).encode()
    request = urllib.request.Request(url, data=payload)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode())

def send_message(chat_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "text": text
    }
    if keyboard:
        data["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
    return api("sendMessage", data)

def answer_callback(callback_id, text):
    api("answerCallbackQuery", {
        "callback_query_id": callback_id,
        "text": text
    })

def is_admin(user_id):
    return user_id in ADMIN_IDS

def main_menu():
    return {
        "keyboard": [
            [{"text": "/new"}, {"text": "/offers"}],
            [{"text": "/help"}]
        ],
        "resize_keyboard": True
    }

def create_offer(chat_id, user_id, text):
    states[user_id] = {"step": "nft"}
    send_message(
        chat_id,
        "Создание нового предложения.\n\n"
        "Шаг 1/4. Отправь ссылку или ID NFT."
    )

def process_message(message):
    chat_id = message["chat"]["id"]
    user = message["from"]
    user_id = user["id"]
    text = message.get("text", "").strip()

    if text == "/start":
        send_message(
            chat_id,
            "Добро пожаловать в NFT Offer Bot!\n"
            "Бот позволяет создавать предложения владельцам NFT.",
            main_menu()
        )
        return

    if text == "/help":
        send_message(
            chat_id,
            "Команды:\n"
            "/new — создать предложение\n"
            "/offers — список предложений\n"
            "/help — помощь"
        )
        return

    if text == "/new":
        if not is_admin(user_id):
            send_message(chat_id, "У тебя нет доступа к созданию предложений.")
            return
        create_offer(chat_id, user_id, text)
        return

    if text == "/offers":
        if not is_admin(user_id):
            send_message(chat_id, "Нет доступа.")
            return

        rows = db.execute(
            "SELECT id, nft, recipient, stars, status FROM offers ORDER BY id DESC LIMIT 20"
        ).fetchall()

        if not rows:
            send_message(chat_id, "Предложений пока нет.")
            return

        result = "Последние предложения:\n\n"
        for row in rows:
            result += (
                f"№{row[0]}\n"
                f"NFT: {row[1]}\n"
                f"Получатель: {row[2]}\n"
                f"Stars: {row[3]}\n"
                f"Статус: {row[4]}\n\n"
            )

        send_message(chat_id, result)
        return

    if user_id not in states:
        send_message(chat_id, "Используй /help для просмотра команд.")
        return

    state = states[user_id]

    if state["step"] == "nft":
        state["nft"] = text
        state["step"] = "recipient"
        send_message(chat_id, "Шаг 2/4. Отправь Telegram ID получателя.")
        return

    if state["step"] == "recipient":
        if not text.isdigit():
            send_message(chat_id, "Нужен числовой Telegram ID. Попробуй ещё раз.")
            return

        state["recipient"] = text
        state["step"] = "stars"
        send_message(chat_id, "Шаг 3/4. Сколько Telegram Stars предложить?")
        return

    if state["step"] == "stars":
        if not text.isdigit() or int(text) <= 0:
            send_message(chat_id, "Введи положительное целое число.")
            return

        state["stars"] = int(text)
        state["step"] = "comment"
        send_message(chat_id, "Шаг 4/4. Напиши комментарий к предложению или отправь —")
        return

    if state["step"] == "comment":
        comment = "" if text == "—" else text

        cursor = db.execute(
            "INSERT INTO offers (nft, recipient, stars, comment) VALUES (?, ?, ?, ?)",
            (state["nft"], state["recipient"], state["stars"], comment)
        )
        offer_id = cursor.lastrowid
        db.commit()

        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "Принять", "callback_data": f"accept_{offer_id}"},
                    {"text": "Отклонить", "callback_data": f"decline_{offer_id}"}
                ]
            ]
        }

        offer_text = (
            "Новое предложение NFT\n\n"
            f"NFT: {state['nft']}\n"
            f"Предложение: {state['stars']} Telegram Stars\n"
            f"Комментарий: {comment or 'Нет'}\n\n"
            "Это предложение создано сторонним ботом, "
            "а не официальной системой Telegram."
        )

        try:
            send_message(int(state["recipient"]), offer_text, keyboard)
            send_message(chat_id, f"Предложение №{offer_id} отправлено.")
        except Exception as e:
            send_message(
                chat_id,
                f"Предложение №{offer_id} сохранено, но сообщение не отправлено.\n"
                "Получатель должен сначала открыть бота и нажать /start."
            )

        del states[user_id]
        return

def process_callback(callback):
    callback_id = callback["id"]
    data = callback.get("data", "")
    user_id = callback["from"]["id"]
    chat_id = callback["message"]["chat"]["id"]

    if "_" not in data:
        return

    action, offer_id = data.split("_", 1)

    if action not in ("accept", "decline") or not offer_id.isdigit():
        return

    row = db.execute(
        "SELECT id, nft, recipient, stars, status FROM offers WHERE id = ?",
        (int(offer_id),)
    ).fetchone()

    if not row:
        answer_callback(callback_id, "Предложение не найдено.")
        return

    if str(user_id) != str(row[2]):
        answer_callback(callback_id, "Это предложение адресовано другому пользователю.")
        return

    if row[4] != "Отправлен":
        answer_callback(callback_id, "На это предложение уже ответили.")
        return

    if action == "accept":
        status = "Принято"
        answer_callback(callback_id, "Ты принял предложение.")
        send_message(chat_id, "Ты принял предложение. Администратор будет уведомлён.")
    else:
        status = "Отклонено"
        answer_callback(callback_id, "Предложение отклонено.")
        send_message(chat_id, "Ты отклонил предложение.")

    db.execute(
        "UPDATE offers SET status = ? WHERE id = ?",
        (status, int(offer_id))
    )
    db.commit()

    for admin_id in ADMIN_IDS:
        send_message(
            admin_id,
            f"Ответ на предложение №{offer_id}:\n"
            f"NFT: {row[1]}\n"
            f"Stars: {row[3]}\n"
            f"Статус: {status}"
        )

def main():
    print("Бот запускается...")
    offset = 0

    while True:
        try:
            result = api("getUpdates", {
                "offset": offset,
                "timeout": 30
            })

            for update in result.get("result", []):
                offset = update["update_id"] + 1

                if "message" in update:
                    process_message(update["message"])

                elif "callback_query" in update:
                    process_callback(update["callback_query"])

        except KeyboardInterrupt:
            print("Бот остановлен.")
            break

        except Exception as e:
            print("Ошибка:", e)
            time.sleep(5)

if __name__ == "__main__":
    main()
