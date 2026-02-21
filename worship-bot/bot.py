"""
Telegram-бот для команд прославления.
Поддерживает несколько команд, песни, сеты, роли админа и участника.
"""

import os
import logging
from datetime import datetime

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

import database as db

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Токен из переменной окружения
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
if not BOT_TOKEN:
    raise ValueError("Установите переменную окружения BOT_TOKEN")

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
router = Router()


# --- FSM состояния ---

class CreateTeamStates(StatesGroup):
    waiting_name = State()

class JoinTeamStates(StatesGroup):
    waiting_code = State()

class AddSongStates(StatesGroup):
    waiting_title = State()
    waiting_author = State()
    waiting_bpm = State()
    waiting_link_original = State()
    waiting_link_chords = State()
    waiting_tonalities = State()
    waiting_tutorials = State()
    confirm = State()

class EditSongStates(StatesGroup):
    select_song = State()
    select_field = State()
    waiting_value = State()


class ViewSongStates(StatesGroup):
    """Поиск песен по названию (частичное совпадение)."""
    search = State()

class CreateSetStates(StatesGroup):
    waiting_name = State()
    waiting_date = State()
    add_songs = State()
    add_members = State()
    confirm = State()


class LeaveTeamStates(StatesGroup):
    """Покинуть команду: подтверждение и (для лидера) выбор нового админа."""
    confirm = State()
    select_new_admin = State()


class TeamAssignAdminStates(StatesGroup):
    """Назначить нового администратора команды."""
    select_member = State()


class TeamRemoveMemberStates(StatesGroup):
    """Исключить участника из команды."""
    select_member = State()


class TeamSpecialtyStates(StatesGroup):
    """Назначить специальность участнику."""
    select_member = State()
    select_specialty = State()


class PublishSetStates(StatesGroup):
    """Публикация сета: выбор последнего или поиск по дате."""
    waiting_date = State()


class EditSetStates(StatesGroup):
    """Редактирование сета: название, дата, добавление/удаление песен, порядок."""
    select_set = State()
    menu = State()
    waiting_name = State()
    waiting_date = State()
    add_song = State()   # поиск и добавление песни
    remove_song = State()
    reorder = State()   # ввод нового порядка


# --- Клавиатуры ---

def main_menu_kb(has_team: bool, is_admin: bool):
    """Главное меню — 4 раздела (или создание/вступление в команду)."""
    buttons = []
    if not has_team:
        buttons.append([InlineKeyboardButton(text="Создать команду", callback_data="create_team")])
        buttons.append([InlineKeyboardButton(text="Вступить в команду", callback_data="join_team")])
    else:
        buttons.append([InlineKeyboardButton(text="🎵 Работа с песнями", callback_data="menu_songs")])
        buttons.append([InlineKeyboardButton(text="📅 Работа с сетами", callback_data="menu_sets")])
        buttons.append([InlineKeyboardButton(text="👥 Работа с командой", callback_data="menu_team")])
    buttons.append([InlineKeyboardButton(text="❓ Помощь", callback_data="help")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def songs_menu_kb():
    """Подменю: работа с песнями."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Создать песню", callback_data="add_song")],
        [InlineKeyboardButton(text="✏️ Редактировать песню", callback_data="edit_song")],
        [InlineKeyboardButton(text="📋 Просмотреть песни", callback_data="view_songs")],
        [InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_to_menu")]
    ])


def sets_menu_kb(is_admin: bool):
    """Подменю: работа с сетами (админ — создание/редактирование/публикация, все — просмотр)."""
    buttons = []
    if is_admin:
        buttons.append([InlineKeyboardButton(text="➕ Создать сет", callback_data="create_set")])
        buttons.append([InlineKeyboardButton(text="✏️ Редактировать сет", callback_data="edit_set")])
        buttons.append([InlineKeyboardButton(text="📤 Опубликовать сет", callback_data="publish_set")])
    buttons.append([InlineKeyboardButton(text="📑 Просмотреть сеты", callback_data="view_sets")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_to_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# Порядок специальностей при выводе участников сета (только задействованные, в этом порядке)
SPECIALTIES_ORDER = (
    "Вокал", "Бэк-вокал", "Клавиши", "Пэда", "Аккустика", "Электро", "Бас",
    "Ударные", "Скрипка", "Виолончель", "Звук в зале"
)

def team_menu_kb(is_admin: bool):
    """Подменю: работа с командой (всем — выход, админам — назначить админа, удалить участника, специальности)."""
    buttons = []
    buttons.append([InlineKeyboardButton(text="🚪 Выйти из команды", callback_data="leave_team")])
    if is_admin:
        buttons.append([InlineKeyboardButton(text="👤 Назначить администратора", callback_data="team_assign_admin")])
        buttons.append([InlineKeyboardButton(text="🗑 Удалить участника", callback_data="team_remove_member")])
        buttons.append([InlineKeyboardButton(text="🎵 Специальности участников", callback_data="team_specialties")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_to_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def skip_kb():
    """Только кнопка Пропустить (без Готово)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Пропустить", callback_data="skip")]
    ])


def skip_back_kb():
    """Пропустить + Назад (без Готово)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Пропустить", callback_data="skip")],
        [InlineKeyboardButton(text="Назад", callback_data="back")],
        [InlineKeyboardButton(text="Отмена", callback_data="cancel")]
    ])


def cancel_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Отмена", callback_data="cancel")]
    ])


def cancel_back_kb():
    """Отмена + Назад (для шагов с возможностью вернуться)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Назад", callback_data="back")],
        [InlineKeyboardButton(text="Отмена", callback_data="cancel")]
    ])


# --- Хелперы ---

def get_user_context_sync(telegram_id: int, username: str = None, first_name: str = None) -> tuple:
    """Возвращает (team, is_admin). Синхронная версия."""
    db.ensure_user(telegram_id, username, first_name)
    team = db.get_user_team(telegram_id)
    is_admin = db.is_team_admin(telegram_id) if team else False
    return team, is_admin


async def get_user_context(event) -> tuple:
    """Возвращает (team, is_admin). event — Message или CallbackQuery (from_user — кто взаимодействует)."""
    user = event.from_user
    return get_user_context_sync(user.id, user.username, user.first_name)


def format_song(song: dict) -> str:
    """Форматирование песни для отображения — все поля из словаря песни."""
    lines = [f"🎵 <b>{song.get('title', '—')}</b>"]
    if song.get("author"):
        lines.append(f"Автор: {song['author']}")
    if song.get("bpm") is not None:
        lines.append(f"BPM: {song['bpm']}")
    if song.get("link_original"):
        lines.append(f"Оригинал: {song['link_original']}")
    if song.get("link_chords"):
        lines.append(f"Аккорды: {song['link_chords']}")
    if song.get("tonalities"):
        lines.append("Тональности:")
        for t in song["tonalities"]:
            lines.append(f"  • {t['key']}" + (f" ({t['comment']})" if t.get("comment") else ""))
    else:
        lines.append("Тональности: —")
    if song.get("tutorials"):
        lines.append("Туториалы:")
        for t in song["tutorials"]:
            lines.append(f"  • {t['instrument']}: {t['link']}")
    else:
        lines.append("Туториалы: —")
    return "\n".join(lines)


def format_set(s: dict) -> str:
    """Форматирование сета для отображения."""
    status_emoji = "✅" if s["status"] == "published" else "📝"
    lines = [f"{status_emoji} <b>{s['name']}</b>"]
    if s.get("performance_date"):
        lines.append(f"Дата: {s['performance_date']}")
    lines.append(f"Статус: {s['status']}")
    if s.get("songs"):
        lines.append("\nПесни:")
        for i, ss in enumerate(s["songs"], 1):
            ton = f" ({ss['tonality_key']})" if ss.get("tonality_key") else ""
            lines.append(f"  {i}. {ss['song_title']}{ton}")
    if s.get("members"):
        lines.append("\nУчастники:")
        by_specialty = {}
        for m in s["members"]:
            name = m.get("first_name") or m.get("username") or str(m.get("telegram_id"))
            spec = m.get("specialty") or "—"
            by_specialty.setdefault(spec, []).append(name)
        for spec in SPECIALTIES_ORDER:
            if spec in by_specialty:
                lines.append(f"  {spec} — {', '.join(by_specialty[spec])}")
        if "—" in by_specialty:
            lines.append(f"  Без специальности — {', '.join(by_specialty['—'])}")
    return "\n".join(lines)


# Дни недели и месяцы для friendly-даты (рус.)
_WEEKDAY_NAMES = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")
_MONTH_NAMES = ("", "января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")


def _friendly_date(date_str: str) -> str:
    """Преобразует дату вида 2026-02-25 в «Воскресенье, 25 февраля 2026»."""
    if not date_str:
        return "—"
    try:
        dt = datetime.strptime(date_str.strip()[:10], "%Y-%m-%d")
        wd = _WEEKDAY_NAMES[dt.weekday()]
        return f"{wd}, {dt.day} {_MONTH_NAMES[dt.month]} {dt.year}"
    except (ValueError, TypeError):
        return date_str


def format_set_for_notification(s: dict) -> str:
    """Текст уведомления: название, дата, список песен с тональностью и BPM."""
    lines = [
        "📢 <b>Новый сет опубликован!</b>",
        "",
        f"<b>Название:</b> {s.get('name', '—')}",
        f"<b>Дата:</b> {_friendly_date(s.get('performance_date') or '')}",
        "",
        "<b>Песни:</b>"
    ]
    for i, ss in enumerate(s.get("songs", []), 1):
        parts = []
        if ss.get("tonality_key"):
            k, c = ss["tonality_key"], ss.get("tonality_comment")
            parts.append(k + (f" — {c}" if c else ""))
        if ss.get("bpm") is not None:
            parts.append(f"BPM: {ss['bpm']}")
        extra = ", ".join(parts)
        ton = f" ({extra})" if extra else ""
        lines.append(f"{i}. {ss['song_title']}{ton}")
    return "\n".join(lines)


def _set_button_label(s: dict) -> str:
    """Подпись кнопки сета: ДД.ММ.ГГГГ - название."""
    pd = s.get("performance_date") or ""
    if pd:
        try:
            if len(str(pd)) >= 10 and str(pd)[4] == "-":
                d = datetime.strptime(str(pd)[:10], "%Y-%m-%d")
            else:
                d = datetime.strptime(str(pd)[:10], "%d.%m.%Y")
            pd = d.strftime("%d.%m.%Y")
        except (ValueError, TypeError):
            pd = str(pd)[:10]
    return f"{pd} - {s.get('name', '?')}"[:64]


def notification_song_buttons(songs: list, max_buttons: int = 25):
    """Кнопки под уведомлением: по одной на каждую песню (Telegram лимит ~25 кнопок в ряду/всего разумно)."""
    return [
        [InlineKeyboardButton(text=ss.get("song_title", "?")[:64], callback_data=f"notif_song_{ss['song_id']}")]
        for ss in (songs or [])[:max_buttons]
    ]


# --- Обработчики команд ---

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    """Команда /start — приветствие и главное меню."""
    await state.clear()
    team, is_admin = await get_user_context(message)
    text = "👋 Добро пожаловать в бота для команд прославления!\n\n"
    if team:
        text += f"Вы в команде <b>{team['name']}</b>.\n"
        if is_admin:
            text += "Ваша роль: администратор.\n"
        text += "\nВыберите раздел:"
    else:
        text += "У вас пока нет команды. Создайте новую или вступите по коду:"
    await message.answer(text, reply_markup=main_menu_kb(team is not None, is_admin), parse_mode="HTML")


@router.callback_query(F.data == "menu_songs")
async def menu_songs(callback: CallbackQuery, state: FSMContext):
    """Раздел «Работа с песнями»."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    if not team:
        await callback.message.edit_text("Сначала вступите в команду.", reply_markup=main_menu_kb(False, False))
        await callback.answer()
        return
    await callback.message.edit_text(
        "🎵 <b>Работа с песнями</b>\n\nСоздайте, редактируйте или просматривайте песни с поиском по названию.",
        reply_markup=songs_menu_kb(),
        parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "menu_sets")
async def menu_sets(callback: CallbackQuery, state: FSMContext):
    """Раздел «Работа с сетами»."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    if not team:
        await callback.message.edit_text("Сначала вступите в команду.", reply_markup=main_menu_kb(False, False))
        await callback.answer()
        return
    text = "📅 <b>Работа с сетами</b>\n\n"
    if is_admin:
        text += "Вы можете создавать, редактировать и публиковать сеты. Участники видят сеты и получают уведомления при публикации."
    else:
        text += "Просматривайте сеты и получайте уведомления при публикации."
    await callback.message.edit_text(text, reply_markup=sets_menu_kb(is_admin), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "menu_team")
async def menu_team(callback: CallbackQuery, state: FSMContext):
    """Раздел «Работа с командой»."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    if not team:
        await callback.message.edit_text("Сначала вступите в команду.", reply_markup=main_menu_kb(False, False))
        await callback.answer()
        return
    text = "👥 <b>Работа с командой</b>\n\nВыход из команды доступен всем. Администраторы могут назначать других админов и исключать участников (снять администратора нельзя)."
    await callback.message.edit_text(text, reply_markup=team_menu_kb(is_admin), parse_mode="HTML")
    await callback.answer()


@router.message(Command("help"))
@router.callback_query(F.data == "help")
async def cmd_help(event, state: FSMContext):
    """Команда /help — описание функций."""
    await state.clear()
    text = """<b>📖 Помощь по боту</b>

<b>Главное меню</b> — 4 раздела:

<b>1️⃣ Работа с песнями</b>
• Создать песню — название, автор, BPM, ссылки, тональности, туториалы
• Редактировать песню — выбор поля и сохранение (есть «Завершить редактирование» и «Назад»)
• Просмотреть песни — поиск по названию (частичное совпадение)

<b>2️⃣ Работа с сетами</b>
• Администраторы: создать сет (поиск песен по названию), редактировать черновик (название, дата), опубликовать
• Все: просматривать сеты, получать уведомления при публикации

<b>3️⃣ Работа с командой</b>
• Все: выйти из команды
• Администраторы: назначить другого администратора, исключить участника (главного админа снять нельзя)

<b>4️⃣ Помощь</b> — эта справка

<b>Команды:</b> /start — главное меню, /help — справка. Остальное через кнопки."""
    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, parse_mode="HTML")
        await event.answer()
    else:
        await event.answer(text, parse_mode="HTML")


# --- Создание команды ---

@router.callback_query(F.data == "create_team")
@router.message(Command("create_team"))
async def create_team_start(event, state: FSMContext):
    """Начало создания команды. При наличии команды — пользователь покинет её и создаст новую."""
    await state.clear()
    team, _ = await get_user_context(event)
    if team:
        text = f"Вы в команде <b>{team['name']}</b>. Создание новой команды = выход из текущей. Введите название новой команды:"
    else:
        text = "Введите название команды:"
    await state.set_state(CreateTeamStates.waiting_name)
    kb = cancel_kb()

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(CreateTeamStates.waiting_name, F.text)
async def create_team_name(message: Message, state: FSMContext):
    """Получение названия команды и создание. Если был в команде — сначала выход."""
    name = message.text.strip()
    if len(name) < 2:
        await message.answer("Название должно быть не короче 2 символов. Попробуйте снова:")
        return
    # Если пользователь был админом другой команды — обрабатываем выход (reassign/delete)
    old_team = db.get_user_team(message.from_user.id)
    if old_team and db.is_team_admin(message.from_user.id):
        other_members = db.get_team_members_excluding(old_team["id"], message.from_user.id)
        if not other_members:
            db.delete_team(old_team["id"])
        else:
            # Назначаем первого участника временным админом (пользователь уходит)
            db.reassign_team_admin(old_team["id"], other_members[0]["telegram_id"])
            db.leave_team(message.from_user.id)
            for m in db.get_team_members(old_team["id"]):
                try:
                    await bot.send_message(
                        m["telegram_id"],
                        f"📢 {message.from_user.first_name or message.from_user.username} покинул команду. "
                        f"Новый администратор: {other_members[0].get('first_name') or other_members[0].get('username')}.",
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
    elif old_team:
        db.leave_team(message.from_user.id)

    result = db.create_team(
        name,
        message.from_user.id,
        message.from_user.username,
        message.from_user.first_name
    )
    await state.clear()
    if result:
        text = f"✅ Команда <b>{result['name']}</b> создана!\n\nКод для приглашения: <code>{result['code']}</code>\n\nПередайте этот код участникам."
        await message.answer(text, reply_markup=main_menu_kb(True, True), parse_mode="HTML")
    else:
        await message.answer("Ошибка создания команды. Попробуйте позже.", reply_markup=main_menu_kb(False, False))


@router.callback_query(F.data == "cancel", CreateTeamStates.waiting_name)
async def cancel_create_team(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Отменено.", reply_markup=main_menu_kb(False, False))
    await callback.answer()


# --- Вступление в команду ---

@router.callback_query(F.data == "join_team")
@router.message(Command("join_team"))
async def join_team_start(event, state: FSMContext):
    """Начало вступления в команду. При смене команды текущая будет покинута автоматически."""
    await state.clear()
    team, _ = await get_user_context(event)
    if team:
        text = f"Вы в команде <b>{team['name']}</b>. Вступление в другую команду = выход из текущей.\n\nВведите код команды (6 символов):"
    else:
        text = "Введите код команды (6 символов):"
    await state.set_state(JoinTeamStates.waiting_code)
    kb = cancel_kb()

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(JoinTeamStates.waiting_code, F.text)
async def join_team_code(message: Message, state: FSMContext):
    """Обработка кода команды. При смене команды — выход из текущей (reassign/delete если админ)."""
    code = message.text.strip().upper()
    # Если пользователь был админом другой команды — обрабатываем выход перед вступлением
    old_team = db.get_user_team(message.from_user.id)
    if old_team and db.is_team_admin(message.from_user.id):
        other_members = db.get_team_members_excluding(old_team["id"], message.from_user.id)
        if not other_members:
            db.delete_team(old_team["id"])
        else:
            db.reassign_team_admin(old_team["id"], other_members[0]["telegram_id"])
            for m in db.get_team_members(old_team["id"]):
                try:
                    await bot.send_message(
                        m["telegram_id"],
                        f"📢 {message.from_user.first_name or message.from_user.username} покинул команду. "
                        f"Новый администратор: {other_members[0].get('first_name') or other_members[0].get('username')}.",
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
        db.leave_team(message.from_user.id)
    elif old_team:
        db.leave_team(message.from_user.id)

    result = db.join_team(
        code,
        message.from_user.id,
        message.from_user.username,
        message.from_user.first_name
    )
    await state.clear()
    if result:
        text = f"✅ Вы вступили в команду <b>{result['name']}</b>!"
        try:
            admin_text = f"👤 Новый участник: {message.from_user.first_name or message.from_user.username or message.from_user.id}"
            await bot.send_message(result["admin_telegram_id"], admin_text)
        except Exception:
            pass
        await message.answer(text, reply_markup=main_menu_kb(True, False), parse_mode="HTML")
    else:
        await message.answer("Неверный код команды. Проверьте и попробуйте снова.", reply_markup=main_menu_kb(False, False))


@router.callback_query(F.data == "cancel", JoinTeamStates.waiting_code)
async def cancel_join_team(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    team, is_admin = await get_user_context(callback)
    await callback.message.edit_text("Отменено.", reply_markup=main_menu_kb(team is not None, is_admin))
    await callback.answer()


# --- Покинуть команду ---

@router.callback_query(F.data == "leave_team")
@router.message(Command("leave_team"))
async def leave_team_start(event, state: FSMContext):
    """Начало выхода из команды — подтверждение."""
    await state.clear()
    team, is_admin = await get_user_context(event)
    if not team:
        text = "Вы не в команде."
        kb = main_menu_kb(False, False)
    else:
        await state.set_state(LeaveTeamStates.confirm)
        await state.update_data(is_admin=is_admin, team_id=team["id"], team_name=team["name"])
        text = "Вы уверены, что хотите покинуть команду?"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Да", callback_data="leave_confirm_yes")],
            [InlineKeyboardButton(text="Нет", callback_data="leave_confirm_no")]
        ])

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "leave_confirm_no", LeaveTeamStates.confirm)
async def leave_team_cancel(callback: CallbackQuery, state: FSMContext):
    """Отмена выхода."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    await callback.message.edit_text("Действие отменено.", reply_markup=main_menu_kb(True, is_admin))
    await callback.answer()


@router.callback_query(F.data == "leave_confirm_yes", LeaveTeamStates.confirm)
async def leave_team_confirm(callback: CallbackQuery, state: FSMContext):
    """Подтверждение выхода: обычный участник — выход, лидер — выбор нового админа или удаление команды."""
    data = await state.get_data()
    is_admin = data.get("is_admin", False)
    team_id = data["team_id"]
    team_name = data["team_name"]

    if not is_admin:
        # Обычный участник — просто выходим
        result = db.leave_team(callback.from_user.id)
        await state.clear()
        if result:
            # Уведомление участникам о выходе
            members = db.get_team_members(team_id)
            leave_name = callback.from_user.first_name or callback.from_user.username or str(callback.from_user.id)
            for m in members:
                try:
                    await bot.send_message(
                        m["telegram_id"],
                        f"👋 Участник {leave_name} покинул команду <b>{team_name}</b>.",
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
            await callback.message.edit_text(
                f"✅ Вы покинули команду <b>{team_name}</b>. Можете создать новую или вступить в другую.",
                reply_markup=main_menu_kb(False, False),
                parse_mode="HTML"
            )
        else:
            await callback.message.edit_text("Ошибка.", reply_markup=main_menu_kb(False, False))
        await callback.answer()
        return

    # Лидер — проверяем, есть ли другие участники
    other_members = db.get_team_members_excluding(team_id, callback.from_user.id)
    if not other_members:
        # Нет других участников — удаляем команду
        db.delete_team(team_id)
        await state.clear()
        await callback.message.edit_text(
            f"✅ Команда <b>{team_name}</b> удалена (вы были единственным участником). Можете создать новую или вступить в другую.",
            reply_markup=main_menu_kb(False, False),
            parse_mode="HTML"
        )
        await callback.answer()
        return

    # Есть другие участники — предлагаем выбрать нового лидера
    await state.set_state(LeaveTeamStates.select_new_admin)
    buttons = [
        [InlineKeyboardButton(
            text=m.get("first_name") or m.get("username") or str(m["telegram_id"]),
            callback_data=f"leave_new_admin_{m['telegram_id']}"
        )]
        for m in other_members
    ]
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="leave_cancel_select")])
    await callback.message.edit_text(
        "Выберите нового администратора команды:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@router.callback_query(F.data == "leave_cancel_select", LeaveTeamStates.select_new_admin)
async def leave_team_cancel_select(callback: CallbackQuery, state: FSMContext):
    """Отмена выбора нового лидера — возврат в меню."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    await callback.message.edit_text("Действие отменено.", reply_markup=main_menu_kb(True, is_admin))
    await callback.answer()


@router.callback_query(F.data.startswith("leave_new_admin_"), LeaveTeamStates.select_new_admin)
async def leave_team_select_new_admin(callback: CallbackQuery, state: FSMContext):
    """Выбор нового лидера и выход текущего админа."""
    new_admin_id = int(callback.data.split("_")[-1])
    data = await state.get_data()
    team_id = data["team_id"]
    team_name = data["team_name"]
    old_admin_id = callback.from_user.id

    db.reassign_team_admin(team_id, new_admin_id)
    db.leave_team(old_admin_id)

    await state.clear()

    # Уведомление всем участникам о смене лидера
    members = db.get_team_members(team_id)
    old_name = callback.from_user.first_name or callback.from_user.username or str(old_admin_id)
    new_admin = next((m for m in members if m["telegram_id"] == new_admin_id), None)
    new_name = (new_admin.get("first_name") or new_admin.get("username") or str(new_admin_id)) if new_admin else str(new_admin_id)

    for m in members:
        try:
            await bot.send_message(
                m["telegram_id"],
                f"📢 Изменения в команде <b>{team_name}</b>:\n"
                f"• {old_name} покинул команду\n"
                f"• Новый администратор: {new_name}",
                parse_mode="HTML"
            )
        except Exception:
            pass

    await callback.message.edit_text(
        f"✅ Вы покинули команду <b>{team_name}</b>. Новый администратор: {new_name}.\n\nМожете создать новую или вступить в другую.",
        reply_markup=main_menu_kb(False, False),
        parse_mode="HTML"
    )
    await callback.answer()


# --- Назначить администратора ---

@router.callback_query(F.data == "team_assign_admin")
async def team_assign_admin_start(callback: CallbackQuery, state: FSMContext):
    """Выбор участника для назначения администратором."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    if not team or not is_admin:
        await callback.message.edit_text("Только администратор может назначать других админов.", reply_markup=main_menu_kb(team is not None, is_admin))
        await callback.answer()
        return
    members = db.get_team_members_non_admin(team["id"])
    if not members:
        await callback.message.edit_text("Нет участников, которых можно сделать администратором (все уже админы).", reply_markup=team_menu_kb(True))
        await callback.answer()
        return
    await state.set_state(TeamAssignAdminStates.select_member)
    await state.update_data(team_id=team["id"])
    buttons = [[InlineKeyboardButton(text=m.get("first_name") or m.get("username") or str(m["telegram_id"]), callback_data=f"assign_admin_{m['telegram_id']}")] for m in members]
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="back_to_menu")])
    await callback.message.edit_text("Выберите участника, которого назначить администратором:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.callback_query(F.data.startswith("assign_admin_"), TeamAssignAdminStates.select_member)
async def team_assign_admin_confirm(callback: CallbackQuery, state: FSMContext):
    tid = int(callback.data.split("_")[-1])
    data = await state.get_data()
    team_id = data["team_id"]
    db.add_team_admin(team_id, tid)
    await state.clear()
    team, is_admin = await get_user_context(callback)
    name = next((m.get("first_name") or m.get("username") or str(tid) for m in db.get_team_members(team_id) if m["telegram_id"] == tid), str(tid))
    await callback.message.edit_text(f"✅ {name} назначен администратором.", reply_markup=team_menu_kb(True), parse_mode="HTML")
    try:
        await bot.send_message(tid, f"👤 Вас назначили администратором команды.", parse_mode="HTML")
    except Exception:
        pass
    await callback.answer()


# --- Удалить участника ---

@router.callback_query(F.data == "team_remove_member")
async def team_remove_member_start(callback: CallbackQuery, state: FSMContext):
    """Выбор участника для исключения из команды (главного админа исключить нельзя)."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    if not team or not is_admin:
        await callback.message.edit_text("Только администратор может исключать участников.", reply_markup=main_menu_kb(team is not None, is_admin))
        await callback.answer()
        return
    members = db.get_team_members_exclude_main_admin(team["id"])
    if not members:
        await callback.message.edit_text("В команде только вы (главный администратор). Исключать некого.", reply_markup=team_menu_kb(True))
        await callback.answer()
        return
    await state.set_state(TeamRemoveMemberStates.select_member)
    await state.update_data(team_id=team["id"], team_name=team["name"])
    buttons = [[InlineKeyboardButton(text=m.get("first_name") or m.get("username") or str(m["telegram_id"]), callback_data=f"remove_member_{m['telegram_id']}")] for m in members]
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="back_to_menu")])
    await callback.message.edit_text("Выберите участника для исключения из команды (главного админа снять нельзя):", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.callback_query(F.data.startswith("remove_member_"), TeamRemoveMemberStates.select_member)
async def team_remove_member_confirm(callback: CallbackQuery, state: FSMContext):
    tid = int(callback.data.split("_")[-1])
    data = await state.get_data()
    team_id = data["team_id"]
    team_name = data["team_name"]
    members_before = db.get_team_members(team_id)
    name = next((m.get("first_name") or m.get("username") or str(tid) for m in members_before if m["telegram_id"] == tid), str(tid))
    err = db.remove_member_from_team(team_id, tid, callback.from_user.id)
    await state.clear()
    team, is_admin = await get_user_context(callback)
    if err:
        await callback.message.edit_text(f"❌ {err}", reply_markup=team_menu_kb(True))
        await callback.answer()
        return
    await callback.message.edit_text(f"✅ Участник {name} исключён из команды.", reply_markup=team_menu_kb(True), parse_mode="HTML")
    try:
        await bot.send_message(tid, f"Вас исключили из команды <b>{team_name}</b>.", parse_mode="HTML")
    except Exception:
        pass
    await callback.answer()


# --- Специальности участников ---

@router.callback_query(F.data == "team_specialties")
async def team_specialties_start(callback: CallbackQuery, state: FSMContext):
    """Список участников для назначения специальности."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    if not team or not is_admin:
        await callback.message.edit_text("Назначать специальности может только администратор.", reply_markup=main_menu_kb(team is not None, is_admin))
        await callback.answer()
        return
    members = db.get_team_members(team["id"])
    if not members:
        await callback.message.edit_text("В команде пока нет участников.", reply_markup=team_menu_kb(True))
        await callback.answer()
        return
    await state.set_state(TeamSpecialtyStates.select_member)
    await state.update_data(team_id=team["id"])
    buttons = []
    for m in members:
        name = m.get("first_name") or m.get("username") or str(m["telegram_id"])
        spec = m.get("specialty") or ""
        label = f"{name}" + (f" ({spec})" if spec else " — не назначена")
        buttons.append([InlineKeyboardButton(text=label[:64], callback_data=f"spec_member_{m['telegram_id']}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")])
    await callback.message.edit_text(
        "Выберите участника, чтобы назначить или изменить специальность:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("spec_member_"), TeamSpecialtyStates.select_member)
async def team_specialty_choose_member(callback: CallbackQuery, state: FSMContext):
    tid = int(callback.data.split("_")[-1])
    data = await state.get_data()
    team_id = data["team_id"]
    members = db.get_team_members(team_id)
    m = next((x for x in members if x["telegram_id"] == tid), None)
    if not m:
        await callback.answer("Участник не найден", show_alert=True)
        return
    await state.set_state(TeamSpecialtyStates.select_specialty)
    await state.update_data(target_telegram_id=tid, target_name=m.get("first_name") or m.get("username") or str(tid))
    current = m.get("specialty") or "не назначена"
    buttons = [[InlineKeyboardButton(text=sp, callback_data=f"spec_set_{sp}")] for sp in SPECIALTIES_ORDER]
    buttons.append([InlineKeyboardButton(text="Убрать специальность", callback_data="spec_set_clear")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="team_specialties")])
    await callback.message.edit_text(
        f"Участник: {m.get('first_name') or m.get('username') or tid}\nТекущая специальность: {current}\n\nВыберите специальность:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("spec_set_"), TeamSpecialtyStates.select_specialty)
async def team_specialty_set(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    tid = data["target_telegram_id"]
    if callback.data == "spec_set_clear":
        specialty = None
    else:
        specialty = callback.data.replace("spec_set_", "", 1)
    db.update_user_specialty(tid, specialty)
    await state.clear()
    team, is_admin = await get_user_context(callback)
    members = db.get_team_members(team["id"])
    m = next((x for x in members if x["telegram_id"] == tid), None)
    name = (m.get("first_name") or m.get("username") or str(tid)) if m else str(tid)
    label = "убрана" if not specialty else specialty
    await callback.message.edit_text(f"✅ Специальность для {name}: {label}.", reply_markup=team_menu_kb(True))
    await callback.answer()


@router.callback_query(F.data == "team_specialties", TeamSpecialtyStates.select_specialty)
async def team_specialty_back_to_list(callback: CallbackQuery, state: FSMContext):
    """Назад к списку участников из выбора специальности."""
    await state.set_state(TeamSpecialtyStates.select_member)
    data = await state.get_data()
    team_id = data["team_id"]
    team, is_admin = await get_user_context(callback)
    members = db.get_team_members(team_id)
    buttons = []
    for m in members:
        name = m.get("first_name") or m.get("username") or str(m["telegram_id"])
        spec = m.get("specialty") or ""
        label = f"{name}" + (f" ({spec})" if spec else " — не назначена")
        buttons.append([InlineKeyboardButton(text=label[:64], callback_data=f"spec_member_{m['telegram_id']}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")])
    await callback.message.edit_text(
        "Выберите участника, чтобы назначить или изменить специальность:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


# --- Добавление песни ---

@router.callback_query(F.data == "add_song")
@router.message(Command("add_song"))
async def add_song_start(event, state: FSMContext):
    """Начало добавления песни."""
    await state.clear()
    team, _ = await get_user_context(event)
    if not team:
        text = "Сначала вступите в команду."
        kb = main_menu_kb(False, False)
    else:
        await state.set_state(AddSongStates.waiting_title)
        await state.update_data(tonalities=[], tutorials=[])
        text = "Введите название песни (обязательно):"
        kb = cancel_kb()  # первый шаг — только Отмена

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb)
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb)


@router.message(AddSongStates.waiting_title, F.text)
async def add_song_title(message: Message, state: FSMContext):
    team, _ = await get_user_context(message)
    if not team:
        await state.clear()
        return
    title = message.text.strip()
    if db.song_title_exists(team["id"], title):
        await message.answer("Песня с таким названием уже есть. Введите другое название:")
        return
    await state.update_data(title=title)
    await state.set_state(AddSongStates.waiting_author)
    await message.answer("Введите автора (опционально) или нажмите Пропустить:", reply_markup=skip_back_kb())


@router.callback_query(F.data == "skip", AddSongStates.waiting_author)
async def add_song_skip_author(callback: CallbackQuery, state: FSMContext):
    await state.update_data(author=None)
    await state.set_state(AddSongStates.waiting_bpm)
    await callback.message.edit_text("Введите BPM (число) или Пропустить:", reply_markup=skip_back_kb())
    await callback.answer()


@router.callback_query(F.data == "back", AddSongStates.waiting_author)
async def add_song_back_author(callback: CallbackQuery, state: FSMContext):
    """Назад: вернуться к вводу названия (данные сохраняются)."""
    await state.set_state(AddSongStates.waiting_title)
    await state.update_data(author=None)
    await callback.message.edit_text("Введите название песни (обязательно):", reply_markup=cancel_back_kb())
    await callback.answer()


@router.message(AddSongStates.waiting_author, F.text)
async def add_song_author(message: Message, state: FSMContext):
    if message.text.strip().lower() in ("пропустить", "skip", "-"):
        await state.update_data(author=None)
    else:
        await state.update_data(author=message.text.strip())
    await state.set_state(AddSongStates.waiting_bpm)
    await message.answer("Введите BPM (число) или Пропустить:", reply_markup=skip_back_kb())


@router.callback_query(F.data == "skip", AddSongStates.waiting_bpm)
async def add_song_skip_bpm(callback: CallbackQuery, state: FSMContext):
    await state.update_data(bpm=None)
    await state.set_state(AddSongStates.waiting_link_original)
    await callback.message.edit_text("Ссылка на оригинал (или Пропустить):", reply_markup=skip_back_kb())
    await callback.answer()


@router.callback_query(F.data == "back", AddSongStates.waiting_bpm)
async def add_song_back_bpm(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddSongStates.waiting_author)
    await callback.message.edit_text("Введите автора (опционально) или нажмите Пропустить:", reply_markup=skip_back_kb())
    await callback.answer()


@router.message(AddSongStates.waiting_bpm, F.text)
async def add_song_bpm(message: Message, state: FSMContext):
    if message.text.strip().lower() in ("пропустить", "skip", "-"):
        bpm = None
    else:
        try:
            bpm = int(message.text.strip())
        except ValueError:
            await message.answer("Введите число для BPM или Пропустить:", reply_markup=skip_back_kb())
            return
    await state.update_data(bpm=bpm)
    await state.set_state(AddSongStates.waiting_link_original)
    await message.answer("Ссылка на оригинал (или Пропустить):", reply_markup=skip_back_kb())


@router.callback_query(F.data == "skip", AddSongStates.waiting_link_original)
async def add_song_skip_link_orig(callback: CallbackQuery, state: FSMContext):
    await state.update_data(link_original=None)
    await state.set_state(AddSongStates.waiting_link_chords)
    await callback.message.edit_text("Ссылка на аккорды (или Пропустить):", reply_markup=skip_back_kb())
    await callback.answer()


@router.callback_query(F.data == "back", AddSongStates.waiting_link_original)
async def add_song_back_link_orig(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddSongStates.waiting_bpm)
    await callback.message.edit_text("Введите BPM (число) или Пропустить:", reply_markup=skip_back_kb())
    await callback.answer()


@router.message(AddSongStates.waiting_link_original, F.text)
async def add_song_link_orig(message: Message, state: FSMContext):
    if message.text.strip().lower() in ("пропустить", "skip", "-"):
        link = None
    else:
        link = message.text.strip()
    await state.update_data(link_original=link)
    await state.set_state(AddSongStates.waiting_link_chords)
    await message.answer("Ссылка на аккорды (или Пропустить):", reply_markup=skip_back_kb())


@router.callback_query(F.data == "skip", AddSongStates.waiting_link_chords)
async def add_song_skip_link_chords(callback: CallbackQuery, state: FSMContext):
    await state.update_data(link_chords=None)
    await state.set_state(AddSongStates.waiting_tonalities)
    await callback.message.edit_text(
        "Добавьте тональности. Формат: Ключ - комментарий (например: C - для тенора). Каждую с новой строки. Пропустить — к туториалам.",
        reply_markup=skip_back_kb()
    )
    await callback.answer()


@router.callback_query(F.data == "back", AddSongStates.waiting_link_chords)
async def add_song_back_link_chords(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddSongStates.waiting_link_original)
    await callback.message.edit_text("Ссылка на оригинал (или Пропустить):", reply_markup=skip_back_kb())
    await callback.answer()


@router.message(AddSongStates.waiting_link_chords, F.text)
async def add_song_link_chords(message: Message, state: FSMContext):
    if message.text.strip().lower() in ("пропустить", "skip", "-"):
        link = None
    else:
        link = message.text.strip()
    await state.update_data(link_chords=link)
    await state.set_state(AddSongStates.waiting_tonalities)
    await message.answer(
        "Добавьте тональности. Формат: Ключ - комментарий (например: C - для тенора). Каждую с новой строки. Пропустить — к туториалам.",
        reply_markup=skip_back_kb()
    )


@router.callback_query(F.data == "skip", AddSongStates.waiting_tonalities)
async def add_song_skip_tonalities(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddSongStates.waiting_tutorials)
    await callback.message.edit_text(
        "Добавьте туториалы. Формат: Инструмент - ссылка (каждая с новой строки). Пропустить — сохранить песню.",
        reply_markup=skip_back_kb()
    )
    await callback.answer()


@router.callback_query(F.data == "back", AddSongStates.waiting_tonalities)
async def add_song_back_tonalities(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddSongStates.waiting_link_chords)
    await callback.message.edit_text("Ссылка на аккорды (или Пропустить):", reply_markup=skip_back_kb())
    await callback.answer()


@router.message(AddSongStates.waiting_tonalities, F.text)
async def add_song_tonalities(message: Message, state: FSMContext):
    data = await state.get_data()
    tonalities = data.get("tonalities", [])
    text = message.text.strip()
    if text.lower() in ("пропустить", "skip", "-"):
        await state.set_state(AddSongStates.waiting_tutorials)
        await message.answer(
            "Добавьте туториалы. Формат: Инструмент - ссылка (каждая с новой строки). Пропустить — сохранить песню.",
            reply_markup=skip_back_kb()
        )
        return
    for line in text.split("\n"):
        line = line.strip()
        if " - " in line:
            key, comment = line.split(" - ", 1)
            tonalities.append((key.strip(), comment.strip()))
        elif line:
            tonalities.append((line, ""))
    await state.update_data(tonalities=tonalities)
    await message.answer(f"Добавлено. Всего: {len(tonalities)}. Ещё тональности или Пропустить:", reply_markup=skip_back_kb())


@router.callback_query(F.data == "skip", AddSongStates.waiting_tutorials)
async def add_song_skip_tutorials(callback: CallbackQuery, state: FSMContext):
    await state.update_data(tutorials=[])
    await add_song_save(callback, state)


@router.message(AddSongStates.waiting_tutorials, F.text)
async def add_song_tutorials(message: Message, state: FSMContext):
    data = await state.get_data()
    tutorials = data.get("tutorials", [])
    text = message.text.strip()
    if text.lower() in ("пропустить", "skip", "-"):
        await add_song_save_msg(message, state)
        return
    for line in text.split("\n"):
        line = line.strip()
        if " - " in line:
            inst, link = line.split(" - ", 1)
            tutorials.append((inst.strip(), link.strip()))
        elif line:
            tutorials.append((line, ""))
    await state.update_data(tutorials=tutorials)
    await message.answer(f"Добавлено. Всего: {len(tutorials)}. Ещё или Пропустить:", reply_markup=skip_back_kb())


@router.callback_query(F.data == "back", AddSongStates.waiting_tutorials)
async def add_song_back_tutorials(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddSongStates.waiting_tonalities)
    data = await state.get_data()
    tonalities = data.get("tonalities", [])
    count = f" Всего: {len(tonalities)}." if tonalities else ""
    await callback.message.edit_text(
        f"Добавьте тональности. Формат: Ключ - комментарий.{count} Пропустить — к туториалам.",
        reply_markup=skip_back_kb()
    )
    await callback.answer()


async def add_song_save(callback: CallbackQuery, state: FSMContext):
    """Сохранение песни (из callback)."""
    data = await state.get_data()
    team, _ = await get_user_context(callback)
    if not team:
        await state.clear()
        await callback.answer()
        return
    song_id = db.add_song(
        team["id"],
        data["title"],
        data.get("author"),
        data.get("bpm"),
        data.get("link_original"),
        data.get("link_chords"),
        data.get("tonalities", []),
        data.get("tutorials", [])
    )
    await state.clear()
    song = db.get_song_by_id(song_id, team["id"])
    await callback.message.edit_text(
        f"✅ Песня добавлена!\n\n{format_song(song)}",
        reply_markup=main_menu_kb(True, db.is_team_admin(callback.from_user.id)),
        parse_mode="HTML"
    )
    await callback.answer()


async def add_song_save_msg(message: Message, state: FSMContext):
    """Сохранение песни (из message)."""
    data = await state.get_data()
    team, _ = await get_user_context(message)
    if not team:
        await state.clear()
        return
    song_id = db.add_song(
        team["id"],
        data["title"],
        data.get("author"),
        data.get("bpm"),
        data.get("link_original"),
        data.get("link_chords"),
        data.get("tonalities", []),
        data.get("tutorials", [])
    )
    await state.clear()
    song = db.get_song_by_id(song_id, team["id"])
    await message.answer(
        f"✅ Песня добавлена!\n\n{format_song(song)}",
        reply_markup=main_menu_kb(True, db.is_team_admin(message.from_user.id)),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "cancel", AddSongStates.waiting_title)
@router.callback_query(F.data == "cancel", AddSongStates.waiting_author)
@router.callback_query(F.data == "cancel", AddSongStates.waiting_bpm)
@router.callback_query(F.data == "cancel", AddSongStates.waiting_link_original)
@router.callback_query(F.data == "cancel", AddSongStates.waiting_link_chords)
@router.callback_query(F.data == "cancel", AddSongStates.waiting_tonalities)
@router.callback_query(F.data == "cancel", AddSongStates.waiting_tutorials)
async def cancel_add_song(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    team, is_admin = await get_user_context(callback)
    await callback.message.edit_text("Отменено.", reply_markup=main_menu_kb(team is not None, is_admin))
    await callback.answer()


# --- Редактирование песни ---

@router.callback_query(F.data == "edit_song")
@router.message(Command("edit_song"))
async def edit_song_start(event, state: FSMContext):
    """Начало редактирования — выбор песни."""
    await state.clear()
    team, _ = await get_user_context(event)
    if not team:
        text = "Сначала вступите в команду."
        kb = main_menu_kb(False, False)
    else:
        songs = db.get_songs_by_team(team["id"])
        if not songs:
            text = "В команде пока нет песен. Добавьте первую."
            kb = main_menu_kb(True, db.is_team_admin(event.from_user.id))
        else:
            await state.set_state(EditSongStates.select_song)
            buttons = [[InlineKeyboardButton(text=s["title"], callback_data=f"edit_song_{s['id']}")] for s in songs]
            buttons.append([InlineKeyboardButton(text="Назад в меню", callback_data="back_to_menu")])
            kb = InlineKeyboardMarkup(inline_keyboard=buttons)
            text = "Выберите песню для редактирования:"

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb)
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb)


@router.callback_query(F.data == "back_to_menu", EditSongStates.select_song)
async def edit_song_cancel_to_menu(callback: CallbackQuery, state: FSMContext):
    """Из списка песен при редактировании — назад в главное меню."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    text = f"Вы в команде <b>{team['name']}</b>.\n\nВыберите раздел:" if team else "Главное меню."
    await callback.message.edit_text(text, reply_markup=main_menu_kb(team is not None, is_admin), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("edit_song_"))
async def edit_song_select(callback: CallbackQuery, state: FSMContext):
    song_id = int(callback.data.split("_")[-1])
    team, _ = await get_user_context(callback)
    if not team:
        await state.clear()
        await callback.answer()
        return
    song = db.get_song_by_id(song_id, team["id"])
    if not song:
        await callback.answer("Песня не найдена")
        return
    await state.set_state(EditSongStates.select_field)
    await state.update_data(song_id=song_id, song=song)
    await callback.message.edit_text(
        f"Редактирование: {song['title']}\n\nВыберите поле (изменения сохраняются сразу):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=_edit_song_field_buttons())
    )
    await callback.answer()


FIELD_MAP = {
    "field_title": ("title", "title", "Название"),
    "field_author": ("author", "author", "Автор"),
    "field_bpm": ("bpm", "bpm", "BPM"),
    "field_link_original": ("link_original", "link_original", "Ссылка на оригинал"),
    "field_link_chords": ("link_chords", "link_chords", "Ссылка на аккорды"),
    "field_tonalities": ("tonalities", "tonalities", "Тональности (ключ - комментарий, с новой строки)"),
    "field_tutorials": ("tutorials", "tutorials", "Туториалы (инструмент - ссылка, с новой строки)"),
}


@router.callback_query(F.data == "edit_finish", EditSongStates.select_field)
@router.callback_query(F.data == "edit_back_to_list", EditSongStates.select_field)
async def edit_song_back_to_list(callback: CallbackQuery, state: FSMContext):
    """Завершить редактирование или Назад — возврат в список песен для редактирования."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    if not team:
        await callback.message.edit_text("Сначала вступите в команду.", reply_markup=main_menu_kb(False, False))
        await callback.answer()
        return
    songs = db.get_songs_by_team(team["id"])
    if not songs:
        await callback.message.edit_text("В команде пока нет песен. Добавьте первую.", reply_markup=main_menu_kb(True, is_admin))
        await callback.answer()
        return
    text = "Выберите песню для редактирования:"
    buttons = [[InlineKeyboardButton(text=s["title"], callback_data=f"edit_song_{s['id']}")] for s in songs]
    buttons.append([InlineKeyboardButton(text="Назад в меню", callback_data="back_to_menu")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.callback_query(F.data.startswith("field_"), EditSongStates.select_field)
async def edit_song_field(callback: CallbackQuery, state: FSMContext):
    key, _, prompt = FIELD_MAP.get(callback.data, (None, None, None))
    if not key:
        await callback.answer()
        return
    await state.update_data(editing_field=key)
    await state.set_state(EditSongStates.waiting_value)
    edit_value_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_back_field")],
        [InlineKeyboardButton(text="Отмена", callback_data="cancel")]
    ])
    await callback.message.edit_text(f"Введите новое значение для {prompt}:", reply_markup=edit_value_kb)
    await callback.answer()


@router.message(EditSongStates.waiting_value, F.text)
async def edit_song_value(message: Message, state: FSMContext):
    data = await state.get_data()
    song_id = data["song_id"]
    field = data["editing_field"]
    team, _ = await get_user_context(message)
    if not team:
        await state.clear()
        return

    value = message.text.strip()
    if field == "title":
        if db.song_title_exists(team["id"], value, song_id):
            await message.answer("Песня с таким названием уже есть. Введите другое:")
            return
        db.update_song(song_id, team["id"], title=value)
    elif field == "author":
        db.update_song(song_id, team["id"], author=value or None)
    elif field == "bpm":
        try:
            db.update_song(song_id, team["id"], bpm=int(value) if value else None)
        except ValueError:
            await message.answer("Введите число для BPM:")
            return
    elif field == "link_original":
        db.update_song(song_id, team["id"], link_original=value or None)
    elif field == "link_chords":
        db.update_song(song_id, team["id"], link_chords=value or None)
    elif field == "tonalities":
        tonalities = []
        for line in value.split("\n"):
            line = line.strip()
            if " - " in line:
                k, c = line.split(" - ", 1)
                tonalities.append((k.strip(), c.strip()))
            elif line:
                tonalities.append((line, ""))
        db.update_song(song_id, team["id"], tonalities=tonalities)
    elif field == "tutorials":
        tutorials = []
        for line in value.split("\n"):
            line = line.strip()
            if " - " in line:
                i, l = line.split(" - ", 1)
                tutorials.append((i.strip(), l.strip()))
            elif line:
                tutorials.append((line, ""))
        db.update_song(song_id, team["id"], tutorials=tutorials)

    song = db.get_song_by_id(song_id, team["id"])
    await state.update_data(song=song)
    await state.set_state(EditSongStates.select_field)
    await message.answer(
        f"✅ Обновлено. Редактирование: {song['title']}\n\nВыберите поле (изменения сохраняются сразу):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=_edit_song_field_buttons())
    )


def _edit_song_field_buttons():
    """Кнопки экрана выбора поля при редактировании песни."""
    return [
        [InlineKeyboardButton(text="Название", callback_data="field_title")],
        [InlineKeyboardButton(text="Автор", callback_data="field_author")],
        [InlineKeyboardButton(text="BPM", callback_data="field_bpm")],
        [InlineKeyboardButton(text="Ссылка на оригинал", callback_data="field_link_original")],
        [InlineKeyboardButton(text="Ссылка на аккорды", callback_data="field_link_chords")],
        [InlineKeyboardButton(text="Тональности", callback_data="field_tonalities")],
        [InlineKeyboardButton(text="Туториалы", callback_data="field_tutorials")],
        [InlineKeyboardButton(text="✅ Завершить редактирование", callback_data="edit_finish")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_back_to_list")]
    ]


@router.callback_query(F.data == "edit_back_field", EditSongStates.waiting_value)
async def edit_song_back_to_field(callback: CallbackQuery, state: FSMContext):
    """Назад из ввода значения — возврат к выбору поля."""
    await state.set_state(EditSongStates.select_field)
    data = await state.get_data()
    song = data.get("song", {})
    await callback.message.edit_text(
        f"Редактирование: {song.get('title', '')}\n\nВыберите поле (изменения сохраняются сразу):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=_edit_song_field_buttons())
    )
    await callback.answer()


@router.callback_query(F.data == "cancel", EditSongStates.waiting_value)
async def cancel_edit_song(callback: CallbackQuery, state: FSMContext):
    await state.set_state(EditSongStates.select_field)
    data = await state.get_data()
    song = data.get("song", {})
    await callback.message.edit_text(
        f"Редактирование: {song.get('title', '')}\n\nВыберите поле (изменения сохраняются сразу):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=_edit_song_field_buttons())
    )
    await callback.answer()


# --- Просмотр песен (поиск по названию) ---

@router.callback_query(F.data == "view_songs")
@router.message(Command("view_song"))
async def view_songs(event, state: FSMContext):
    """Начало просмотра — умный поиск по названию."""
    await state.clear()
    team, is_admin = await get_user_context(event)
    if not team:
        text = "Сначала вступите в команду."
        kb = main_menu_kb(False, False)
    else:
        songs = db.get_songs_by_team(team["id"])
        if not songs:
            text = "В команде пока нет песен."
            kb = main_menu_kb(True, is_admin)
        else:
            await state.set_state(ViewSongStates.search)
            await state.update_data(team_id=team["id"])
            text = "🔍 Введите название или часть названия для поиска (регистр не важен, например: океан → Океаны):"
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Показать все", callback_data="view_search_all")],
                [InlineKeyboardButton(text="Назад", callback_data="back_to_menu")]
            ])

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb)
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb)


@router.message(ViewSongStates.search, F.text)
async def view_songs_search(message: Message, state: FSMContext):
    """Поиск песен по частичному совпадению — быстрый и отзывчивый."""
    data = await state.get_data()
    team_id = data.get("team_id")
    if not team_id:
        await state.clear()
        return
    query = message.text.strip()
    if not query:
        await message.answer("Введите текст для поиска:")
        return
    songs = db.search_songs_by_title(team_id, query, limit=15)
    if not songs:
        await message.answer(f"По запросу «{query}» ничего не найдено. Попробуйте другой запрос:")
        return
    buttons = [[InlineKeyboardButton(text=s["title"], callback_data=f"view_song_{s['id']}")] for s in songs]
    buttons.append([InlineKeyboardButton(text="Новый поиск", callback_data="view_songs")])
    buttons.append([InlineKeyboardButton(text="Назад", callback_data="back_to_menu")])
    text = f"Найдено по «{query}»:\n\nВыберите песню:"
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data == "view_search_all", ViewSongStates.search)
async def view_songs_show_all(callback: CallbackQuery, state: FSMContext):
    """Показать все песни (поиск с пустым запросом = все)."""
    data = await state.get_data()
    team_id = data.get("team_id")
    songs = db.search_songs_by_title(team_id, "", limit=50)  # пустой pattern = %%
    if not songs:
        await callback.message.edit_text("В команде пока нет песен.")
        await state.clear()
        await callback.answer()
        return
    buttons = [[InlineKeyboardButton(text=s["title"], callback_data=f"view_song_{s['id']}")] for s in songs]
    buttons.append([InlineKeyboardButton(text="Поиск", callback_data="view_songs")])
    buttons.append([InlineKeyboardButton(text="Назад", callback_data="back_to_menu")])
    await callback.message.edit_text("Все песни:\n\nВыберите песню:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.callback_query(F.data.startswith("view_song_"))
async def view_song_detail(callback: CallbackQuery, state: FSMContext):
    song_id = int(callback.data.split("_")[-1])
    team, is_admin = await get_user_context(callback)
    if not team:
        await callback.answer()
        return
    song = db.get_song_by_id(song_id, team["id"])
    if not song:
        await callback.answer("Песня не найдена")
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"edit_song_{song_id}")],
        [InlineKeyboardButton(text="Назад", callback_data="view_songs")]
    ])
    await callback.message.edit_text(format_song(song), reply_markup=kb, parse_mode="HTML")
    await callback.answer()


# --- Создание сета ---

@router.callback_query(F.data == "create_set")
@router.message(Command("create_set"))
async def create_set_start(event, state: FSMContext):
    """Начало создания сета (только админ)."""
    await state.clear()
    team, is_admin = await get_user_context(event)
    if not team:
        text = "Сначала вступите в команду."
        kb = main_menu_kb(False, False)
    elif not is_admin:
        text = "Создавать сеты может только администратор команды."
        kb = main_menu_kb(True, False)
    else:
        await state.set_state(CreateSetStates.waiting_name)
        await state.update_data(set_songs=[], set_members=[])
        text = "Введите название сета (обязательно):"
        kb = cancel_back_kb()  # Назад = отмена

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb)
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb)


@router.message(CreateSetStates.waiting_name, F.text)
async def create_set_name(message: Message, state: FSMContext):
    await state.update_data(set_name=message.text.strip())
    await state.set_state(CreateSetStates.waiting_date)
    await message.answer("Введите дату выступления (например 2025-03-15) или Пропустить:", reply_markup=skip_back_kb())


@router.callback_query(F.data == "skip", CreateSetStates.waiting_date)
async def create_set_skip_date(callback: CallbackQuery, state: FSMContext):
    await state.update_data(set_date=None)
    await create_set_show_songs(callback, state)


@router.callback_query(F.data == "back", CreateSetStates.waiting_date)
async def create_set_back_date(callback: CallbackQuery, state: FSMContext):
    """Назад: вернуться к названию сета (данные сохраняются)."""
    await state.set_state(CreateSetStates.waiting_name)
    data = await state.get_data()
    await callback.message.edit_text(
        f"Введите название сета (текущее: {data.get('set_name', '')}):",
        reply_markup=cancel_back_kb()
    )
    await callback.answer()


@router.message(CreateSetStates.waiting_date, F.text)
async def create_set_date(message: Message, state: FSMContext):
    if message.text.strip().lower() in ("пропустить", "skip", "-"):
        await state.update_data(set_date=None)
    else:
        await state.update_data(set_date=message.text.strip())
    await create_set_show_songs_msg(message, state)


async def create_set_show_songs(callback: CallbackQuery, state: FSMContext):
    """Экран выбора песен — поиск по названию вместо списка всех кнопок."""
    await state.set_state(CreateSetStates.add_songs)
    team, _ = await get_user_context(callback)
    data = await state.get_data()
    await state.update_data(team_id=team["id"])
    set_songs = data.get("set_songs", [])
    if not db.get_songs_by_team(team["id"]):
        await callback.message.edit_text("В команде нет песен. Добавьте песни перед созданием сета.")
        await state.clear()
        await callback.answer()
        return
    text = f"Сет: {data['set_name']}\nДобавлено песен: {len(set_songs)}\n\n🔍 Введите название для поиска (например: океан) или нажмите Продолжить:"
    buttons = [
        [InlineKeyboardButton(text="➡️ Продолжить к участникам", callback_data="set_done_songs")],
        [InlineKeyboardButton(text="⬅️ Назад к дате", callback_data="set_back_to_date")],
        [InlineKeyboardButton(text="Отмена", callback_data="cancel")]
    ]
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def create_set_show_songs_msg(message: Message, state: FSMContext):
    await state.set_state(CreateSetStates.add_songs)
    team, _ = await get_user_context(message)
    data = await state.get_data()
    await state.update_data(team_id=team["id"])
    set_songs = data.get("set_songs", [])
    if not db.get_songs_by_team(team["id"]):
        await message.answer("В команде нет песен. Добавьте песни перед созданием сета.")
        await state.clear()
        return
    text = f"Сет: {data['set_name']}\nДобавлено песен: {len(set_songs)}\n\n🔍 Введите название для поиска (например: океан) или нажмите Продолжить:"
    buttons = [
        [InlineKeyboardButton(text="➡️ Продолжить к участникам", callback_data="set_done_songs")],
        [InlineKeyboardButton(text="⬅️ Назад к дате", callback_data="set_back_to_date")],
        [InlineKeyboardButton(text="Отмена", callback_data="cancel")]
    ]
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.message(CreateSetStates.add_songs, F.text)
async def create_set_search_songs(message: Message, state: FSMContext):
    """Поиск песен при создании сета — частичное совпадение."""
    data = await state.get_data()
    team_id = data.get("team_id")
    if not team_id:
        await state.clear()
        return
    set_songs = data.get("set_songs", [])
    query = message.text.strip()
    songs = db.search_songs_by_title(team_id, query, limit=15)
    available = [s for s in songs if not any(ss["song_id"] == s["id"] for ss in set_songs)]
    if not available:
        await message.answer(f"По «{query}» не найдено новых песен для добавления. Введите другой запрос:")
        return
    buttons = [[InlineKeyboardButton(text=s["title"], callback_data=f"set_add_song_{s['id']}")] for s in available]
    buttons.append([InlineKeyboardButton(text="➡️ Продолжить к участникам", callback_data="set_done_songs")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад к дате", callback_data="set_back_to_date")])
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="cancel")])
    await message.answer(
        f"Найдено по «{query}». Нажмите на песню для добавления:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )


@router.callback_query(F.data == "set_back_to_date", CreateSetStates.add_songs)
async def create_set_back_to_date(callback: CallbackQuery, state: FSMContext):
    """Назад: вернуться к вводу даты (песни сохраняются)."""
    await state.set_state(CreateSetStates.waiting_date)
    data = await state.get_data()
    await callback.message.edit_text(
        f"Сет: {data['set_name']}\nВведите дату выступления или Пропустить:",
        reply_markup=skip_back_kb()
    )
    await callback.answer()


@router.callback_query(F.data.startswith("set_add_song_"), CreateSetStates.add_songs)
async def create_set_add_song(callback: CallbackQuery, state: FSMContext):
    song_id = int(callback.data.split("_")[-1])
    team, _ = await get_user_context(callback)
    song = db.get_song_by_id(song_id, team["id"])
    if not song:
        await callback.answer("Песня не найдена")
        return
    data = await state.get_data()
    set_songs = data.get("set_songs", [])
    if any(ss["song_id"] == song_id for ss in set_songs):
        await callback.answer("Песня уже добавлена")
        return
    # Выбор тональности для песни (используем индекс для короткого callback_data)
    if song.get("tonalities"):
        buttons = []
        for idx, t in enumerate(song["tonalities"]):
            label = f"{t['key']}" + (f" ({t['comment']})" if t.get("comment") else "")
            buttons.append([InlineKeyboardButton(text=label, callback_data=f"set_ton_{song_id}_{idx}")])
        buttons.append([InlineKeyboardButton(text="Без тональности", callback_data=f"set_ton_{song_id}_x")])
        await callback.message.edit_text(
            f"Выберите тональность для {song['title']}:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
        )
    else:
        set_songs.append({"song_id": song_id, "song_title": song["title"], "tonality_key": None, "tonality_comment": None})
        await state.update_data(set_songs=set_songs)
        await create_set_show_songs(callback, state)


@router.callback_query(F.data.startswith("set_ton_"), CreateSetStates.add_songs)
async def create_set_tonality(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    song_id = int(parts[2])
    idx_str = parts[3] if len(parts) > 3 else "x"
    team, _ = await get_user_context(callback)
    song = db.get_song_by_id(song_id, team["id"])
    if not song:
        await callback.answer()
        return
    tonalities = song.get("tonalities", [])
    if idx_str == "x":
        key, ton_comment = None, None
    else:
        idx = int(idx_str)
        t = tonalities[idx]
        key, ton_comment = t["key"], t.get("comment", "")
    data = await state.get_data()
    set_songs = data.get("set_songs", [])
    set_songs.append({"song_id": song_id, "song_title": song["title"], "tonality_key": key, "tonality_comment": ton_comment})
    await state.update_data(set_songs=set_songs)
    await create_set_show_songs(callback, state)


async def create_set_show_members(callback: CallbackQuery, state: FSMContext):
    """Показать экран добавления участников сета."""
    await state.set_state(CreateSetStates.add_members)
    data = await state.get_data()
    team, _ = await get_user_context(callback)
    members = db.get_team_members(team["id"])
    set_members = data.get("set_members", [])
    text = f"Сет: {data['set_name']}\nПесни: {len(data.get('set_songs', []))}\nУчастники: {len(set_members)}\n\nДобавьте участников (нажмите на имя) или создайте сет:"
    buttons = []
    for m in members:
        tid = m["telegram_id"]
        if not any(sm.get("telegram_id") == tid for sm in set_members):
            name = m.get("first_name") or m.get("username") or str(tid)
            buttons.append([InlineKeyboardButton(text=name, callback_data=f"set_add_member_{tid}")])
    buttons.append([InlineKeyboardButton(text="✅ Создать сет", callback_data="set_done_members")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад к песням", callback_data="set_back_to_songs")])
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="cancel")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data == "set_done_songs", CreateSetStates.add_songs)
async def create_set_done_songs(callback: CallbackQuery, state: FSMContext):
    await create_set_show_members(callback, state)
    await callback.answer()


@router.callback_query(F.data == "set_back_to_songs", CreateSetStates.add_members)
async def create_set_back_to_songs(callback: CallbackQuery, state: FSMContext):
    """Назад: вернуться к выбору песен."""
    await state.set_state(CreateSetStates.add_songs)
    data = await state.get_data()
    team_id = data.get("team_id")
    set_songs = data.get("set_songs", [])
    text = f"Сет: {data['set_name']}\nДобавлено песен: {len(set_songs)}\n\n🔍 Введите название для поиска или нажмите Продолжить:"
    buttons = [
        [InlineKeyboardButton(text="➡️ Продолжить к участникам", callback_data="set_done_songs")],
        [InlineKeyboardButton(text="⬅️ Назад к дате", callback_data="set_back_to_date")],
        [InlineKeyboardButton(text="Отмена", callback_data="cancel")]
    ]
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.callback_query(F.data.startswith("set_add_member_"), CreateSetStates.add_members)
async def create_set_add_member(callback: CallbackQuery, state: FSMContext):
    tid = int(callback.data.split("_")[-1])
    data = await state.get_data()
    set_members = data.get("set_members", [])
    if any(sm.get("telegram_id") == tid for sm in set_members):
        await callback.answer("Участник уже добавлен")
        return
    team, _ = await get_user_context(callback)
    members = db.get_team_members(team["id"])
    m = next((x for x in members if x["telegram_id"] == tid), None)
    if m:
        set_members.append({"telegram_id": tid, "first_name": m.get("first_name"), "role": None, "instrument": None})
        await state.update_data(set_members=set_members)
    await create_set_show_members(callback, state)
    await callback.answer()


@router.callback_query(F.data == "set_done_members", CreateSetStates.add_members)
async def create_set_finish(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    team, is_admin = await get_user_context(callback)
    if not team or not is_admin:
        await state.clear()
        await callback.answer()
        return
    set_id = db.create_set(team["id"], data["set_name"], data.get("set_date"))
    for ss in data.get("set_songs", []):
        db.add_song_to_set(set_id, ss["song_id"], ss.get("tonality_key"), ss.get("tonality_comment"))
    for sm in data.get("set_members", []):
        db.add_member_to_set(set_id, sm["telegram_id"], sm.get("role"), sm.get("instrument"))
    await state.clear()
    s = db.get_set_by_id(set_id, team["id"])
    await callback.message.edit_text(
        f"✅ Сет создан!\n\n{format_set(s)}",
        reply_markup=main_menu_kb(True, True),
        parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "back", CreateSetStates.waiting_name)
async def create_set_back_name(callback: CallbackQuery, state: FSMContext):
    """Назад с первого шага = отмена."""
    await state.clear()
    team, is_admin = await get_user_context(callback)
    await callback.message.edit_text("Отменено.", reply_markup=main_menu_kb(team is not None, is_admin))
    await callback.answer()


@router.callback_query(F.data == "cancel", CreateSetStates.waiting_name)
@router.callback_query(F.data == "cancel", CreateSetStates.waiting_date)
@router.callback_query(F.data == "cancel", CreateSetStates.add_songs)
@router.callback_query(F.data == "cancel", CreateSetStates.add_members)
async def cancel_create_set(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    team, is_admin = await get_user_context(callback)
    await callback.message.edit_text("Отменено.", reply_markup=main_menu_kb(team is not None, is_admin))
    await callback.answer()


# --- Публикация сета ---

def _parse_date_input(text: str):
    """Распознать дату из строки (ДД.ММ.ГГГГ, ГГГГ-ММ-ДД и т.п.). Возвращает date или None."""
    text = (text or "").strip()[:10]
    if not text:
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


@router.callback_query(F.data == "publish_set")
@router.message(Command("publish_set"))
async def publish_set_start(event, state: FSMContext):
    """Опубликовать сет: последний созданный или поиск по дате."""
    await state.clear()
    team, is_admin = await get_user_context(event)
    if not team:
        text = "Сначала вступите в команду."
        kb = main_menu_kb(False, False)
    elif not is_admin:
        text = "Публиковать сеты может только администратор."
        kb = main_menu_kb(True, False)
    else:
        last = db.get_last_draft_set(team["id"])
        buttons = []
        if last:
            buttons.append([InlineKeyboardButton(text=_set_button_label(last), callback_data=f"publish_{last['id']}")])
        buttons.append([InlineKeyboardButton(text="🔍 Поиск сета по дате", callback_data="publish_search_date")])
        buttons.append([InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="back_to_menu")])
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        if last:
            text = "Выберите сет для публикации:\n\n• Вверху — последний созданный черновик\n• Или найдите сет по дате выступления"
        else:
            text = "Нет черновиков. Найдите сет по дате выступления или создайте новый сет."

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb)
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb)


@router.callback_query(F.data == "publish_search_date")
async def publish_set_search_by_date(callback: CallbackQuery, state: FSMContext):
    """Запрос даты для поиска сета."""
    await state.set_state(PublishSetStates.waiting_date)
    await callback.message.edit_text(
        "Введите дату выступления сета (например: 22.02.2026 или 2026-02-22):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Отмена", callback_data="back_to_menu")]
        ])
    )
    await callback.answer()


@router.message(PublishSetStates.waiting_date, F.text)
async def publish_set_date_entered(message: Message, state: FSMContext):
    team, is_admin = await get_user_context(message)
    if not team or not is_admin:
        await state.clear()
        return
    d = _parse_date_input(message.text)
    if not d:
        await message.answer("Не удалось распознать дату. Введите в формате ДД.ММ.ГГГГ или ГГГГ-ММ-ДД:")
        return
    sets_list = db.get_draft_sets_by_date(team["id"], d)
    await state.clear()
    if not sets_list:
        await message.answer(f"На {d.strftime('%d.%m.%Y')} черновиков не найдено.", reply_markup=sets_menu_kb(True))
        return
    text = f"Сеты на {d.strftime('%d.%m.%Y')}. Выберите для публикации:"
    buttons = [[InlineKeyboardButton(text=_set_button_label(s), callback_data=f"publish_{s['id']}")] for s in sets_list]
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="publish_set")])
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data == "back_to_menu", PublishSetStates.waiting_date)
async def publish_set_cancel_search(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    team, is_admin = await get_user_context(callback)
    await callback.message.edit_text("Выберите раздел:", reply_markup=main_menu_kb(team is not None, is_admin))
    await callback.answer()


@router.callback_query(F.data.startswith("publish_"))
async def publish_set_confirm(callback: CallbackQuery, state: FSMContext):
    set_id = int(callback.data.split("_")[-1])
    team, is_admin = await get_user_context(callback)
    if not team or not is_admin:
        await callback.answer()
        return
    if db.publish_set(set_id, team["id"]):
        s = db.get_set_by_id(set_id, team["id"])
        await callback.message.edit_text(
            f"✅ Сет опубликован!\n\n{format_set(s)}",
            reply_markup=main_menu_kb(True, True),
            parse_mode="HTML"
        )
        # Уведомление участникам сета: текст + кнопки с песнями
        notification_text = format_set_for_notification(s)
        song_buttons = notification_song_buttons(s.get("songs", []))
        kb_notif = InlineKeyboardMarkup(inline_keyboard=song_buttons) if song_buttons else None
        for m in s.get("members", []):
            tid = m.get("telegram_id")
            try:
                await bot.send_message(
                    tid,
                    notification_text,
                    parse_mode="HTML",
                    reply_markup=kb_notif
                )
            except Exception:
                pass
    else:
        await callback.message.edit_text("Ошибка публикации.")
    await callback.answer()


@router.callback_query(F.data.startswith("notif_song_"))
async def notification_song_click(callback: CallbackQuery, state: FSMContext):
    """По нажатию на песню в уведомлении о сете — показать полные данные о песне."""
    song_id = int(callback.data.split("_")[-1])
    team, _ = await get_user_context(callback)
    if not team:
        await callback.answer("Сначала вступите в команду.", show_alert=True)
        return
    song = db.get_song_by_id(song_id, team["id"])
    if not song:
        await callback.answer("Песня не найдена.", show_alert=True)
        return
    await callback.answer()
    await callback.message.answer(format_song(song), parse_mode="HTML")


# --- Редактирование сета ---

def _edit_set_menu_buttons():
    return [
        [InlineKeyboardButton(text="✏️ Изменить название", callback_data="edit_set_name")],
        [InlineKeyboardButton(text="📅 Изменить дату", callback_data="edit_set_date")],
        [InlineKeyboardButton(text="➕ Добавить песню", callback_data="edit_set_add_song")],
        [InlineKeyboardButton(text="➖ Удалить песню", callback_data="edit_set_remove_song")],
        [InlineKeyboardButton(text="🔢 Изменить порядок песен", callback_data="edit_set_reorder")],
        [InlineKeyboardButton(text="✅ Завершить редактирование", callback_data="edit_set_finish")],
    ]


async def _edit_set_show_menu(message_or_callback, state: FSMContext, set_id: int, team_id: int, answer_callback=True):
    """Показать меню редактирования сета."""
    await state.set_state(EditSetStates.menu)
    await state.update_data(set_id=set_id, team_id=team_id)
    s = db.get_set_by_id(set_id, team_id)
    if not s:
        if answer_callback and hasattr(message_or_callback, "answer"):
            await message_or_callback.answer("Сет не найден", show_alert=True)
        return
    text = f"📝 <b>Редактирование сета:</b> {s['name']}\n\n{format_set(s)}\n\nПосле любых изменений сет станет черновиком — его нужно будет снова опубликовать."
    kb = InlineKeyboardMarkup(inline_keyboard=_edit_set_menu_buttons())
    if hasattr(message_or_callback, "edit_text"):
        await message_or_callback.edit_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await message_or_callback.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "edit_set")
@router.message(Command("edit_set"))
async def edit_set_start(event, state: FSMContext):
    """Редактирование сета (все сеты; после изменений — черновик)."""
    await state.clear()
    team, is_admin = await get_user_context(event)
    if not team or not is_admin:
        text = "Редактировать сеты может только администратор."
        kb = main_menu_kb(False, False) if not team else sets_menu_kb(False)
        if isinstance(event, CallbackQuery):
            await event.message.edit_text(text, reply_markup=kb)
            await event.answer()
        else:
            await event.answer(text, reply_markup=kb)
        return
    sets_list = db.get_sets_by_team(team["id"])
    if not sets_list:
        text = "Нет сетов для редактирования."
        if isinstance(event, CallbackQuery):
            await event.message.edit_text(text, reply_markup=sets_menu_kb(True))
            await event.answer()
        else:
            await event.answer(text, reply_markup=sets_menu_kb(True))
        return
    await state.set_state(EditSetStates.select_set)
    await state.update_data(team_id=team["id"])
    text = "Выберите сет. После изменений сет станет черновиком и его нужно будет снова опубликовать:"
    buttons = [[InlineKeyboardButton(text=f"{s['name']} ({s['status']})", callback_data=f"edit_set_{s['id']}")] for s in sets_list]
    buttons.append([InlineKeyboardButton(text="Назад", callback_data="back_to_menu")])
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb)
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("edit_set_"), EditSetStates.select_set)
async def edit_set_select(callback: CallbackQuery, state: FSMContext):
    set_id = int(callback.data.split("_")[-1])
    data = await state.get_data()
    team_id = data["team_id"]
    s = db.get_set_by_id(set_id, team_id)
    if not s:
        await callback.answer("Сет не найден", show_alert=True)
        return
    await _edit_set_show_menu(callback.message, state, set_id, team_id, answer_callback=True)
    await callback.answer()


@router.callback_query(F.data == "edit_set_finish", EditSetStates.menu)
async def edit_set_finish(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Редактирование завершено. Опубликуйте сет, чтобы участники получили уведомление.", reply_markup=sets_menu_kb(True))
    await callback.answer()


@router.callback_query(F.data == "edit_set_name", EditSetStates.menu)
async def edit_set_go_name(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    s = db.get_set_by_id(data["set_id"], data["team_id"])
    await state.set_state(EditSetStates.waiting_name)
    await callback.message.edit_text(
        f"Введите новое название сета (текущее: {s['name']}):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_set_back_menu")]
        ]),
        parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data == "edit_set_date", EditSetStates.menu)
async def edit_set_go_date(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    s = db.get_set_by_id(data["set_id"], data["team_id"])
    await state.set_state(EditSetStates.waiting_date)
    await callback.message.edit_text(
        f"Введите новую дату выступления (например 2025-03-15). Текущая: {s.get('performance_date') or '—'}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_set_back_menu")]
        ])
    )
    await callback.answer()


@router.callback_query(F.data == "edit_set_back_menu", EditSetStates.waiting_name)
@router.callback_query(F.data == "edit_set_back_menu", EditSetStates.waiting_date)
@router.callback_query(F.data == "edit_set_back_menu", EditSetStates.add_song)
@router.callback_query(F.data == "edit_set_back_menu", EditSetStates.remove_song)
@router.callback_query(F.data == "edit_set_back_menu", EditSetStates.reorder)
async def edit_set_back_to_menu(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await _edit_set_show_menu(callback.message, state, data["set_id"], data["team_id"], answer_callback=True)
    await callback.answer()


@router.message(EditSetStates.waiting_name, F.text)
async def edit_set_name(message: Message, state: FSMContext):
    name = message.text.strip()
    if not name:
        await message.answer("Введите название сета:")
        return
    data = await state.get_data()
    set_id, team_id = data["set_id"], data["team_id"]
    db.update_set(set_id, team_id, name=name)
    db.set_set_to_draft(set_id, team_id)
    await _edit_set_show_menu(message, state, set_id, team_id, answer_callback=False)


@router.message(EditSetStates.waiting_date, F.text)
async def edit_set_date(message: Message, state: FSMContext):
    data = await state.get_data()
    set_id, team_id = data["set_id"], data["team_id"]
    date_val = message.text.strip() or None
    if date_val and date_val.lower() in ("пропустить", "skip", "-", "—"):
        date_val = None
    db.update_set(set_id, team_id, performance_date=date_val)
    db.set_set_to_draft(set_id, team_id)
    await _edit_set_show_menu(message, state, set_id, team_id, answer_callback=False)


@router.callback_query(F.data == "edit_set_add_song", EditSetStates.menu)
async def edit_set_go_add_song(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    team_id = data["team_id"]
    if not db.get_songs_by_team(team_id):
        await callback.answer("В команде нет песен.", show_alert=True)
        return
    await state.set_state(EditSetStates.add_song)
    await callback.message.edit_text(
        "🔍 Введите название песни для поиска (регистр не важен) или нажмите Назад:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_set_back_menu")]
        ])
    )
    await callback.answer()


@router.message(EditSetStates.add_song, F.text)
async def edit_set_search_song(message: Message, state: FSMContext):
    data = await state.get_data()
    team_id = data["team_id"]
    set_id = data["set_id"]
    s = db.get_set_by_id(set_id, team_id)
    existing_ids = {ss["song_id"] for ss in s.get("songs", [])}
    query = message.text.strip()
    songs = db.search_songs_by_title(team_id, query, limit=15)
    available = [x for x in songs if x["id"] not in existing_ids]
    if not available:
        await message.answer("По запросу не найдено новых песен для добавления или все уже в сете. Введите другой запрос:")
        return
    buttons = [[InlineKeyboardButton(text=s["title"], callback_data=f"edit_set_add_{s['id']}")] for s in available]
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_set_back_menu")])
    await message.answer("Выберите песню для добавления:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("edit_set_add_"), EditSetStates.add_song)
async def edit_set_add_song_pick(callback: CallbackQuery, state: FSMContext):
    song_id = int(callback.data.split("_")[-1])
    data = await state.get_data()
    set_id, team_id = data["set_id"], data["team_id"]
    song = db.get_song_by_id(song_id, team_id)
    if not song:
        await callback.answer("Песня не найдена", show_alert=True)
        return
    if song.get("tonalities"):
        buttons = [[InlineKeyboardButton(text=f"{t['key']}" + (f" ({t['comment']})" if t.get("comment") else ""), callback_data=f"edit_set_ton_{song_id}_{i}")] for i, t in enumerate(song["tonalities"])]
        buttons.append([InlineKeyboardButton(text="Без тональности", callback_data=f"edit_set_ton_{song_id}_x")])
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_set_back_menu")])
        await callback.message.edit_text(f"Выберите тональность для «{song['title']}»:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    else:
        db.add_song_to_set(set_id, song_id, None, None)
        db.set_set_to_draft(set_id, team_id)
        await _edit_set_show_menu(callback.message, state, set_id, team_id, answer_callback=True)
    await callback.answer()


@router.callback_query(F.data.startswith("edit_set_ton_"), EditSetStates.add_song)
async def edit_set_add_song_tonality(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    song_id = int(parts[3])
    idx = parts[4] if len(parts) > 4 else "x"
    data = await state.get_data()
    set_id, team_id = data["set_id"], data["team_id"]
    song = db.get_song_by_id(song_id, team_id)
    if not song:
        await callback.answer()
        return
    if idx == "x":
        key, comment = None, None
    else:
        t = song["tonalities"][int(idx)]
        key, comment = t["key"], t.get("comment", "")
    db.add_song_to_set(set_id, song_id, key, comment)
    db.set_set_to_draft(set_id, team_id)
    await _edit_set_show_menu(callback.message, state, set_id, team_id, answer_callback=True)
    await callback.answer()


@router.callback_query(F.data == "edit_set_remove_song", EditSetStates.menu)
async def edit_set_go_remove_song(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    s = db.get_set_by_id(data["set_id"], data["team_id"])
    songs = s.get("songs", [])
    if not songs:
        await callback.answer("В сете нет песен.", show_alert=True)
        return
    await state.set_state(EditSetStates.remove_song)
    buttons = [[InlineKeyboardButton(text=ss["song_title"], callback_data=f"edit_set_del_{ss['song_id']}")] for ss in songs]
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_set_back_menu")])
    await callback.message.edit_text("Выберите песню для удаления из сета:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.callback_query(F.data.startswith("edit_set_del_"), EditSetStates.remove_song)
async def edit_set_remove_song_confirm(callback: CallbackQuery, state: FSMContext):
    song_id = int(callback.data.split("_")[-1])
    data = await state.get_data()
    set_id, team_id = data["set_id"], data["team_id"]
    db.remove_song_from_set(set_id, song_id)
    db.set_set_to_draft(set_id, team_id)
    await _edit_set_show_menu(callback.message, state, set_id, team_id, answer_callback=True)
    await callback.answer()


@router.callback_query(F.data == "edit_set_reorder", EditSetStates.menu)
async def edit_set_go_reorder(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    s = db.get_set_by_id(data["set_id"], data["team_id"])
    songs = s.get("songs", [])
    if not songs:
        await callback.answer("В сете нет песен.", show_alert=True)
        return
    if len(songs) == 1:
        await callback.answer("В сете одна песня.", show_alert=True)
        return
    await state.set_state(EditSetStates.reorder)
    lines = [f"{i}. {ss['song_title']}" for i, ss in enumerate(songs, 1)]
    await callback.message.edit_text(
        "Текущий порядок:\n" + "\n".join(lines) + "\n\nВведите новый порядок номерами через запятую (например: 3,1,2):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="edit_set_back_menu")]
        ])
    )
    await callback.answer()


@router.message(EditSetStates.reorder, F.text)
async def edit_set_reorder_apply(message: Message, state: FSMContext):
    data = await state.get_data()
    set_id, team_id = data["set_id"], data["team_id"]
    s = db.get_set_by_id(set_id, team_id)
    songs = s.get("songs", [])
    try:
        indices = [int(x.strip()) for x in message.text.strip().split(",")]
    except ValueError:
        await message.answer("Введите номера через запятую, например: 2,1,3")
        return
    n = len(songs)
    if set(indices) != set(range(1, n + 1)):
        await message.answer(f"Должны быть все номера от 1 до {n} по одному разу.")
        return
    ordered = [songs[i - 1]["song_id"] for i in indices]
    db.reorder_set_songs(set_id, ordered)
    db.set_set_to_draft(set_id, team_id)
    await _edit_set_show_menu(message, state, set_id, team_id, answer_callback=False)


@router.callback_query(F.data == "view_sets")
@router.message(Command("view_set"))
async def view_sets(event, state: FSMContext):
    """Просмотр сетов."""
    await state.clear()
    team, is_admin = await get_user_context(event)
    if not team:
        text = "Сначала вступите в команду."
        kb = main_menu_kb(False, False)
    else:
        sets_list = db.get_sets_by_team(team["id"])
        if not sets_list:
            text = "Нет сетов."
            kb = main_menu_kb(True, is_admin)
        else:
            text = "Выберите сет:"
            buttons = [[InlineKeyboardButton(text=s["name"], callback_data=f"view_set_{s['id']}")] for s in sets_list]
            buttons.append([InlineKeyboardButton(text="Назад", callback_data="back_to_menu")])
            kb = InlineKeyboardMarkup(inline_keyboard=buttons)

    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, reply_markup=kb)
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("view_set_"))
async def view_set_detail(callback: CallbackQuery, state: FSMContext):
    set_id = int(callback.data.split("_")[-1])
    team, is_admin = await get_user_context(callback)
    if not team:
        await callback.answer()
        return
    s = db.get_set_by_id(set_id, team["id"])
    if not s:
        await callback.answer("Сет не найден")
        return
    await callback.message.edit_text(
        format_set(s),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Назад", callback_data="view_sets")]
        ]),
        parse_mode="HTML"
    )
    await callback.answer()


# --- Назад в меню ---

@router.callback_query(F.data == "back_to_menu")
async def back_to_menu(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    team, is_admin = await get_user_context(callback)
    text = "Главное меню."
    if team:
        text = f"Вы в команде <b>{team['name']}</b>.\n\nВыберите действие:"
    await callback.message.edit_text(text, reply_markup=main_menu_kb(team is not None, is_admin), parse_mode="HTML")
    await callback.answer()


# --- Запуск ---

def main():
    db.init_db()
    dp.include_router(router)
    logger.info("Бот запущен")
    dp.run_polling(bot)


if __name__ == "__main__":
    main()
