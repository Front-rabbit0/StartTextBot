import logging
import os
import sys  # <-- добавляем
from typing import Dict, Tuple

from aiogram import Bot, Dispatcher
from dotenv import load_dotenv
from openai import OpenAI

# Включаем логирование, чтобы видеть, что делает бот.
# ВАЖНО: отправляем логи в stdout, чтобы в PyCharm они не были красными.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
    stream=sys.stdout,  # <-- ключевая строка: теперь не stderr, а stdout
)

logger = logging.getLogger(__name__)

# Загружаем переменные из .env файла
load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

if TELEGRAM_BOT_TOKEN is None:
    raise ValueError("Не найден TELEGRAM_BOT_TOKEN. Проверьте файл .env")

if OPENAI_API_KEY is None:
    raise ValueError("Не найден OPENAI_API_KEY. Проверьте файл .env")

# Создаём клиентов для Telegram и OpenAI
bot = Bot(token=TELEGRAM_BOT_TOKEN)
dp = Dispatcher()
openai_client = OpenAI(api_key=OPENAI_API_KEY)

# Память диалогов: user_id -> список сообщений [{"role": "...", "content": "..."}]
conversations: Dict[int, list[dict[str, str]]] = {}

# Хранилище ответов бота: (chat_id, message_id) -> текст ответа НА АНГЛИЙСКОМ
ai_answers: Dict[Tuple[int, int], str] = {}

# Уровень пользователя: user_id -> строка уровня ("A1", "A2", "B1", "B2", "C1", "C2")
user_levels: Dict[int, str] = {}

# Уровень по умолчанию, если пользователь ещё ничего не выбрал
DEFAULT_LEVEL = "B1"

# Максимальное количество сообщений истории на пользователя (user+assistant вместе)
MAX_HISTORY_MESSAGES = 10  # например, 5 последних пар "вопрос-ответ"
