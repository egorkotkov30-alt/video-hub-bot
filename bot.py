
import os
import sqlite3
import asyncio
import random

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton
)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing")

bot = Bot(token=TOKEN)
dp = Dispatcher()

db = sqlite3.connect("video_hub.db")
db.row_factory = sqlite3.Row

db.executescript("""
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT,
    file_id TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS favorites (
    user_id INTEGER,
    video_id INTEGER,
    UNIQUE(user_id, video_id)
);

CREATE TABLE IF NOT EXISTS history (
    user_id INTEGER,
    video_id INTEGER,
    viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
""")
db.commit()


def menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="📂 Категории", callback_data="categories")],
        [InlineKeyboardButton(
            text="🔥 Рекомендации", callback_data="recommend")],
        [InlineKeyboardButton(
            text="🔍 Поиск", callback_data="search")],
        [InlineKeyboardButton(
            text="❤️ Избранное", callback_data="favorites")],
        [InlineKeyboardButton(
            text="🕘 История", callback_data="history")]
    ])


@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "🎬 Добро пожаловать в Video Hub!",
        reply_markup=menu()
    )


@dp.message(F.video)
async def upload(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    if not message.caption:
        await message.answer(
            "Формат подписи: Название | Категория | Описание"
        )
        return

    parts = message.caption.split("|", 2)
    if len(parts) < 2:
        await message.answer("Неверный формат.")
        return

    title, category = parts[0].strip(), parts[1].strip()
    description = parts[2].strip() if len(parts) > 2 else ""

    if not title or not category:
        await message.answer("Название и категория обязательны.")
        return

    db.execute(
        """INSERT INTO videos
        (title, category, description, file_id)
        VALUES (?, ?, ?, ?)""",
        (title, category, description, message.video.file_id)
    )
    db.commit()

    await message.answer(f"✅ Добавлено: {title}")


async def show_video(callback, video_id):
    video = db.execute(
        "SELECT * FROM videos WHERE id=?", (video_id,)
    ).fetchone()

    if not video:
        await callback.answer("Видео не найдено", show_alert=True)
        return

    uid = callback.from_user.id

    db.execute(
        "INSERT INTO history (user_id, video_id) VALUES (?, ?)",
        (uid, video_id)
    )
    db.commit()

    await callback.message.answer_video(
        video["file_id"],
        caption=f"🎬 {video['title']}\n📂 {video['category']}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="❤️ Избранное",
                callback_data=f"fav:{video_id}")],
            [InlineKeyboardButton(
                text="🏠 Меню", callback_data="home")]
        ])
    )
    await callback.answer()


@dp.callback_query(F.data == "categories")
async def categories(callback: CallbackQuery):
    rows = db.execute(
        "SELECT DISTINCT category FROM videos ORDER BY category"
    ).fetchall()

    buttons = [
        [InlineKeyboardButton(
            text=r["category"],
            callback_data=f"cat:{r['category']}"
        )] for r in rows
    ]

    buttons.append([InlineKeyboardButton(
        text="🏠 Меню", callback_data="home")])

    await callback.message.edit_text(
        "📂 Категории:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("cat:"))
async def category(callback: CallbackQuery):
    name = callback.data[4:]

    rows = db.execute(
        "SELECT id, title FROM videos WHERE category=?",
        (name,)
    ).fetchall()

    buttons = [
        [InlineKeyboardButton(
            text=r["title"], callback_data=f"video:{r['id']}"
        )] for r in rows
    ]

    buttons.append([InlineKeyboardButton(
        text="🏠 Меню", callback_data="home")])

    await callback.message.edit_text(
        f"📂 {name}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("video:"))
async def video(callback: CallbackQuery):
    await show_video(callback, int(callback.data.split(":")[1]))


@dp.callback_query(F.data.startswith("fav:"))
async def favorite(callback: CallbackQuery):
    vid = int(callback.data.split(":")[1])
    uid = callback.from_user.id

    exists = db.execute(
        "SELECT 1 FROM favorites WHERE user_id=? AND video_id=?",
        (uid, vid)
    ).fetchone()

    if exists:
        db.execute(
            "DELETE FROM favorites WHERE user_id=? AND video_id=?",
            (uid, vid)
        )
        text = "Удалено из избранного"
    else:
        db.execute(
            "INSERT OR IGNORE INTO favorites VALUES (?, ?)",
            (uid, vid)
        )
        text = "Добавлено в избранное ❤️"

    db.commit()
    await callback.answer(text)


async def collection(callback, sql, empty):
    rows = db.execute(sql, (callback.from_user.id,)).fetchall()

    buttons = [
        [InlineKeyboardButton(
            text=r["title"], callback_data=f"video:{r['id']}"
        )] for r in rows
    ]

    buttons.append([InlineKeyboardButton(
        text="🏠 Меню", callback_data="home")])

    await callback.message.edit_text(
        empty if not rows else "🎬 Выбери видео:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data == "favorites")
async def favorites(callback: CallbackQuery):
    await collection(
        callback,
        """SELECT DISTINCT v.id, v.title FROM videos v
        JOIN favorites f ON v.id=f.video_id
        WHERE f.user_id=?""",
        "❤️ Избранное пусто."
    )


@dp.callback_query(F.data == "history")
async def history(callback: CallbackQuery):
    await collection(
        callback,
        """SELECT v.id, v.title FROM videos v
        JOIN history h ON v.id=h.video_id
        WHERE h.user_id=?
        GROUP BY v.id ORDER BY MAX(h.viewed_at) DESC""",
        "🕘 История пока пуста."
    )


@dp.callback_query(F.data == "recommend")
async def recommend(callback: CallbackQuery):
    rows = db.execute(
        """SELECT * FROM videos
        WHERE id NOT IN (
            SELECT video_id FROM history WHERE user_id=?
        )""",
        (callback.from_user.id,)
    ).fetchall()

    if not rows:
        rows = db.execute("SELECT * FROM videos").fetchall()

    if not rows:
        await callback.answer("Библиотека пока пуста", show_alert=True)
        return

    await show_video(callback, random.choice(rows)["id"])


@dp.callback_query(F.data == "search")
async def search(callback: CallbackQuery):
    await callback.message.answer("Напиши название или категорию видео.")
    await callback.answer()


@dp.message(F.text)
async def search_results(message: Message):
    query = message.text.strip()

    rows = db.execute(
        """SELECT id, title FROM videos
        WHERE title LIKE ? OR category LIKE ? LIMIT 20""",
        (f"%{query}%", f"%{query}%")
    ).fetchall()

    buttons = [
        [InlineKeyboardButton(
            text=r["title"], callback_data=f"video:{r['id']}"
        )] for r in rows
    ]

    buttons.append([InlineKeyboardButton(
        text="🏠 Меню", callback_data="home")])

    await message.answer(
        "🔍 Результаты:" if rows else "Ничего не найдено.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )


@dp.callback_query(F.data == "home")
async def home(callback: CallbackQuery):
    await callback.message.edit_text(
        "🎬 VIDEO HUB", reply_markup=menu()
    )
    await callback.answer()


async def main():
    if not ADMIN_ID:
        raise RuntimeError("ADMIN_ID is missing")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
