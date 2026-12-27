cd ~/Botofftleega && cat > bot.py <<'PY'
import os
import json
import time
import sqlite3
import urllib.request
import urllib.parse
import html

# Читаем настройки из .env
if os.path.exists(".env"):
    with open(".env", encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = {
    x.strip() for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()
}

if not TOKEN:
    raise SystemExit("Ошибка: не найден BOT_TOKEN в .env")

API = f"https://api.telegram.org/bot{TOKEN}/"

db = sqlite3.connect("offers.db")
db.execute("""
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nft TEXT,
    recipient TEXT,
    stars INTEGER,
    note TEXT,
    status TEXT DEFAULT 'pending'
)
""")
db.commit()

steps = {}

def api(method, data=None):
    body = urllib.parse.urlencode(data or {}).encode()
    req = urllib.request.Request(API + method, data=body)
    with urllib.request.urlopen(req, timeout=40) as response:
        result = json.loads(response.read().decode())
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result["result"]

def send(chat_id, text, keyboard=None):
    data = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML"
    }
    if keyboard:
        data["reply_markup"] = json.dumps(keyboard)
    return api("sendMessage", data)

def is_admin(user_id):
    return str(user_id) in ADMIN_IDS

def main_menu():
    return {
        "keyboard": [
            [{"text": "/new"}, {"text": "/offers"}],
            [{"text": "/help"}, {"text": "/cancel"}]
        ],
        "resize_keyboard": True
    }

def help_text():
    return (
        "<b>NFT Offer Bot</b>\n\n"
        "/new — создать предложение\n"
        "/offers — список предложений\n"
        "/cancel — отменить создание\n\n"
        "Бот отправляет предложение получателю, "
        "если тот ранее открыл чат с ботом."
    )

def create_offer(chat_id, data):
    nft, recipient, stars, note = data
    cur = db.execute(
        "INSERT INTO offers (nft, recipient, stars, note) "
        "VALUES (?, ?, ?, ?)",
        (nft, recipient, stars, note)
    )
    db.commit()
    offer_id = cur.lastrowid

    text = (
        "⭐ <b>Новое предложение NFT</b>\n\n"
        f"<b>NFT:</b> {html.escape(nft)}\n"
        f"<b>Предложение:</b> {stars} Stars\n"
        f"<b>Комментарий:</b> {html.escape(note or 'Нет')}\n\n"
        "Это предложение создано независимым ботом, "
        "не официальным сервисом Telegram."
    )

    keyboard = {
        "inline_keyboard": [[
            {"text": "Принять", "callback_data": f"accept:{offer_id}"},
            {"text": "Отклонить", "callback_data": f"decline:{offer_id}"}
        ]]
    }

    try:
        send(recipient, text, keyboard)
        send(chat_id, f"Предложение #{offer_id} отправлено получателю.")
    except Exception as e:
        send(
            chat_id,
            f"Предложение #{offer_id} сохранено, но отправить его "
            "получателю не удалось.\n"
            "Проверь Telegram ID и убедись, что получатель нажал /start."
        )

def handle_message(message):
    chat_id = str(message["chat"]["id"])
    user_id = str(message["from"]["id"])
    text = message.get("text", "").strip()

    if text == "/start":
        send(
            chat_id,
            "Привет! Это бот для предложений по NFT.\n\n" + help_text(),
            main_menu()
        )
        return

    if text == "/help":
        send(chat_id, help_text(), main_menu())
        return

    if text == "/cancel":
        steps.pop(user_id, None)
        send(chat_id, "Создание предложения отменено.", main_menu())
        return

    if text == "/new":
        if not is_admin(user_id):
            send(chat_id, "У тебя нет доступа к созданию предложений.")
            return
        steps[user_id] = {"step": 1, "data": []}
        send(chat_id, "Укажи название или ссылку на NFT:")
        return

    if text == "/offers":
        if not is_admin(user_id):
            send(chat_id, "У тебя нет доступа.")
            return
        rows = db.execute(
            "SELECT id, nft, stars, status FROM offers ORDER BY id DESC LIMIT 20"
        ).fetchall()
        if not rows:
            send(chat_id, "Предложений пока нет.")
            return
        result = "<b>Последние предложения:</b>\n\n"
        for oid, nft, stars, status in rows:
            result += (
                f"#{oid} — {html.escape(nft)} — "
                f"{stars} Stars — {html.escape(status)}\n"
            )
        send(chat_id, result)
        return

    state = steps.get(user_id)
    if not state:
        return

    step = state["step"]

    if step == 1:
        state["data"].append(text)
        state["step"] = 2
        send(chat_id, "Теперь введи числовой Telegram ID получателя:")
    elif step == 2:
        if not text.lstrip("-").isdigit():
            send(chat_id, "Нужен числовой Telegram ID. Попробуй ещё раз:")
            return
        state["data"].append(text)
        state["step"] = 3
        send(chat_id, "Сколько Telegram Stars предложить? Введи целое число:")
    elif step == 3:
        if not text.isdigit() or int(text) < 1:
            send(chat_id, "Введи положительное целое число Stars:")
            return
        state["data"].append(int(text))
        state["step"] = 4
        send(chat_id, "Добавь комментарий к предложению или напиши «нет»:")
    elif step == 4:
        note = "" if text.lower() == "нет" else text
        state["data"].append(note)
        data = state["data"]
        steps.pop(user_id, None)
        create_offer(chat_id, data)

def handle_callback(query):
    callback_id = query["id"]
    user_id = str(query["from"]["id"])
    chat_id = str(query["message"]["chat"]["id"])
    message_id = query["message"]["message_id"]
    action, offer_id = query["data"].split(":", 1)

    row = db.execute(
        "SELECT recipient, status FROM offers WHERE id = ?",
        (offer_id,)
    ).fetchone()

    if not row:
        api("answerCallbackQuery", {
            "callback_query_id": callback_id,
            "text": "Предложение не найдено."
        })
        return

    recipient, status = row

    if user_id != recipient:
        api("answerCallbackQuery", {
            "callback_query_id": callback_id,
            "text": "Это предложение адресовано другому пользователю.",
            "show_alert": "true"
        })
        return

    if status != "pending":
        api("answerCallbackQuery", {
            "callback_query_id": callback_id,
            "text": "На это предложение уже ответили."
        })
        return

    new_status = "accepted" if action == "accept" else "declined"
    db.execute(
        "UPDATE offers SET status = ? WHERE id = ?",
        (new_status, offer_id)
    )
    db.commit()

    answer = "Принято" if action == "accept" else "Отклонено"

    api("answerCallbackQuery", {
        "callback_query_id": callback_id,
        "text": answer
    })

    api("editMessageReplyMarkup", {
        "chat_id": chat_id,
        "message_id": message_id,
        "reply_markup": json.dumps({"inline_keyboard": []})
    })

    send(chat_id, f"Твой ответ: <b>{answer}</b>.")

    for admin in ADMIN_IDS:
        try:
            send(
                admin,
                f"Получатель ответил на предложение #{offer_id}: "
                f"<b>{answer}</b>."
            )
        except Exception:
            pass

def main():
    print("NFT Offer Bot запущен.")
    offset = 0

    while True:
        try:
            updates = api("getUpdates", {
                "offset": offset,
                "timeout": 30,
                "allowed_updates": json.dumps(["message", "callback_query"])
            })

            for update in updates:
                offset = update["update_id"] + 1
                try:
                    if "message" in update:
                        handle_message(update["message"])
                    elif "callback_query" in update:
                        handle_callback(update["callback_query"])
                except Exception as e:
                    print("Ошибка обработки:", str(e))

        except KeyboardInterrupt:
            print("\nБот остановлен.")
            break
        except Exception as e:
            print("Ошибка соединения:", str(e))
            time.sleep(5)

if __name__ == "__main__":
    main()
PY
