import csv
import json
from datetime import datetime
from pathlib import Path

import aiohttp
import pytz
from aiogram import Bot, Dispatcher, types, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import config

# === Инициализация бота ===
bot = Bot(token=config.bot.token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
router = Router()
dp.include_router(router)

RESULTS_FILE = Path(config.files.results)
USER_PROGRESS_FILE = Path(config.files.user_progress)

# === Создаём папку data если не существует ===
RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)

# === Проверяем и создаём results.csv ===
if not RESULTS_FILE.exists():
    with open(RESULTS_FILE, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Дата", "User ID", "Имя", "Вопрос", "Ответ", "Результат"])

# === Пользователи и прогресс ===
if USER_PROGRESS_FILE.exists():
    with open(USER_PROGRESS_FILE, "r", encoding="utf-8") as f:
        user_data = json.load(f)
else:
    user_data = {}


# === Сохранение прогресса ===
def save_progress():
    with open(USER_PROGRESS_FILE, "w", encoding="utf-8") as f:
        json.dump(user_data, f, ensure_ascii=False, indent=2)


# === Команды ===
@router.message(Command("start"))
async def start(message: types.Message):
    keyboard = types.ReplyKeyboardMarkup(
        keyboard=[[types.KeyboardButton(text="🇷🇺 Русский"), types.KeyboardButton(text="🇺🇿 O‘zbekcha")]],
        resize_keyboard=True
    )
    await message.answer("Выберите язык / Tilni tanlang:", reply_markup=keyboard)


@router.message(Command("help"))
async def help_cmd(message: types.Message):
    text = (
        "📚 Команды бота:\n"
        "/start — выбрать язык\n"
        "/exportfile — получить файл с результатами (только админ)\n"
        "/test — отправить вопрос вручную (только админ)\n"
        "/help — справка\n\n"
        "❓ Каждый день бот отправляет 1 вопрос викторины в 09:00 по Ташкенту.\n"
        "Bot har kuni Toshkent vaqti bilan soat 09:00 da 1 ta viktorina savolini yuboradi."
    )
    await message.answer(text)


@router.message(Command("exportfile"))
async def export_results(message: types.Message):
    if message.from_user.id != config.bot.admin_id:
        await message.answer("⛔ У вас нет доступа к этой команде.")
        return
    await message.answer_document(types.FSInputFile(str(RESULTS_FILE)))


# === Команда /test (только для админа) ===
@router.message(Command("test"))
async def test_question(message: types.Message):
    if message.from_user.id != config.bot.admin_id:
        await message.answer("⛔ У вас нет доступа к этой команде.")
        return

    await message.answer("🚀 Тестовая отправка вопросов всем пользователям запущена...")
    await scheduled_daily_question()
    await message.answer("✅ Тестовая рассылка завершена.")


# === Выбор языка ===
@router.message(F.text.in_(["🇷🇺 Русский", "🇺🇿 O‘zbekcha"]))
async def choose_lang(message: types.Message):
    user_id = str(message.from_user.id)
    lang = "ru" if message.text == "🇷🇺 Русский" else "uz"

    if user_id not in user_data:
        user_data[user_id] = {
            "lang": lang,
            "current_index": 0
        }
    else:
        user_data[user_id]["lang"] = lang

    save_progress()
    msg = "✅ Язык сохранён! Отправляю вам первый вопрос..." if lang == "ru" else "✅ Til saqlandi! Sizga birinchi savol yuborilmoqda..."
    await message.answer(msg)


async def fetch_question_from_api():
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(config.api.base_url) as response:
                if response.status == 200:
                    data = await response.json()

                    q = {
                        "question": data["question"],
                        "options": data["answers"],
                        "answer": data["right_answer_index"] + 1  # делаем 1-индексацию
                    }
                    return q
                else:
                    print(f"Ошибка загрузки API: {response.status}")
                    return None
    except Exception as e:
        print(f"Ошибка при запросе API: {e}")
        return None


# === Отправка вопроса пользователю с переносом текста для длинных вариантов ===
async def send_question(user_id):
    q = await fetch_question_from_api()
    if not q:
        await bot.send_message(user_id, "⚠️ Не удалось получить вопрос с сервера.")
        return

    user_data[user_id]["current_q"] = q
    save_progress()

    buttons = []
    for i, opt in enumerate(q["options"], start=1):
        # Если текст очень длинный, сокращаем и добавляем многоточие
        if len(opt) > 100:
            opt = opt[:97] + "…"

        # Telegram сам перенесёт длинные строки на несколько строк в кнопке
        buttons.append([InlineKeyboardButton(text=opt, callback_data=f"ans|{i}")])

    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await bot.send_message(user_id, q["question"], reply_markup=kb)


# === Проверка ответа ===
@router.callback_query(F.data.startswith("ans|"))
async def handle_answer(callback: types.CallbackQuery):
    user_id = str(callback.from_user.id)
    data = user_data[user_id]

    if "current_q" not in data:
        await callback.answer("Нет активного вопроса.")
        return

    q = data["current_q"]
    selected = int(callback.data.split("|")[1])
    correct = q["answer"]
    lang = data["lang"]
    correct_text = q["options"][correct - 1]

    if selected == correct:
        msg = "✅ Правильно!\nВикторина закончилась!" if lang == "ru" else "✅ To‘g‘ri!\nViktorina tugadi!"
    else:
        msg = (
            f"❌ Неправильно.\nПравильный ответ: {correct_text}\nВикторина закончилась!"
            if lang == "ru"
            else f"❌ Noto‘g‘ri.\nTo‘g‘ri javob: {correct_text}\nViktorina tugadi!"
        )

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(msg)

    with open(RESULTS_FILE, "a", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            user_id,
            callback.from_user.full_name,
            q["question"],
            q["options"][selected - 1],
            "✅" if selected == correct else "❌"
        ])

    del data["current_q"]
    data["current_index"] += 1
    save_progress()


# === Планировщик: отправка вопроса каждому пользователю в 9 утра ===
async def scheduled_daily_question():
    for user_id in user_data.keys():
        await send_question(user_id)


scheduler = AsyncIOScheduler(timezone=pytz.timezone(config.scheduler.timezone))
scheduler.add_job(
    scheduled_daily_question,
    "cron",
    hour=config.scheduler.daily_question.hour,
    minute=config.scheduler.daily_question.minute,
)


async def health_handler(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


async def on_startup(bot: Bot) -> None:
    # Устанавливаем вебхук
    await bot.set_webhook(config.webhook.url, secret_token=config.webhook.secret)
    scheduler.start()
    print("✅ Бот запущен и вебхук установлен")


async def on_shutdown(bot: Bot) -> None:
    # Удаляем вебхук
    await bot.delete_webhook()
    print("✅ Бот остановлен и вебхук удален")


# === Запуск бота ===
def main():
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    app = web.Application()
    app.router.add_get("/health", health_handler)

    webhook_requests_handler = SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=config.webhook.secret,
    )
    webhook_requests_handler.register(app, path=config.webhook.path)
    setup_application(app, dp, bot=bot)

    web.run_app(app, host=config.server.host, port=config.server.port)


if __name__ == "__main__":
    main()
