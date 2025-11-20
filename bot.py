import asyncio
import logging
import os
import time  # для замера времени

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import CommandStart
from dotenv import load_dotenv
from openai import OpenAI

# Включаем логирование, чтобы видеть, что делает бот
logging.basicConfig(level=logging.INFO)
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
conversations: dict[int, list[dict[str, str]]] = {}

# Максимальное количество сообщений истории на пользователя (user+assistant вместе)
MAX_HISTORY_MESSAGES = 10  # например, 5 последних пар "вопрос-ответ"


async def ask_gpt(user_id: int, user_text: str) -> str:
    """
    Отправляем текст пользователя в GPT и возвращаем ответ.
    Добавляем и используем контекст диалога для этого user_id.
    Гарантируем, что вернём НЕПУСТУЮ строку.
    """

    # Берём историю диалога для этого пользователя (если её ещё нет — берём пустой список)
    history = conversations.get(user_id, [])

    # Базовое системное сообщение — "кто я и как отвечаю"
    system_message = {
        "role": "system",
        "content": (
            "You are a friendly English tutor."
            "Speak in natural, human-like English and avoid repeating the same phrasing in different replies."
            "Keep explanations simple and clear, using 2–3 short sentences unless the user asks for a long explanation."
            "When the user asks for examples (words like 'example', 'examples', 'sample sentence'), provide 2–3 short examples and add one brief comment explaining the pattern or grammar."
    ),
    }

    # Собираем messages для отправки в OpenAI:
    # system + история (user+assistant) + текущее сообщение пользователя
    messages = [system_message] + history + [
        {"role": "user", "content": user_text}
    ]

    response = openai_client.chat.completions.create(
        model="gpt-5-nano",  # нужная тебе модель
        messages=messages,
        max_completion_tokens=512,
        reasoning_effort="minimal",
        verbosity="low",
        # temperature=0.5,
        # top_p=0.9,
    )

    message = response.choices[0].message
    reply_text = (message.content or "").strip()

    # Логируем использование токенов (если есть данные)
    try:
        usage = response.usage
        logger.info(
            f"usage: prompt_tokens={usage.prompt_tokens}, "
            f"completion_tokens={usage.completion_tokens}"
        )
        details = getattr(usage, "completion_tokens_details", None)
        if details:
            logger.info(
                f"completion_details: reasoning_tokens="
                f"{getattr(details, 'reasoning_tokens', None)}, "
                f"accepted_prediction_tokens="
                f"{getattr(details, 'accepted_prediction_tokens', None)}"
            )
    except Exception:
        pass

    # Если модель ничего видимого не вернула — запасной текст
    if not reply_text:
        logger.warning(f"Пустой видимый ответ от OpenAI: {response!r}")
        reply_text = (
            "Sorry, I thought too much and didn't finish my answer. "
            "Could you ask the question again in a simpler way?"
        )

    # Обновляем историю:
    # добавляем текущее сообщение пользователя и ответ ассистента
    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": reply_text})

    # Обрезаем историю, чтобы не раздувалась до бесконечности
    if len(history) > MAX_HISTORY_MESSAGES:
        history = history[-MAX_HISTORY_MESSAGES:]

    # Сохраняем обновлённую историю обратно в словарь
    conversations[user_id] = history

    return reply_text


@dp.message(CommandStart())
async def cmd_start(message: Message):
    """
    Обработчик команды /start.
    Заодно очищаем контекст для этого пользователя (новый "чистый" диалог).
    """
    user_id = message.from_user.id
    # Сбрасываем историю диалога (если была)
    if user_id in conversations:
        del conversations[user_id]
        logger.info(f"История диалога для пользователя {user_id} очищена командой /start")

    await message.answer(
        "Hi! 👋\n"
        "I am your English practice bot.\n"
        "Just write me a message in English, and I will reply."
    )


@dp.message(F.text)
async def handle_text_message(message: Message):
    """
    Обработчик обычных текстовых сообщений.
    Включает:
    - показ промежуточного сообщения ("думаю..."),
    - замер времени ответа,
    - логирование текста ответа.
    """

    user_text = message.text
    user_id = message.from_user.id
    logger.info(f"Получено сообщение от {user_id}: {user_text!r}")

    # Живое сообщение — улучшение UX
    waiting_message = await message.answer("🧠 I'm thinking about a good answer for you...")

    try:
        start_time = time.monotonic()

        # Передаём user_id, чтобы ask_gpt мог использовать/обновлять контекст
        gpt_reply = await ask_gpt(user_id, user_text)

        elapsed = time.monotonic() - start_time
        logger.info(f"Ответ от OpenAI получен за {elapsed:.2f} сек")
        logger.info(f"Текст ответа GPT: {gpt_reply!r}")

        await message.answer(gpt_reply)

    except Exception:
        logger.exception("Ошибка при обращении к OpenAI")
        await message.answer("Sorry, something went wrong while talking to AI. 🛠")

    finally:
        # Убираем сообщение о "размышлении"
        try:
            await waiting_message.delete()
        except Exception:
            pass


async def main():
    """
    Точка входа: запускаем бота в режиме long polling.
    """
    logger.info("Бот запускается...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
