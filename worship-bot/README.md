# Worship Bot — Telegram-бот для команд прославления

Бот для управления командами прославления: песни, сеты, участники и роли.

## Функционал

- **Мультикомандность** — несколько команд, у каждого пользователя одна команда
- **Создание команды** — пользователь становится админом, получает уникальный код
- **Вступление по коду** — админ получает уведомление о новом участнике
- **Роли**: администратор (сеты, публикация) и участник (песни, просмотр)
- **Песни**: название, автор, BPM, ссылки, тональности, туториалы
- **Сеты**: название, дата, статус (черновик/опубликован), песни с тональностями, участники

## Требования

- Python 3.10+
- Токен бота от [@BotFather](https://t.me/BotFather)

## Установка

1. Клонируйте или скопируйте проект:

```bash
cd worship-bot
```

2. Создайте виртуальное окружение (рекомендуется):

```bash
python -m venv venv
source venv/bin/activate   # Linux/macOS
# или: venv\Scripts\activate   # Windows
```

3. Установите зависимости:

```bash
pip install -r requirements.txt
```

4. Настройте токен — один из способов:

   **Вариант A:** создайте файл `.env` в папке проекта:
   ```
   BOT_TOKEN=ваш_токен_от_BotFather
   ```

   **Вариант B:** переменная окружения:
   ```bash
   export BOT_TOKEN="ваш_токен_от_BotFather"
   python bot.py
   ```

   **Вариант C:** в одной строке:
   ```bash
   BOT_TOKEN="ваш_токен_от_BotFather" python bot.py
   ```

## Получение токена

1. Откройте [@BotFather](https://t.me/BotFather) в Telegram
2. Отправьте `/newbot`
3. Введите имя и username бота
4. Скопируйте выданный токен и подставьте в `BOT_TOKEN`

## Команды бота

| Команда | Описание |
|---------|----------|
| `/start` | Главное меню |
| `/help` | Справка по функциям |
| `/create_team` | Создать команду (стать админом) |
| `/join_team` | Вступить в команду по коду |
| `/add_song` | Добавить песню |
| `/edit_song` | Редактировать песню |
| `/view_song` | Просмотр песен |
| `/create_set` | Создать сет (только админ) |
| `/publish_set` | Опубликовать сет (только админ) |
| `/view_set` | Просмотр сетов |

## Структура проекта

```
worship-bot/
├── bot.py          # Основной код бота (Aiogram)
├── database.py     # Работа с SQLite
├── requirements.txt
├── README.md
├── .env.example    # Пример файла с токеном (скопируйте в .env)
└── worship_bot.db  # База данных (создаётся при первом запуске)
```

## База данных

Используется SQLite. Файл `worship_bot.db` создаётся автоматически в папке проекта при первом запуске.

Таблицы: `users`, `teams`, `songs`, `song_tonality`, `song_tutorials`, `sets`, `set_songs`, `set_members`.

## Запуск на VPS

1. Загрузите проект на сервер
2. Установите зависимости и настройте `BOT_TOKEN`
3. Запустите через `systemd` или `screen`/`tmux` для работы в фоне

Пример `systemd`-юнита (`/etc/systemd/system/worship-bot.service`):

```ini
[Unit]
Description=Worship Telegram Bot
After=network.target

[Service]
Type=simple
User=your_user
WorkingDirectory=/path/to/worship-bot
Environment="BOT_TOKEN=your_token"
ExecStart=/path/to/venv/bin/python bot.py
Restart=always

[Install]
WantedBy=multi-user.target
```

## Обработка ошибок

- Неверный код команды — сообщение «Неверный код команды»
- Дубликат названия песни — предложение ввести другое название
- Действия не-админа (создание/публикация сета) — сообщение о недостаточных правах

## Лицензия

MIT
