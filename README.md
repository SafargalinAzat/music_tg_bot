# 🎵 Music Search Telegram Bot

Telegram-бот для поиска и скачивания музыки с SoundCloud. Пользователь вводит название трека или исполнителя, бот ищет на SoundCloud и отправляет аудиофайл в формате MP3.

## Возможности

- 🔍 **Поиск музыки** на SoundCloud по названию или исполнителю
- 📄 **Пагинация** результатов поиска (по 10 треков на странице)
- ⬇️ **Скачивание** треков в MP3 (192kbps) через yt-dlp + FFmpeg
- 💾 **База данных** пользователей и статистика (PostgreSQL)
- 🔐 **Лимит бесплатных загрузок** (3 трека), после — подписка на Telegram-канал
- 🛡️ **Администрирование** — управление каналами для подписки

## Установка и запуск

### Требования

- Docker и Docker Compose (рекомендуемый способ)
- Python 3.11+ (без Docker)

### Быстрый старт с Docker Compose

1. **Клонируйте репозиторий:**

```bash
git clone https://github.com/your-username/music-tg-bot.git
cd music-tg-bot
```

2. **Создайте файл `.env` из шаблона и заполните его:**

```bash
cp .env.example .env
```

3. **Отредактируйте `.env`**, подставив свои значения:

| Переменная | Описание | Где взять |
|---|---|---|
| `BOT_TOKEN` | Токен Telegram-бота | [@BotFather](https://t.me/BotFather) |
| `SOUNDCLOUD_CLIENT_ID` | Client ID SoundCloud API | SoundCloud Dev или инспектор сети |
| `POSTGRES_PASSWORD` | Пароль PostgreSQL | придумайте свой |
| `DATABASE_URL` | Полный URL подключения к БД | формируется из остальных полей |
| `ADMIN` | Ваш Telegram ID для админ-команд | [@userinfobot](https://t.me/userinfobot) |

4. **Запустите:**

```bash
docker compose up -d
```

Бот запустится и начнёт принимать сообщения.

### Запуск без Docker

```bash
# Установите FFmpeg:
# Ubuntu/Debian: sudo apt install ffmpeg
# macOS: brew install ffmpeg

# Установите зависимости:
pip install -r requirements.txt

# Убедитесь, что PostgreSQL запущен, и задайте переменные окружения:
export BOT_TOKEN="your_token"
export SOUNDCLOUD_CLIENT_ID="your_client_id"
export DATABASE_URL="postgresql://user:password@localhost:5432/botdb"
export ADMIN="your_user_id"

# Запустите:
python bot.py
```

## Использование

- `/start` — приветствие и начало работы
- Отправьте название трека или исполнителя — бот найдёт музыку
- `/setchannels @channel1 url1 [@channel2 url2 ...]` — установить каналы для подписки (только для админа)

### Ограничения

- Бесплатно: **3 загрузки**
- После лимита — подписка на Telegram-канал для продолжения использования
- Лимит обнуляется сбросом `messages_sent` в БД

## Технологии

- **Python 3.11+** — язык разработки
- **[python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot)** — библиотека для Telegram Bot API
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** — скачивание аудио с SoundCloud
- **FFmpeg** — конвертация в MP3
- **[aiohttp](https://docs.aiohttp.org/)** — HTTP-запросы к SoundCloud API
- **[asyncpg](https://github.com/MagicStack/asyncpg)** — асинхронная работа с PostgreSQL
- **Docker / Docker Compose** — контейнеризация

## Структура проекта

```
music-tg-bot/
├── bot.py              # Основной код бота
├── Dockerfile          # Docker-образ
├── docker-compose.yml  # Docker Compose конфигурация
├── requirements.txt    # Python-зависимости
├── .env.example        # Шаблон переменных окружения
├── .gitignore          # Исключённые файлы
└── README.md           # Этот файл
```

## Безопасность

- Все секреты вынесены в `.env` — **никогда не коммитьте этот файл**
- Для локальной разработки копируйте `.env.example` → `.env` и заполните свои значения
- Файл `logs/` добавлен в `.gitignore` — логи не попадут в репозиторий
- Регулярно меняйте токены, если подозреваете утечку

## Лицензия

MIT
