import os
import asyncio
import aiohttp
from typing import List, Dict, Optional
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
import yt_dlp
import tempfile
import logging

import ssl
import urllib3

import asyncpg
from datetime import datetime
from contextlib import asynccontextmanager

# Отключаем проверку SSL глобально
ssl._create_default_https_context = ssl._create_unverified_context
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Создаем папку для логов
LOG_DIR = '/app/logs'
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(f'{LOG_DIR}/my_app.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Конфигурация
BOT_TOKEN = os.getenv('BOT_TOKEN', '_')
SOUNDCLOUD_CLIENT_ID = os.getenv('SOUNDCLOUD_CLIENT_ID', '_')
DATABASE_URL = os.getenv('DATABASE_URL', '_')
ADMIN = int(os.getenv('ADMIN', '0'))


# Функции для работы с базой данных
async def init_db():
    """Инициализация базы данных"""
    max_retries = 5
    for attempt in range(max_retries):
        try:
            conn = await asyncpg.connect(DATABASE_URL)
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT UNIQUE NOT NULL,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    started_at TIMESTAMP DEFAULT NOW(),
                    last_activity TIMESTAMP DEFAULT NOW(),
                    is_blocked BOOLEAN DEFAULT FALSE,
                    messages_sent INTEGER DEFAULT 0
                )
            ''')
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS channels (
                    id SERIAL PRIMARY KEY,
                    username TEXT NOT NULL,
                    url TEXT NOT NULL,
                    UNIQUE(username, url)
                )
            ''')
            await conn.close()
            logger.info("✅ База данных инициализирована")
            return
        except Exception as e:
            logger.warning(f"⚠️ Попытка {attempt + 1}/{max_retries}: Не удалось подключиться к БД: {e}")
            if attempt < max_retries - 1:
                await asyncio.sleep(5)
            else:
                logger.error("❌ Не удалось подключиться к БД после всех попыток")


@asynccontextmanager
async def get_connection():
    """Контекстный менеджер для подключения к БД"""
    try:
        conn = await asyncpg.connect(DATABASE_URL)
        try:
            yield conn
        finally:
            await conn.close()
    except Exception as e:
        logger.error(f"❌ Ошибка подключения к БД: {e}")
        yield None  # Возвращаем None вместо соединения


async def save_user(update: Update):
    """Сохраняет/обновляет пользователя"""
    try:
        user = update.effective_user
        async with get_connection() as conn:
            await conn.execute('''
                INSERT INTO users (user_id, username, first_name, last_name, last_activity)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (user_id) 
                DO UPDATE SET 
                    username = EXCLUDED.username,
                    first_name = EXCLUDED.first_name,
                    last_name = EXCLUDED.last_name,
                    last_activity = EXCLUDED.last_activity,
                    is_blocked = FALSE
            ''', user.id, user.username, user.first_name, user.last_name, datetime.now())
    except Exception as e:
        logger.error(f"❌ Ошибка сохранения пользователя: {e}")

async def update_user_activity(update: Update):
    """Обновляет время последней активности"""
    try:
        user = update.effective_user
        async with get_connection() as conn:
            await conn.execute(
                'UPDATE users SET last_activity = $1 WHERE user_id = $2',
                datetime.now(), user.id
            )
    except Exception as e:
        logger.error(f"❌ Ошибка обновления активности: {e}")

async def mark_user_blocked(user_id: int):
    """Помечает пользователя как заблокированного"""
    try:
        async with get_connection() as conn:
            if conn:
                result = await conn.execute(
                    'UPDATE users SET is_blocked = TRUE, last_activity = $1 WHERE user_id = $2',
                    datetime.now(), user_id
                )
                logger.info(f"✅ Пользователь {user_id} помечен как заблокированный")
                
                # Проверяем что запрос выполнился
                if "UPDATE" in result:
                    logger.info(f"✅ Запрос выполнен успешно: {result}")
                else:
                    logger.warning(f"⚠️ Запрос не изменил данные: {result}")
    except Exception as e:
        logger.error(f"❌ Ошибка отметки блокировки для пользователя {user_id}: {e}")
        
async def increment_messages_sent(user_id: int):
    """Увеличивает счетчик отправленных сообщений"""
    try:
        async with get_connection() as conn:
            await conn.execute(
                'UPDATE users SET messages_sent = messages_sent + 1 WHERE user_id = $1',
                user_id
            )
    except Exception as e:
        logger.error(f"❌ Ошибка увеличения счетчика: {e}")


async def is_user_subscribed(bot, user_id: int) -> bool:
    
    async with get_connection() as conn:
        channels = await conn.fetch("SELECT username FROM channels")
        if not channels:
            return True # Если нет каналов, пропускаем проверку
        
    for ch in channels:
        username = ch["username"]
        try:
            chat_member = await bot.get_chat_member(chat_id=username, user_id=user_id)
            if chat_member.status not in ["member", "administrator", "creator"]:
                return False
        except:
            return False
        return True

async def send_subscription_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    async with get_connection() as conn:
        channels = await conn.fetch("SELECT url FROM channels")

    keyboard = []

    for ch in channels:
        keyboard.append([
            InlineKeyboardButton("📢 Подписаться", url=ch["url"])
        ])

    keyboard.append([
        InlineKeyboardButton("🔄 Проверить подписку", callback_data="check_subs")
    ])

    await update.callback_query.message.reply_text(
        "Пожалуйста, подпишись на наш канал для использования бота.\n"
        "Это помогает нам радовать тебя удобными инструментами ❤️",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )




async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обрабатывает ошибки, в том числе блокировку бота"""
    error = context.error
    
    # Логируем все ошибки для отладки
    if error:
        logger.error(f"❌ Ошибка бота: {error}")
    
    # Если ошибка связана с блокировкой бота
    if error and any(blocked_msg in str(error).lower() for blocked_msg in [
        "bot was blocked by the user", 
        "forbidden", 
        "user is deactivated"
    ]):
        user_id = None
        
        # Получаем user_id из разных типов update
        if update and update.effective_user:
            user_id = update.effective_user.id
        elif update and update.message:
            user_id = update.message.from_user.id
        elif update and update.callback_query:
            user_id = update.callback_query.from_user.id
        
        if user_id:
            logger.info(f"🔍 Обнаружена блокировка бота пользователем {user_id}")
            await mark_user_blocked(user_id)
        else:
            logger.warning("⚠️ Не удалось определить user_id для блокировки")






class SoundCloudSearch:
    def __init__(self, client_id: str):
        self.client_id = client_id
    
    async def search_tracks(self, query: str, limit: int = 10, offset: int = 0) -> Dict:
        """
        Поиск треков с пагинацией через offset
        """
        url = "https://api-v2.soundcloud.com/search/tracks"
        params = {
            'q': query,
            'facet': 'genre',
            'client_id': self.client_id,
            'limit': limit,
            'offset': offset,
            'linked_partitioning': 1,
            'app_version': '1763973161',
            'app_locale': 'en'
        }
        
        headers = {
            'Accept': 'application/json, text/javascript, */*; q=0.01',
            'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
            'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36',
            'Referer': 'https://soundcloud.com/'
        }
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, params=params, headers=headers, timeout=15) as response:
                    if response.status == 200:
                        return await response.json()
                    else:
                        return {}
        except Exception as e:
            print(f"Search error: {e}")
            return {}
    
    def _parse_tracks(self, data: Dict) -> List[Dict]:
        """Парсинг треков из ответа"""
        tracks = []
        
        if 'collection' not in data:
            return tracks
        
        for item in data['collection']:
            if item.get('kind') == 'track':
                duration_ms = item.get('duration', 0)
                minutes = duration_ms // 60000
                seconds = (duration_ms % 60000) // 1000
                
                track_info = {
                    'title': item.get('title', ''),
                    'artist': item.get('user', {}).get('username', ''),
                    'track_url': item.get('permalink_url', ''),
                    'duration': f"{minutes}:{seconds:02d}",
                    'duration_ms': duration_ms,
                    'id': item.get('id')
                }
                
                if track_info['title'] and track_info['track_url']:
                    tracks.append(track_info)
        
        return tracks

async def download_track(track_url: str) -> Optional[str]:
    """
    Скачивает трек во временный файл и возвращает путь
    """
    with tempfile.NamedTemporaryFile(delete=False, suffix='.mp3') as temp_file:
        temp_path = temp_file.name
    
    ydl_opts = {
        'format': 'bestaudio/best',
        'outtmpl': temp_path.replace('.mp3', '.%(ext)s'),
        'postprocessors': [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '192',
        }],
        'quiet': True,
        'http_headers': {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': '*/*',
            'Accept-Language': 'en-US,en;q=0.5',
        },

        'retries': 10,                    # Количество повторных попыток
        'fragment_retries': 10,           # Повторные попытки для фрагментов (чанков)
        'skip_unavailable_fragments': False,  # Не пропускать недоступные фрагменты
        'retry_sleep_functions': {'http': lambda n: 0.1},  # Задержка между попытками (5 сек)
    }
    
    try:
        await asyncio.get_event_loop().run_in_executor(
            None, 
            lambda: yt_dlp.YoutubeDL(ydl_opts).download([track_url])
        )
        return temp_path
    except Exception as e:
        print(f"Download error: {e}")
        # Удаляем временный файл при ошибке
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        return None

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    # Сохраняем пользователя в БД
    await save_user(update)
    
    welcome_text = (
        "🎧 Напиши мне имя артиста или название песни и я найду его для тебя!\n\n"
        "Ищи музыку и делись с друзьями! Бот без рекламы и без ограничений!"
    )
    await update.message.reply_text(welcome_text)

async def set_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if user.id != ADMIN:
        await update.message.reply_text("Вы не админ)")
        return

    args = context.args
    
    if not args or len(args) % 2 != 0:
        await update.message.reply_text(
            "Использование:\n"
            "/setchannels @username1 url1 [@username2 url2 ...]\n\n"
            "⚠️ Передавайте данные парами: username + url"
        )
        return

    channels = []
    # Собираем пары: username + url
    for i in range(0, len(args), 2):
        username = args[i]
        url = args[i + 1]

        if not username.startswith("@"):
            await update.message.reply_text(f"Некорректный username: {username}")
            return

        if not url.startswith("http"):
            await update.message.reply_text(f"Некорректная ссылка: {url}")
            return

        channels.append((username, url))

    async with get_connection() as conn:
        await conn.execute("DELETE FROM channels")

        for username, url in channels:
            await conn.execute(
                "INSERT INTO channels (username, url) VALUES ($1, $2)",
                username, url
            )

    text = "\n".join([f"{u} → {l}" for u, l in channels])
    await update.message.reply_text("Каналы успешно обновлены:\n\n" + text)



async def handle_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик поисковых запросов"""
    
    # Обновляем активность пользователя
    await update_user_activity(update)

    query = update.message.text.strip()
    
    if not query:
        await update.message.reply_text("🎧 Пожалуйста, введите запрос для поиска")
        return
    
    # Отправляем сообщение о поиске и запоминаем его
    search_message = await update.message.reply_text("🔍 Ищу музыку...")
    
    # Сохраняем запрос пользователя в context.user_data
    context.user_data.update({
        'current_query': query,
        'current_offset': 0,
        'total_tracks': 0,
        'search_message_id': search_message.message_id
    })
    
    # Выполняем поиск
    sc_search = SoundCloudSearch(SOUNDCLOUD_CLIENT_ID)
    search_data = await sc_search.search_tracks(query, limit=10, offset=0)
    
    if not search_data:
        await search_message.edit_text("❌ Не удалось найти треки. Попробуйте другой запрос.")
        return
    
    # Получаем общее количество треков из total_results
    total_tracks = search_data.get('total_results', 0)
    
    tracks = sc_search._parse_tracks(search_data)
    
    if not tracks:
        await search_message.edit_text("❌ По вашему запросу ничего не найдено")
        return
    
    # Обновляем сессию пользователя в context.user_data
    context.user_data.update({
        'current_tracks': tracks,
        'total_tracks': total_tracks,
        'current_page': 1,
        'current_offset': 0
    })
    
    # Редактируем сообщение о поиске на результаты
    await send_tracks_message(update, context, search_message)

async def send_tracks_message(update: Update, context: ContextTypes.DEFAULT_TYPE, message_to_edit=None):
    """Отправляет сообщение со списком треков и кнопками"""
    user_data = context.user_data
    
    if not user_data.get('current_tracks'):
        return
    
    tracks = user_data['current_tracks']
    current_page = user_data['current_page']
    total_tracks = user_data['total_tracks']
    total_pages = (total_tracks + 9) // 10  # Округляем вверх
    
    # Создаем клавиатуру с треками
    keyboard = []
    for i, track in enumerate(tracks):
        button_text = f"{track['duration']} {track['artist']} - {track['title']}"
        callback_data = f"track_{i}"
        keyboard.append([InlineKeyboardButton(button_text, callback_data=callback_data)])
    
    # Кнопки навигации
    nav_buttons = []
    
    # Кнопка "<<"
    if current_page > 1:
        nav_buttons.append(InlineKeyboardButton("<<", callback_data="prev_page"))
    
    # Кнопка с номером страницы
    nav_buttons.append(InlineKeyboardButton(f"{current_page}/{total_pages}", callback_data="noop"))
    
    # Кнопка ">>"
    if current_page < total_pages:
        nav_buttons.append(InlineKeyboardButton(">>", callback_data="next_page"))
    
    if nav_buttons:
        keyboard.append(nav_buttons)
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    text = f"🎵 Музыка по запросу: '{user_data['current_query']}'\n\nВыберите трек:"
    
    # Отправляем или редактируем сообщение
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=reply_markup)
    elif message_to_edit:
        await message_to_edit.edit_text(text, reply_markup=reply_markup)
    else:
        await update.message.reply_text(text, reply_markup=reply_markup)

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик callback'ов от кнопок"""
    
    query = update.callback_query
    await query.answer()
    
    user_data = context.user_data
    data = query.data

    if data == "check_subs":
        user_id = query.from_user.id
        subscribed = await is_user_subscribed(context.bot, user_id)
        logger.info(f'{user_id} подписан {subscribed}')
        if subscribed:
            await query.message.reply_text("🎉 Большое спасибо за поддержку!\nДоступ к загрузке треков разблокирован")
        else:
            await send_subscription_request(update, context)
        return
    
    if data == "noop":
        return
    
    if not user_data.get('current_tracks'):
        await query.edit_message_text("❌ Сессия истекла. Начните поиск заново.")
        return
    
    if data == "next_page":
        # Загрузка следующей страницы
        current_page = user_data['current_page']
        current_offset = current_page * 10  # 10 треков на странице
        
        if current_offset >= user_data['total_tracks']:
            await query.answer("Это последняя страница")
            return
        
        # Показываем что загружаем (но не меняем сообщение)
        await query.answer("Загружаем следующую страницу...")
        
        sc_search = SoundCloudSearch(SOUNDCLOUD_CLIENT_ID)
        search_data = await sc_search.search_tracks(
            query=user_data['current_query'], 
            limit=10, 
            offset=current_offset
        )
        
        if search_data and search_data.get('collection'):
            tracks = sc_search._parse_tracks(search_data)
            if tracks:
                user_data.update({
                    'current_tracks': tracks,
                    'current_page': current_page + 1,
                    'current_offset': current_offset
                })
                await send_tracks_message(update, context)
            else:
                await query.answer("Не удалось загрузить треки", show_alert=True)
        else:
            await query.answer("Ошибка при загрузке", show_alert=True)
    
    elif data == "prev_page":
        # Загрузка предыдущей страницы
        current_page = user_data['current_page']
        if current_page <= 1:
            await query.answer("Это первая страница")
            return
        
        prev_offset = (current_page - 2) * 10  # offset для предыдущей страницы
        
        # Показываем что загружаем (но не меняем сообщение)
        await query.answer("Загружаем предыдущую страницу...")
        
        sc_search = SoundCloudSearch(SOUNDCLOUD_CLIENT_ID)
        search_data = await sc_search.search_tracks(
            query=user_data['current_query'], 
            limit=10, 
            offset=prev_offset
        )
        
        if search_data and search_data.get('collection'):
            tracks = sc_search._parse_tracks(search_data)
            if tracks:
                user_data.update({
                    'current_tracks': tracks,
                    'current_page': current_page - 1,
                    'current_offset': prev_offset
                })
                await send_tracks_message(update, context)
            else:
                await query.answer("Не удалось загрузить треки", show_alert=True)
        else:
            await query.answer("Ошибка при загрузке", show_alert=True)
    
    elif data.startswith("track_"):
        # Обработка выбора трека
        track_index = int(data.split("_")[1])
        tracks = user_data['current_tracks']
        
        if track_index < len(tracks):
            track = tracks[track_index]
            await download_and_send_track(update, context, track)

async def download_and_send_track(update: Update, context: ContextTypes.DEFAULT_TYPE, track: Dict):
    user_id = update.callback_query.from_user.id

    # Проверяем messages_sent
    async with get_connection() as conn:
        row = await conn.fetchrow("SELECT messages_sent FROM users WHERE user_id=$1", user_id)
        sent = row["messages_sent"] if row else 0
    
    logger.info(f'У {user_id} отправлено {sent} треков')

    if sent >= 3:
        subscribed = await is_user_subscribed(context.bot, user_id)
        logger.info(f'{user_id} подписан на канал {subscribed}')
        if not subscribed:
            await send_subscription_request(update, context)
            return


    """Скачивает и отправляет трек пользователю"""
    query = update.callback_query
    
    # Отправляем сообщение о том, что трек отправляется
    loading_message = await query.message.reply_text(
        f"⏳ **Отправляю трек, пожалуйста, подождите**",
        parse_mode='Markdown'
    )
    
    file_path = None
    try:

        
        file_path = await download_track(track['track_url'])
        
        if file_path and os.path.exists(file_path):
            file_size = os.path.getsize(file_path) / (1024 * 1024)  # Размер в MB
            
            try:
                # Отправляем аудио файл с увеличенным таймаутом
                with open(file_path, 'rb') as audio_file:
                    caption = (
                        "[🎵 Ищи и делись музыкой без рекламы и ограничений](https://t.me/music_pesni_scachat_bot?start)"
                    )
                    
                    audio_message = await context.bot.send_audio(
                        chat_id=query.message.chat_id,
                        audio=InputFile(audio_file, filename=f"{track['artist']} - {track['title']}.mp3"),
                        title=track['title'][:64],  # Ограничение длины названия
                        performer=track['artist'][:64],  # Ограничение длины исполнителя
                        caption=caption,
                        parse_mode='Markdown',
                        read_timeout=60,  # Увеличиваем таймаут чтения
                        write_timeout=60,  # Увеличиваем таймаут записи
                        connect_timeout=40  # Увеличиваем таймаут соединения
                    )

                    # Увеличиваем счетчик отправленных сообщений
                    user_id = query.from_user.id
                    await increment_messages_sent(user_id)
                
                # Удаляем сообщение о загрузке после успешной отправки
                await loading_message.delete()

                # ВОССТАНАВЛИВАЕМ КЛАВИАТУРУ после успешной отправки
                # Используем try-except чтобы избежать ошибки если сообщение уже было изменено
                try:
                    await send_tracks_message(update, context)
                except Exception as e:
                    logger.warning(f"Could not restore keyboard (message might be already modified): {e}")
                
            except Exception as e:
                # Если ошибка при отправке, обновляем сообщение о загрузке на сообщение об ошибке
                await loading_message.edit_text(
                    f"❌ **Ошибка при отправке:** {track['artist']} - {track['title']}\n"
                    f"Ошибка: {str(e)}\n\n"
                    "⚠️ Попробуйте выбрать другой трек или повторить позже.",
                    parse_mode='Markdown'
                )
                logger.error(f"Send audio error: {e}")
        else:
            # Если не удалось скачать, обновляем сообщение о загрузке на сообщение об ошибке
            await loading_message.edit_text(
                f"❌ **Не удалось скачать трек:** {track['artist']} - {track['title']}\n"
                "⚠️ Возможно, трек недоступен для скачивания.\n"
                "Попробуйте выбрать другой трек.",
                parse_mode='Markdown'
            )
            
    except asyncio.TimeoutError:
        await loading_message.edit_text(
            f"❌ **Таймаут при обработке:** {track['artist']} - {track['title']}\n"
            "⏰ Слишком долгое скачивание или отправка.\n"
            "Попробуйте выбрать другой трек или повторить позже.",
            parse_mode='Markdown'
        )
    except Exception as e:
        # Обрабатываем любые другие ошибки
        await loading_message.edit_text(
            f"❌ **Произошла ошибка:** {track['artist']} - {track['title']}\n"
            f"Ошибка: {str(e)[:100]}...\n\n"
            "⚠️ Попробуйте выбрать другой трек.",
            parse_mode='Markdown'
        )
        logger.error(f"Download and send error: {e}")
    finally:
        # Удаляем временный файл если он существует
        if file_path and os.path.exists(file_path):
            try:
                os.unlink(file_path)
            except Exception as e:
                logger.error(f"Error deleting temp file: {e}")

def main():
    """Запуск бота"""

    # Инициализируем базу данных
    def init_db_async():
        asyncio.run(init_db())

    import threading
    db_thread = threading.Thread(target=init_db_async)
    db_thread.daemon = True
    db_thread.start()


    application = Application.builder().token(BOT_TOKEN).build()
    
    # Обработчики
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("setchannels", set_channels))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_search))
    application.add_handler(CallbackQueryHandler(handle_callback))
    
    # Добавляем обработчик ошибок
    application.add_error_handler(error_handler)
    
    print("Бот запущен...")
    application.run_polling()

if __name__ == "__main__":
    main()