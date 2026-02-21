"""
Модуль для работы с базой данных SQLite.
Хранит данные о пользователях, командах, песнях и сетах.
"""

import sqlite3
import secrets
import json
from datetime import datetime
from typing import Optional
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent / "worship_bot.db"


@contextmanager
def get_connection():
    """Контекстный менеджер для работы с подключением к БД."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # Возвращать строки как словари
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Инициализация базы данных и создание таблиц."""
    with get_connection() as conn:
        cursor = conn.cursor()

        # Пользователи
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER UNIQUE NOT NULL,
                username TEXT,
                first_name TEXT,
                team_id INTEGER,
                specialty TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (team_id) REFERENCES teams(id)
            )
        """)
        try:
            cursor.execute("ALTER TABLE users ADD COLUMN specialty TEXT")
        except sqlite3.OperationalError:
            pass

        # Команды
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS teams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                code TEXT UNIQUE NOT NULL,
                admin_telegram_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(code)
            )
        """)

        # Дополнительные администраторы команды (снять админа нельзя)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS team_admins (
                team_id INTEGER NOT NULL,
                telegram_id INTEGER NOT NULL,
                PRIMARY KEY (team_id, telegram_id),
                FOREIGN KEY (team_id) REFERENCES teams(id) ON DELETE CASCADE
            )
        """)

        # Песни
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS songs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                team_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                author TEXT,
                bpm INTEGER,
                link_original TEXT,
                link_chords TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (team_id) REFERENCES teams(id)
            )
        """)

        # Тональности песни (key + comment)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS song_tonality (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                song_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                comment TEXT,
                FOREIGN KEY (song_id) REFERENCES songs(id) ON DELETE CASCADE
            )
        """)

        # Туториалы песни (instrument + link)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS song_tutorials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                song_id INTEGER NOT NULL,
                instrument TEXT NOT NULL,
                link TEXT NOT NULL,
                FOREIGN KEY (song_id) REFERENCES songs(id) ON DELETE CASCADE
            )
        """)

        # Сеты
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                team_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                performance_date DATE,
                status TEXT DEFAULT 'draft' CHECK(status IN ('draft', 'published')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (team_id) REFERENCES teams(id)
            )
        """)

        # Песни в сете (с выбранной тональностью)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS set_songs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                set_id INTEGER NOT NULL,
                song_id INTEGER NOT NULL,
                tonality_key TEXT,
                tonality_comment TEXT,
                position INTEGER DEFAULT 0,
                FOREIGN KEY (set_id) REFERENCES sets(id) ON DELETE CASCADE,
                FOREIGN KEY (song_id) REFERENCES songs(id)
            )
        """)

        # Участники сета (с инструментами/ролями)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS set_members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                set_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                role TEXT,
                instrument TEXT,
                FOREIGN KEY (set_id) REFERENCES sets(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # Индексы для ускорения запросов
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_users_telegram ON users(telegram_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_teams_code ON teams(code)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_songs_team ON songs(team_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_sets_team ON sets(team_id)")


def generate_team_code() -> str:
    """Генерация уникального 6-символьного кода команды."""
    with get_connection() as conn:
        cursor = conn.cursor()
        while True:
            code = secrets.token_hex(3).upper()[:6]
            cursor.execute("SELECT id FROM teams WHERE code = ?", (code,))
            if cursor.fetchone() is None:
                return code


def create_team(name: str, admin_telegram_id: int, username: str = None, first_name: str = None) -> Optional[dict]:
    """Создание новой команды. Возвращает данные команды или None при ошибке."""
    try:
        code = generate_team_code()
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO teams (name, code, admin_telegram_id) VALUES (?, ?, ?)",
                (name, code, admin_telegram_id)
            )
            team_id = cursor.lastrowid
            cursor.execute(
                """INSERT INTO users (telegram_id, username, first_name, team_id) VALUES (?, ?, ?, ?)
                   ON CONFLICT(telegram_id) DO UPDATE SET username=excluded.username, 
                   first_name=excluded.first_name, team_id=excluded.team_id""",
                (admin_telegram_id, username, first_name, team_id)
            )
            return {"id": team_id, "name": name, "code": code}
    except sqlite3.IntegrityError:
        return None


def join_team(code: str, telegram_id: int, username: str = None, first_name: str = None) -> Optional[dict]:
    """
    Вступление пользователя в команду по коду.
    Возвращает данные команды или None если код неверный.
    Пользователь может вступить в новую команду (предыдущая команда будет покинута).
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, admin_telegram_id FROM teams WHERE code = ?", (code.upper(),))
        team = cursor.fetchone()
        if team is None:
            return None

        team_id = team["id"]

        cursor.execute(
            """INSERT INTO users (telegram_id, username, first_name, team_id) 
               VALUES (?, ?, ?, ?)
               ON CONFLICT(telegram_id) DO UPDATE SET 
               username=excluded.username, first_name=excluded.first_name, team_id=excluded.team_id""",
            (telegram_id, username, first_name, team_id)
        )
        return {"id": team_id, "name": team["name"], "admin_telegram_id": team["admin_telegram_id"]}


def get_user_team(telegram_id: int) -> Optional[dict]:
    """Получить команду пользователя."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """SELECT t.id, t.name, t.code, t.admin_telegram_id 
               FROM teams t
               JOIN users u ON u.team_id = t.id
               WHERE u.telegram_id = ?""",
            (telegram_id,)
        )
        row = cursor.fetchone()
        return dict(row) if row else None


def is_team_admin(telegram_id: int) -> bool:
    """Проверка, является ли пользователь администратором своей команды (главный или дополнительный)."""
    team = get_user_team(telegram_id)
    if team is None:
        return False
    if team["admin_telegram_id"] == telegram_id:
        return True
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM team_admins WHERE team_id = ? AND telegram_id = ?",
            (team["id"], telegram_id)
        )
        return cursor.fetchone() is not None


def update_user_info(telegram_id: int, username: str = None, first_name: str = None):
    """Обновление информации о пользователе."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE users SET username = ?, first_name = ? WHERE telegram_id = ?",
            (username, first_name, telegram_id)
        )


def update_user_specialty(telegram_id: int, specialty: str = None) -> bool:
    """Установить специальность участника (или None чтобы убрать)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE users SET specialty = ? WHERE telegram_id = ?",
            (specialty, telegram_id)
        )
        return cursor.rowcount > 0


def ensure_user(telegram_id: int, username: str = None, first_name: str = None):
    """Создать или обновить пользователя."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO users (telegram_id, username, first_name) VALUES (?, ?, ?)
               ON CONFLICT(telegram_id) DO UPDATE SET 
               username=excluded.username, first_name=excluded.first_name""",
            (telegram_id, username, first_name)
        )


# --- Песни ---

def add_song(team_id: int, title: str, author: str = None, bpm: int = None,
             link_original: str = None, link_chords: str = None,
             tonalities: list = None, tutorials: list = None) -> int:
    """
    Добавление песни. tonalities: [(key, comment), ...], tutorials: [(instrument, link), ...]
    Возвращает id созданной песни.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO songs (team_id, title, author, bpm, link_original, link_chords)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (team_id, title, author, bpm, link_original, link_chords)
        )
        song_id = cursor.lastrowid

        if tonalities:
            for key, comment in tonalities:
                cursor.execute(
                    "INSERT INTO song_tonality (song_id, key, comment) VALUES (?, ?, ?)",
                    (song_id, key, comment or "")
                )
        if tutorials:
            for instrument, link in tutorials:
                cursor.execute(
                    "INSERT INTO song_tutorials (song_id, instrument, link) VALUES (?, ?, ?)",
                    (song_id, instrument, link)
                )
        return song_id


def search_songs_by_title(team_id: int, query: str, limit: int = 20) -> list:
    """Поиск песен по частичному совпадению названия. Без учёта регистра (в т.ч. для кириллицы)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        q = query.strip()
        cursor.execute(
            """SELECT id, title, author, bpm, link_original, link_chords 
               FROM songs WHERE team_id = ? ORDER BY title""",
            (team_id,)
        )
        rows = [dict(row) for row in cursor.fetchall()]
        # Фильтр без учёта регистра в Python (SQLite LOWER не поддерживает кириллицу)
        if q:
            q_lower = q.lower()
            rows = [r for r in rows if q_lower in (r["title"] or "").lower()]
        songs = rows[:limit]
        for song in songs:
            cursor.execute("SELECT key, comment FROM song_tonality WHERE song_id = ?", (song["id"],))
            song["tonalities"] = [{"key": r["key"], "comment": r["comment"]} for r in cursor.fetchall()]
            cursor.execute("SELECT instrument, link FROM song_tutorials WHERE song_id = ?", (song["id"],))
            song["tutorials"] = [{"instrument": r["instrument"], "link": r["link"]} for r in cursor.fetchall()]
        return songs


def get_songs_by_team(team_id: int) -> list:
    """Получить все песни команды."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, title, author, bpm, link_original, link_chords FROM songs WHERE team_id = ? ORDER BY title",
            (team_id,)
        )
        songs = [dict(row) for row in cursor.fetchall()]
        for song in songs:
            cursor.execute(
                "SELECT key, comment FROM song_tonality WHERE song_id = ?",
                (song["id"],)
            )
            song["tonalities"] = [{"key": r["key"], "comment": r["comment"]} for r in cursor.fetchall()]
            cursor.execute(
                "SELECT instrument, link FROM song_tutorials WHERE song_id = ?",
                (song["id"],)
            )
            song["tutorials"] = [{"instrument": r["instrument"], "link": r["link"]} for r in cursor.fetchall()]
        return songs


def get_song_by_id(song_id: int, team_id: int) -> Optional[dict]:
    """Получить песню по id (с проверкой команды)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, title, author, bpm, link_original, link_chords FROM songs WHERE id = ? AND team_id = ?",
            (song_id, team_id)
        )
        row = cursor.fetchone()
        if row is None:
            return None
        song = dict(row)
        cursor.execute("SELECT key, comment FROM song_tonality WHERE song_id = ?", (song_id,))
        song["tonalities"] = [{"key": r["key"], "comment": r["comment"]} for r in cursor.fetchall()]
        cursor.execute("SELECT instrument, link FROM song_tutorials WHERE song_id = ?", (song_id,))
        song["tutorials"] = [{"instrument": r["instrument"], "link": r["link"]} for r in cursor.fetchall()]
        return song


def song_title_exists(team_id: int, title: str, exclude_song_id: int = None) -> bool:
    """Проверка на дубликат названия песни (без учёта регистра)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        if exclude_song_id:
            cursor.execute(
                "SELECT id FROM songs WHERE team_id = ? AND LOWER(title) = LOWER(?) AND id != ?",
                (team_id, title, exclude_song_id)
            )
        else:
            cursor.execute(
                "SELECT id FROM songs WHERE team_id = ? AND LOWER(title) = LOWER(?)",
                (team_id, title)
            )
        return cursor.fetchone() is not None


def update_song(song_id: int, team_id: int, title: str = None, author: str = None, bpm: int = None,
                link_original: str = None, link_chords: str = None,
                tonalities: list = None, tutorials: list = None):
    """Обновление песни."""
    with get_connection() as conn:
        cursor = conn.cursor()
        updates = []
        params = []
        if title is not None:
            updates.append("title = ?")
            params.append(title)
        if author is not None:
            updates.append("author = ?")
            params.append(author)
        if bpm is not None:
            updates.append("bpm = ?")
            params.append(bpm)
        if link_original is not None:
            updates.append("link_original = ?")
            params.append(link_original)
        if link_chords is not None:
            updates.append("link_chords = ?")
            params.append(link_chords)

        if updates:
            params.append(song_id)
            params.append(team_id)
            cursor.execute(
                f"UPDATE songs SET {', '.join(updates)}, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND team_id = ?",
                params
            )

        if tonalities is not None:
            cursor.execute("DELETE FROM song_tonality WHERE song_id = ?", (song_id,))
            for key, comment in tonalities:
                cursor.execute(
                    "INSERT INTO song_tonality (song_id, key, comment) VALUES (?, ?, ?)",
                    (song_id, key, comment or "")
                )
        if tutorials is not None:
            cursor.execute("DELETE FROM song_tutorials WHERE song_id = ?", (song_id,))
            for instrument, link in tutorials:
                cursor.execute(
                    "INSERT INTO song_tutorials (song_id, instrument, link) VALUES (?, ?, ?)",
                    (song_id, instrument, link)
                )


# --- Сеты ---

def create_set(team_id: int, name: str, performance_date: str = None) -> int:
    """Создание сета. Возвращает id."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO sets (team_id, name, performance_date, status) VALUES (?, ?, ?, 'draft')",
            (team_id, name, performance_date)
        )
        return cursor.lastrowid


def get_sets_by_team(team_id: int, status: str = None) -> list:
    """Получить сеты команды (опционально по статусу)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        if status:
            cursor.execute(
                "SELECT id, name, performance_date, status, created_at FROM sets WHERE team_id = ? AND status = ? ORDER BY performance_date DESC, created_at DESC",
                (team_id, status)
            )
        else:
            cursor.execute(
                "SELECT id, name, performance_date, status, created_at FROM sets WHERE team_id = ? ORDER BY performance_date DESC, created_at DESC",
                (team_id,)
            )
        return [dict(row) for row in cursor.fetchall()]


def get_last_draft_set(team_id: int) -> Optional[dict]:
    """Последний созданный черновик сета (по created_at)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, name, performance_date, status, created_at FROM sets WHERE team_id = ? AND status = 'draft' ORDER BY created_at DESC LIMIT 1",
            (team_id,)
        )
        row = cursor.fetchone()
        return dict(row) if row else None


def _normalize_date_to_ymd(s: str) -> Optional[str]:
    """Привести строку даты к YYYY-MM-DD или None."""
    if not s:
        return None
    s = str(s).strip()[:10]
    if len(s) < 10:
        return None
    try:
        if s[4] == "-" and s[7] == "-":  # YYYY-MM-DD
            return s
        if s[2] in "./-" and s[5] in "./-":  # DD.MM.YYYY или DD-MM-YYYY
            parts = s.replace(".", "-").replace("/", "-").split("-")
            if len(parts[0]) == 4:
                return f"{parts[0]}-{parts[1].zfill(2)}-{parts[2].zfill(2)}"
            return f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
    except (IndexError, ValueError):
        pass
    return None


def get_draft_sets_by_date(team_id: int, target_date) -> list:
    """Черновики сетов, у которых performance_date совпадает с target_date (date или str)."""
    if hasattr(target_date, "strftime"):
        target_str = target_date.strftime("%Y-%m-%d")
    else:
        target_str = _normalize_date_to_ymd(str(target_date))
    if not target_str:
        return []
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, name, performance_date, status, created_at FROM sets WHERE team_id = ? AND status = 'draft' ORDER BY created_at DESC",
            (team_id,)
        )
        rows = [dict(r) for r in cursor.fetchall()]
    result = []
    for r in rows:
        norm = _normalize_date_to_ymd(r.get("performance_date"))
        if norm == target_str:
            result.append(r)
    return result


def get_set_by_id(set_id: int, team_id: int) -> Optional[dict]:
    """Получить сет по id с песнями и участниками."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, name, performance_date, status FROM sets WHERE id = ? AND team_id = ?",
            (set_id, team_id)
        )
        row = cursor.fetchone()
        if row is None:
            return None
        s = dict(row)
        cursor.execute(
            """SELECT ss.id, ss.song_id, ss.tonality_key, ss.tonality_comment, ss.position,
                      s.title as song_title, s.bpm as bpm
               FROM set_songs ss
               JOIN songs s ON s.id = ss.song_id
               WHERE ss.set_id = ? ORDER BY ss.position""",
            (set_id,)
        )
        s["songs"] = [dict(r) for r in cursor.fetchall()]
        cursor.execute(
            """SELECT sm.id, sm.role, sm.instrument, u.telegram_id, u.first_name, u.username, u.specialty
               FROM set_members sm
               JOIN users u ON u.id = sm.user_id
               WHERE sm.set_id = ?""",
            (set_id,)
        )
        s["members"] = [dict(r) for r in cursor.fetchall()]
        return s


def add_song_to_set(set_id: int, song_id: int, tonality_key: str = None, tonality_comment: str = None):
    """Добавить песню в сет."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM set_songs WHERE set_id = ?",
            (set_id,)
        )
        pos = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO set_songs (set_id, song_id, tonality_key, tonality_comment, position) VALUES (?, ?, ?, ?, ?)",
            (set_id, song_id, tonality_key, tonality_comment, pos)
        )


def add_member_to_set(set_id: int, telegram_id: int, role: str = None, instrument: str = None):
    """Добавить участника в сет (telegram_id пользователя)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM users WHERE telegram_id = ?", (telegram_id,))
        row = cursor.fetchone()
        if row:
            cursor.execute(
                "INSERT OR IGNORE INTO set_members (set_id, user_id, role, instrument) VALUES (?, ?, ?, ?)",
                (set_id, row["id"], role, instrument)
            )


def publish_set(set_id: int, team_id: int) -> bool:
    """Опубликовать сет."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE sets SET status = 'published' WHERE id = ? AND team_id = ?",
            (set_id, team_id)
        )
        return cursor.rowcount > 0


def update_set(set_id: int, team_id: int, name: str = None, performance_date: str = None) -> bool:
    """Обновить название и/или дату сета (для черновика или после перевода в черновик)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        updates, params = [], []
        if name is not None:
            updates.append("name = ?")
            params.append(name)
        if performance_date is not None:
            updates.append("performance_date = ?")
            params.append(performance_date)
        if not updates:
            return True
        params.extend([set_id, team_id])
        cursor.execute(
            f"UPDATE sets SET {', '.join(updates)} WHERE id = ? AND team_id = ?",
            params
        )
        return cursor.rowcount > 0


def set_set_to_draft(set_id: int, team_id: int) -> bool:
    """Перевести сет в черновик (после редактирования опубликованного сета)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE sets SET status = 'draft' WHERE id = ? AND team_id = ?",
            (set_id, team_id)
        )
        return cursor.rowcount > 0


def remove_song_from_set(set_id: int, song_id: int) -> bool:
    """Удалить песню из сета."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM set_songs WHERE set_id = ? AND song_id = ?",
            (set_id, song_id)
        )
        return cursor.rowcount > 0


def reorder_set_songs(set_id: int, ordered_song_ids: list) -> bool:
    """Задать новый порядок песен в сете. ordered_song_ids — список song_id в нужном порядке."""
    if not ordered_song_ids:
        return True
    with get_connection() as conn:
        cursor = conn.cursor()
        for pos, song_id in enumerate(ordered_song_ids, 1):
            cursor.execute(
                "UPDATE set_songs SET position = ? WHERE set_id = ? AND song_id = ?",
                (pos, set_id, song_id)
            )
        return True


def get_team_members(team_id: int) -> list:
    """Получить участников команды (telegram_id, first_name, username, specialty)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT telegram_id, first_name, username, specialty FROM users WHERE team_id = ?",
            (team_id,)
        )
        return [dict(row) for row in cursor.fetchall()]


def get_team_members_non_admin(team_id: int) -> list:
    """Участники команды, которые ещё не администраторы (для назначения админа)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT admin_telegram_id FROM teams WHERE id = ?", (team_id,))
        row = cursor.fetchone()
        main_admin = row["admin_telegram_id"] if row else None
        cursor.execute(
            "SELECT telegram_id, first_name, username FROM users WHERE team_id = ?",
            (team_id,)
        )
        members = [dict(r) for r in cursor.fetchall()]
        cursor.execute(
            "SELECT telegram_id FROM team_admins WHERE team_id = ?",
            (team_id,)
        )
        extra_admins = {r["telegram_id"] for r in cursor.fetchall()}
    return [
        m for m in members
        if m["telegram_id"] != main_admin and m["telegram_id"] not in extra_admins
    ]


def get_team_members_exclude_main_admin(team_id: int) -> list:
    """Участники команды кроме главного администратора (для исключения)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT admin_telegram_id FROM teams WHERE id = ?", (team_id,))
        row = cursor.fetchone()
        main_admin = row["admin_telegram_id"] if row else None
        cursor.execute(
            "SELECT telegram_id, first_name, username FROM users WHERE team_id = ?",
            (team_id,)
        )
        members = [dict(r) for r in cursor.fetchall()]
    return [m for m in members if m["telegram_id"] != main_admin]


# --- Покинуть команду / смена лидера ---

def get_team_members_excluding(team_id: int, exclude_telegram_id: int) -> list:
    """Участники команды кроме указанного (для выбора нового лидера)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT telegram_id, first_name, username FROM users WHERE team_id = ? AND telegram_id != ?",
            (team_id, exclude_telegram_id)
        )
        return [dict(row) for row in cursor.fetchall()]


def leave_team(telegram_id: int) -> Optional[dict]:
    """
    Пользователь покидает команду. team_id = NULL.
    Возвращает данные команды (id, name, admin_telegram_id) или None.
    """
    team = get_user_team(telegram_id)
    if not team:
        return None
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET team_id = NULL WHERE telegram_id = ?", (telegram_id,))
        return {"id": team["id"], "name": team["name"], "admin_telegram_id": team["admin_telegram_id"]}


def reassign_team_admin(team_id: int, new_admin_telegram_id: int) -> bool:
    """Переназначить главного администратора команды."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE teams SET admin_telegram_id = ? WHERE id = ?",
            (new_admin_telegram_id, team_id)
        )
        return cursor.rowcount > 0


def add_team_admin(team_id: int, telegram_id: int) -> bool:
    """Добавить дополнительного администратора (снять нельзя)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT OR IGNORE INTO team_admins (team_id, telegram_id) VALUES (?, ?)",
            (team_id, telegram_id)
        )
        return cursor.rowcount > 0


def is_team_member_admin(team_id: int, telegram_id: int) -> bool:
    """Является ли участник команды администратором (главный или дополнительный)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT admin_telegram_id FROM teams WHERE id = ?",
            (team_id,)
        )
        row = cursor.fetchone()
        if not row:
            return False
        if row["admin_telegram_id"] == telegram_id:
            return True
        cursor.execute(
            "SELECT 1 FROM team_admins WHERE team_id = ? AND telegram_id = ?",
            (team_id, telegram_id)
        )
        return cursor.fetchone() is not None


def remove_member_from_team(team_id: int, target_telegram_id: int, by_admin_telegram_id: int) -> Optional[str]:
    """
    Исключить участника из команды (только админ). Снять администратора нельзя — нельзя исключить главного админа.
    Возвращает None при успехе, иначе строку с ошибкой.
    """
    team = get_user_team(by_admin_telegram_id)
    if not team or team["id"] != team_id:
        return "Вы не в этой команде."
    if not is_team_member_admin(team_id, by_admin_telegram_id):
        return "Только администратор может исключать участников."
    if team["admin_telegram_id"] == target_telegram_id:
        return "Нельзя исключить главного администратора команды."
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM users WHERE telegram_id = ? AND team_id = ?", (target_telegram_id, team_id))
        if cursor.fetchone() is None:
            return "Участник не найден в команде."
        cursor.execute("DELETE FROM team_admins WHERE team_id = ? AND telegram_id = ?", (team_id, target_telegram_id))
        cursor.execute("UPDATE users SET team_id = NULL WHERE telegram_id = ?", (target_telegram_id,))
    return None


def delete_team(team_id: int) -> bool:
    """Удалить команду и все связанные данные (песни, сеты и т.д.)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        # 1. Обнулить team_id у пользователей
        cursor.execute("UPDATE users SET team_id = NULL WHERE team_id = ?", (team_id,))
        # 2. Удалить set_members (через sets)
        cursor.execute("DELETE FROM set_members WHERE set_id IN (SELECT id FROM sets WHERE team_id = ?)", (team_id,))
        # 3. Удалить set_songs
        cursor.execute("DELETE FROM set_songs WHERE set_id IN (SELECT id FROM sets WHERE team_id = ?)", (team_id,))
        # 4. Удалить sets
        cursor.execute("DELETE FROM sets WHERE team_id = ?", (team_id,))
        # 5. Удалить song_tutorials
        cursor.execute("DELETE FROM song_tutorials WHERE song_id IN (SELECT id FROM songs WHERE team_id = ?)", (team_id,))
        # 6. Удалить song_tonality
        cursor.execute("DELETE FROM song_tonality WHERE song_id IN (SELECT id FROM songs WHERE team_id = ?)", (team_id,))
        # 7. Удалить songs
        cursor.execute("DELETE FROM songs WHERE team_id = ?", (team_id,))
        # 8. Удалить команду
        cursor.execute("DELETE FROM teams WHERE id = ?", (team_id,))
        return True
