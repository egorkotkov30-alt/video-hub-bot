
import os
import sqlite3
import random

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton
)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN or not ADMIN_ID:
    raise RuntimeError("BOT_TOKEN or ADMIN_ID is missing")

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

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);
""")

# Начальные категории
for name in [
    "🎮 Игры", "😂 Юмор", "🎓 Обучение",
    "⚽ Спорт", "🎬 Развлечения", "🎵 Музыка"
]:
    db.execute(
        "INSERT OR IGNORE INTO categories (name) VALUES (?)",
        (name,)
    )

# Добавляем категории, которые уже встречаются в старых видео
for row in db.execute(
    "SELECT DISTINCT category FROM videos"
).fetchall():
    db.execute(
        "INSERT OR IGNORE INTO categories (name) VALUES (?)",
        (row["category"],)
    )

db.commit()

# Временные состояния пользователей
actions = {}
searching = set()
awaiting_upload = set()


def is_admin(uid):
    return uid == ADMIN_ID


def button(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def back_button(data="admin"):
    return [button("⬅️ Назад", data)]


def menu(uid):
    buttons = [
        [button("📂 Категории", "categories")],
        [button("🔥 Рекомендации", "recommend")],
        [button("🔍 Поиск", "search")],
        [button("❤️ Избранное", "favorites")],
        [button("🕘 История", "history")]
    ]

    if is_admin(uid):
        buttons.append([button("⚙️ Админ-панель", "admin")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def admin_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [button("🎬 Управление видео", "admin:videos")],
        [button("📂 Управление категориями", "admin:cats")],
        [button("🏠 Главное меню", "home")]
    ])


def category_keyboard(prefix="admin:cats"):
    rows = db.execute(
        "SELECT id, name FROM categories ORDER BY name"
    ).fetchall()

    buttons = [
        [button(row["name"], f"{prefix}:{row['id']}")]
        for row in rows
    ]

    buttons.append([button("⬅️ Назад", "admin")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def video_keyboard(video_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [button("✏️ Изменить название", f"admin:title:{video_id}")],
        [button("📝 Изменить описание", f"admin:desc:{video_id}")],
        [button("📂 Переместить категорию", f"admin:move:{video_id}")],
        [button("🗑 Удалить видео", f"admin:delete:{video_id}")],
        [button("⬅️ К списку видео", "admin:videos")]
    ])


def delete_video(video_id):
    db.execute("DELETE FROM favorites WHERE video_id=?", (video_id,))
    db.execute("DELETE FROM history WHERE video_id=?", (video_id,))
    db.execute("DELETE FROM videos WHERE id=?", (video_id,))
    db.commit()


async def show_video(callback, video_id):
    video = db.execute(
        "SELECT * FROM videos WHERE id=?", (video_id,)
    ).fetchone()

    if not video:
        await callback.answer("Видео не найдено", show_alert=True)
        return

    db.execute(
        "INSERT INTO history (user_id, video_id) VALUES (?, ?)",
        (callback.from_user.id, video_id)
    )
    db.commit()

    await callback.message.answer_video(
        video["file_id"],
        caption=(
            f"🎬 {video['title']}\n"
            f"📂 {video['category']}\n"
            f"{video['description'] or ''}"
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("❤️ Избранное", f"fav:{video_id}")],
            [button("🏠 Меню", "home")]
        ])
    )
    await callback.answer()


# Главное меню
@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "🎬 Добро пожаловать в Video Hub!",
        reply_markup=menu(message.from_user.id)
    )


# Админ-панель
@dp.callback_query(F.data == "admin")
async def admin(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.message.edit_text(
        "⚙️ Админ-панель\n\nВыбери раздел:",
        reply_markup=admin_menu()
    )
    await callback.answer()


# Управление видео
@dp.callback_query(F.data == "admin:videos")
async def admin_videos(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    rows = db.execute(
        "SELECT id, title FROM videos ORDER BY id DESC LIMIT 30"
    ).fetchall()

    buttons = [
        [button(row["title"][:50], f"admin:v:{row['id']}")]
        for row in rows
    ]

    buttons.append([button("➕ Добавить видео", "admin:upload")])
    buttons.append([button("⬅️ Назад", "admin")])

    await callback.message.edit_text(
        f"🎬 Управление видео\nВсего видео: {db.execute('SELECT COUNT(*) FROM videos').fetchone()[0]}\n\n"
        + ("Выбери видео:" if rows else "Видео пока нет."),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


# Добавление видео
@dp.callback_query(F.data == "admin:upload")
async def admin_upload(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    awaiting_upload.add(callback.from_user.id)

    await callback.message.answer(
        "📤 Отправь видео с подписью в формате:\n\n"
        "Название | Категория | Описание\n\n"
        "Например:\n"
        "Мой ролик | Игры | Короткое описание"
    )
    await callback.answer()


@dp.message(F.video)
async def upload(message: Message):
    uid = message.from_user.id

    if not is_admin(uid):
        return

    if uid not in awaiting_upload:
        await message.answer(
            "Чтобы добавить видео, открой админ-панель → Управление видео → Добавить видео."
        )
        return

    if not message.caption:
        await message.answer(
            "Добавь подпись: Название | Категория | Описание"
        )
        return

    parts = message.caption.split("|", 2)

    if len(parts) < 2:
        await message.answer("Неверный формат подписи.")
        return

    title = parts[0].strip()
    category = parts[1].strip()
    description = parts[2].strip() if len(parts) > 2 else ""

    if not title or not category:
        await message.answer("Название и категория обязательны.")
        return

    db.execute(
        "INSERT OR IGNORE INTO categories (name) VALUES (?)",
        (category,)
    )

    db.execute(
        """INSERT INTO videos (title, category, description, file_id)
        VALUES (?, ?, ?, ?)""",
        (title, category, description, message.video.file_id)
    )
    db.commit()

    awaiting_upload.discard(uid)

    await message.answer(
        f"✅ Видео добавлено!\n\n"
        f"🎬 {title}\n📂 {category}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("🎬 К видео", "admin:videos")],
            [button("🏠 Админ-панель", "admin")]
        ])
    )


# Карточка видео в админ-панели
@dp.callback_query(F.data.startswith("admin:v:"))
async def admin_video(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    vid = int(callback.data.split(":")[2])

    row = db.execute(
        "SELECT * FROM videos WHERE id=?", (vid,)
    ).fetchone()

    if not row:
        await callback.answer("Видео не найдено", show_alert=True)
        return

    await callback.message.edit_text(
        f"🎬 {row['title']}\n"
        f"📂 Категория: {row['category']}\n"
        f"📝 Описание: {row['description'] or 'Нет описания'}\n"
        f"🆔 ID: {row['id']}\n\n"
        "Что изменить?",
        reply_markup=video_keyboard(vid)
    )
    await callback.answer()


# Изменение названия и описания
@dp.callback_query(F.data.startswith("admin:title:"))
async def edit_title(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    vid = int(callback.data.split(":")[2])
    actions[callback.from_user.id] = ("title", vid)

    await callback.message.answer("✏️ Напиши новое название видео:")
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:desc:"))
async def edit_description(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    vid = int(callback.data.split(":")[2])
    actions[callback.from_user.id] = ("description", vid)

    await callback.message.answer("📝 Напиши новое описание видео:")
    await callback.answer()


# Перемещение видео
@dp.callback_query(F.data.startswith("admin:move:"))
async def move_video(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    vid = int(callback.data.split(":")[2])

    rows = db.execute(
        "SELECT id, name FROM categories ORDER BY name"
    ).fetchall()

    buttons = [
        [button(row["name"], f"admin:target:{vid}:{row['id']}")]
        for row in rows
    ]
    buttons.append([button("⬅️ Назад", f"admin:v:{vid}")])

    await callback.message.edit_text(
        "📂 Выбери новую категорию:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:target:"))
async def move_video_target(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    _, _, vid, cid = callback.data.split(":")
    vid, cid = int(vid), int(cid)

    video_row = db.execute(
        "SELECT id FROM videos WHERE id=?", (vid,)
    ).fetchone()
    category_row = db.execute(
        "SELECT name FROM categories WHERE id=?", (cid,)
    ).fetchone()

    if not video_row or not category_row:
        await callback.answer("Видео или категория не найдены")
        return

    db.execute(
        "UPDATE videos SET category=? WHERE id=?",
        (category_row["name"], vid)
    )
    db.commit()

    await callback.message.edit_text(
        f"✅ Видео перемещено в «{category_row['name']}».",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("🎬 К видео", f"admin:v:{vid}")],
            [button("📋 Список видео", "admin:videos")]
        ])
    )
    await callback.answer()


# Удаление видео с подтверждением
@dp.callback_query(F.data.startswith("admin:delete:"))
async def delete_video_confirm(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    vid = int(callback.data.split(":")[2])

    row = db.execute(
        "SELECT title FROM videos WHERE id=?", (vid,)
    ).fetchone()

    if not row:
        await callback.answer("Видео не найдено")
        return

    await callback.message.edit_text(
        f"🗑 Удалить видео «{row['title']}»?\n"
        "Оно также исчезнет из избранного и истории.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("✅ Да, удалить", f"admin:confirmdel:{vid}")],
            [button("❌ Отмена", f"admin:v:{vid}")]
        ])
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:confirmdel:"))
async def delete_video_done(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    vid = int(callback.data.split(":")[2])
    delete_video(vid)

    await callback.message.edit_text(
        "✅ Видео удалено.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("🎬 К списку видео", "admin:videos")],
            [button("🏠 Админ-панель", "admin")]
        ])
    )
    await callback.answer()


# Управление категориями
@dp.callback_query(F.data == "admin:cats")
async def admin_categories(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    rows = db.execute(
        """SELECT c.id, c.name, COUNT(v.id) AS total
        FROM categories c
        LEFT JOIN videos v ON v.category=c.name
        GROUP BY c.id ORDER BY c.name"""
    ).fetchall()

    buttons = [
        [button(
            f"📂 {row['name']} ({row['total']})",
            f"admin:cat:{row['id']}"
        )]
        for row in rows
    ]

    buttons.append([button("➕ Добавить категорию", "admin:addcat")])
    buttons.append([button("⬅️ Назад", "admin")])

    await callback.message.edit_text(
        "📂 Управление категориями:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data == "admin:addcat")
async def add_category(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    actions[callback.from_user.id] = ("addcat", None)

    await callback.message.answer(
        "➕ Напиши название новой категории:"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:cat:"))
async def category_card(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    cid = int(callback.data.split(":")[2])

    row = db.execute(
        "SELECT * FROM categories WHERE id=?", (cid,)
    ).fetchone()

    if not row:
        await callback.answer("Категория не найдена")
        return

    total = db.execute(
        "SELECT COUNT(*) FROM videos WHERE category=?",
        (row["name"],)
    ).fetchone()[0]

    await callback.message.edit_text(
        f"📂 {row['name']}\n"
        f"🎬 Видео: {total}\n\n"
        "Выбери действие:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("✏️ Переименовать", f"admin:renamе:{cid}")],
            [button("🗑 Удалить", f"admin:delcat:{cid}")],
            [button("⬅️ Назад", "admin:cats")]
        ])
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:renamе:"))
async def rename_category(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    cid = int(callback.data.split(":")[2])
    actions[callback.from_user.id] = ("renamecat", cid)

    await callback.message.answer(
        "✏️ Напиши новое название категории:"
    )
    await callback.answer()


# Удаление категории
@dp.callback_query(F.data.startswith("admin:delcat:"))
async def delete_category(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    cid = int(callback.data.split(":")[2])

    row = db.execute(
        "SELECT * FROM categories WHERE id=?", (cid,)
    ).fetchone()

    if not row:
        await callback.answer("Категория не найдена")
        return

    total = db.execute(
        "SELECT COUNT(*) FROM videos WHERE category=?",
        (row["name"],)
    ).fetchone()[0]

    if total == 0:
        db.execute("DELETE FROM categories WHERE id=?", (cid,))
        db.commit()

        await callback.message.edit_text(
            "✅ Пустая категория удалена.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [button("📂 Категории", "admin:cats")],
                [button("🏠 Админ-панель", "admin")]
            ])
        )
        await callback.answer()
        return

    actions[callback.from_user.id] = ("deletecat", cid)

    await callback.message.edit_text(
        f"В категории «{row['name']}» находится {total} видео.\n\n"
        "Что сделать с видео?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("📂 Перенести в другую категорию", f"admin:transfer:{cid}")],
            [button("🗑 Удалить все видео", f"admin:delall:{cid}")],
            [button("❌ Отмена", "admin:cats")]
        ])
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:transfer:"))
async def transfer_category(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    cid = int(callback.data.split(":")[2])

    rows = db.execute(
        "SELECT id, name FROM categories WHERE id!=? ORDER BY name",
        (cid,)
    ).fetchall()

    buttons = [
        [button(row["name"], f"admin:transferto:{cid}:{row['id']}")]
        for row in rows
    ]

    buttons.append([button("⬅️ Назад", f"admin:delcat:{cid}")])

    await callback.message.edit_text(
        "Выбери категорию, куда перенести видео:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:transferto:"))
async def transfer_category_done(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    _, _, source, target = callback.data.split(":")
    source, target = int(source), int(target)

    source_row = db.execute(
        "SELECT name FROM categories WHERE id=?", (source,)
    ).fetchone()
    target_row = db.execute(
        "SELECT name FROM categories WHERE id=?", (target,)
    ).fetchone()

    if not source_row or not target_row:
        await callback.answer("Категория не найдена")
        return

    db.execute(
        "UPDATE videos SET category=? WHERE category=?",
        (target_row["name"], source_row["name"])
    )
    db.execute("DELETE FROM categories WHERE id=?", (source,))
    db.commit()

    await callback.message.edit_text(
        f"✅ Видео перенесены в «{target_row['name']}».\n"
        "Старая категория удалена.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("📂 Категории", "admin:cats")],
            [button("🏠 Админ-панель", "admin")]
        ])
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:delall:"))
async def delete_category_videos(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    cid = int(callback.data.split(":")[2])

    row = db.execute(
        "SELECT name FROM categories WHERE id=?", (cid,)
    ).fetchone()

    if not row:
        await callback.answer("Категория не найдена")
        return

    await callback.message.edit_text(
        f"⚠️ Удалить все видео из «{row['name']}»?\n"
        "Это действие нельзя отменить.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("✅ Да, удалить всё", f"admin:reallydel:{cid}")],
            [button("❌ Отмена", "admin:cats")]
        ])
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("admin:reallydel:"))
async def really_delete_category(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("Нет доступа", show_alert=True)
        return

    cid = int(callback.data.split(":")[2])

    row = db.execute(
        "SELECT name FROM categories WHERE id=?", (cid,)
    ).fetchone()

    if not row:
        await callback.answer("Категория не найдена")
        return

    videos = db.execute(
        "SELECT id FROM videos WHERE category=?", (row["name"],)
    ).fetchall()

    for video in videos:
        delete_video(video["id"])

    db.execute("DELETE FROM categories WHERE id=?", (cid,))
    db.commit()

    await callback.message.edit_text(
        "✅ Категория и её видео удалены.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [button("📂 Категории", "admin:cats")],
            [button("🏠 Админ-панель", "admin")]
        ])
    )
    await callback.answer()


# Поиск
@dp.callback_query(F.data == "search")
async def search(callback: CallbackQuery):
    searching.add(callback.from_user.id)
    await callback.message.answer("🔍 Напиши название или категорию видео:")
    await callback.answer()


# Обработка текстовых ответов
@dp.message(F.text)
async def text_handler(message: Message):
    uid = message.from_user.id
    text = message.text.strip()

    if uid in actions and is_admin(uid):
        action, item_id = actions.pop(uid)

        if not text or len(text) > 100:
            await message.answer("Название слишком длинное или пустое.")
            return

        if action == "addcat":
            try:
                db.execute(
                    "INSERT INTO categories (name) VALUES (?)",
                    (text,)
                )
                db.commit()
                await message.answer(
                    f"✅ Категория «{text}» создана.",
                    reply_markup=admin_menu()
                )
            except sqlite3.IntegrityError:
                await message.answer("Такая категория уже существует.")

        elif action == "renamecat":
            old = db.execute(
                "SELECT name FROM categories WHERE id=?", (item_id,)
            ).fetchone()

            if not old:
                await message.answer("Категория не найдена.")
                return

            try:
                db.execute(
                    "UPDATE videos SET category=? WHERE category=?",
                    (text, old["name"])
                )
                db.execute(
                    "UPDATE categories SET name=? WHERE id=?",
                    (text, item_id)
                )
                db.commit()
                await message.answer(
                    f"✅ Категория переименована в «{text}».",
                    reply_markup=admin_menu()
                )
            except sqlite3.IntegrityError:
                await message.answer("Такая категория уже существует.")

        elif action == "title":
            db.execute(
                "UPDATE videos SET title=? WHERE id=?",
                (text, item_id)
            )
            db.commit()
            await message.answer("✅ Название изменено.")

        elif action == "description":
            db.execute(
                "UPDATE videos SET description=? WHERE id=?",
                (text, item_id)
            )
            db.commit()
            await message.answer("✅ Описание изменено.")

        return

    if uid in searching:
        searching.discard(uid)

        rows = db.execute(
            """SELECT id, title FROM videos
            WHERE title LIKE ? OR category LIKE ?
            LIMIT 20""",
            (f"%{text}%", f"%{text}%")
        ).fetchall()

        buttons = [
            [button(row["title"], f"video:{row['id']}")]
            for row in rows
        ]
        buttons.append([button("🏠 Меню", "home")])

        await message.answer(
            "🔍 Результаты:" if rows else "Ничего не найдено.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
        )


# Категории для пользователей
@dp.callback_query(F.data == "categories")
async def categories(callback: CallbackQuery):
    rows = db.execute(
        "SELECT id, name FROM categories ORDER BY name"
    ).fetchall()

    buttons = [
        [button(row["name"], f"cat:{row['id']}")]
        for row in rows
    ]
    buttons.append([button("🏠 Меню", "home")])

    await callback.message.edit_text(
        "📂 Выбери категорию:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("cat:"))
async def category(callback: CallbackQuery):
    cid = int(callback.data.split(":")[1])

    row = db.execute(
        "SELECT name FROM categories WHERE id=?", (cid,)
    ).fetchone()

    if not row:
        await callback.answer("Категория не найдена")
        return

    videos = db.execute(
        "SELECT id, title FROM videos WHERE category=?",
        (row["name"],)
    ).fetchall()

    buttons = [
        [button(v["title"], f"video:{v['id']}")]
        for v in videos
    ]
    buttons.append([button("🏠 Меню", "home")])

    await callback.message.edit_text(
        f"📂 {row['name']}\n\n"
        + ("Выбери видео:" if videos else "Пока нет видео."),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("video:"))
async def video(callback: CallbackQuery):
    await show_video(callback, int(callback.data.split(":")[1]))


# Избранное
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
        [button(row["title"], f"video:{row['id']}")]
        for row in rows
    ]
    buttons.append([button("🏠 Меню", "home")])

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


@dp.callback_query(F.data == "home")
async def home(callback: CallbackQuery):
    uid = callback.from_user.id
    searching.discard(uid)
    awaiting_upload.discard(uid)
    actions.pop(uid, None)

    await callback.message.edit_text(
        "🎬 VIDEO HUB",
        reply_markup=menu(uid)
    )
    await callback.answer()


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
