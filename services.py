import asyncio
import logging
import time

from config import (
    openai_client,
    conversations,
    ai_answers,
    MAX_HISTORY_MESSAGES,
    user_levels,
    DEFAULT_LEVEL,
)

logger = logging.getLogger(__name__)

LEVEL_INSTRUCTIONS = {
    "A1": (
        "The user is a BEGINNER (A1). "
        "Use very simple words and very short sentences. "
        "Avoid complex grammar and idioms. "
        "Explain things in a very basic way, step by step."
    ),
    "A2": (
        "The user is an ELEMENTARY learner (A2). "
        "Use simple vocabulary and short sentences. "
        "You may use basic past and future forms, but stay clear and slow."
    ),
    "B1": (
        "The user is a PRE-INTERMEDIATE learner (B1). "
        "Use everyday vocabulary and medium-length sentences. "
        "You can use basic grammar structures, but avoid rare or very advanced words."
    ),
    "B2": (
        "The user is an UPPER-INTERMEDIATE learner (B2). "
        "Use natural English with some advanced vocabulary, "
        "but still explain complex ideas simply when needed."
    ),
    "C1": (
        "The user is an ADVANCED learner (C1). "
        "You may use more complex vocabulary and grammar, "
        "but stay clear and structured in your explanations."
    ),
    "C2": (
        "The user is a NEAR-NATIVE speaker (C2). "
        "You can use fully natural, fluent English with advanced vocabulary, "
        "idioms and nuanced explanations."
    ),
}


def get_level_for_user(user_id: int) -> str:
    """
    Возвращает уровень пользователя, если он сохранён,
    иначе — уровень по умолчанию.
    """
    return user_levels.get(user_id, DEFAULT_LEVEL)


async def ask_gpt(user_id: int, user_text: str) -> str:
    """
    Отправляем текст пользователя в GPT и возвращаем ответ.
    Всегда отвечаем НА АНГЛИЙСКОМ, даже если пользователь пишет по-русски.
    """

    # Берём историю диалога
    history = conversations.get(user_id, [])

    # Определяем уровень пользователя
    level = get_level_for_user(user_id)
    level_instruction = LEVEL_INSTRUCTIONS.get(level, "")

    # Базовое системное сообщение — "кто я и как отвечаю"
    system_message = {
        "role": "system",
        "content": (
            "You are a friendly English tutor. "
            "Always answer in English, even if the user writes in another language (for example, Russian). "
            "Do NOT switch to Russian in your answers. "
            "VERY IMPORTANT: Do NOT start your answers with greetings like 'Hi', 'Hello', 'Hey'. "
            "Answer directly to the user's question or request. "
            "Use natural, human-like English. "
            "Keep explanations simple and clear, using 2–3 short sentences "
            "unless the user asks for a long explanation. "
            "When the user asks for examples (words like 'example', "
            "'examples', 'sample sentence'), provide 2–3 short examples "
            "and add one brief comment explaining the pattern or grammar. "
            # Вот здесь добавляем уровень:
            f"{level_instruction} "
            "If the user's real level seems much higher or lower than this, "
            "you may gently adapt your explanations, but keep the target level in mind."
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
                "completion_details: "
                f"reasoning_tokens={getattr(details, 'reasoning_tokens', None)}, "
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


async def translate_to_russian(text: str) -> str:
    """
    Просим модель перевести переданный текст на простой русский язык.
    Добавлены:
    - усиленная инструкция "никогда не возвращать пустой ответ",
    - до 2 попыток перевода, если ответ почему-то пустой.
    """
    system_prompt = (
        "You are a translation assistant. "
        "Your ONLY job is to translate the user's message from English to Russian. "
        "Always answer in Russian. "
        "Use simple, clear Russian. "
        "If the text is long or contains lists, you STILL must produce a helpful answer: "
        "you may shorten or summarise parts, but NEVER return an empty message. "
        "If some parts are hard to translate, explain them briefly in Russian instead. "
        "IMPORTANT: Never respond with an empty message."
    )

    # Делаем до 2 попыток перевода
    for attempt in range(2):
        try:
            response = openai_client.chat.completions.create(
                model="gpt-5-nano",
                messages=[
                    {
                        "role": "system",
                        "content": system_prompt,
                    },
                    {"role": "user", "content": text},
                ],
                max_completion_tokens=512,
                reasoning_effort="minimal",
                verbosity="low",
            )

            message = response.choices[0].message
            reply_text = (message.content or "").strip()

            if reply_text:
                # Успешный перевод
                return reply_text

            # Если модель вернула пустоту — логируем и пробуем ещё раз
            logging.warning(
                f"Пустой ответ модели при переводе (попытка {attempt + 1}). "
                "Пробуем ещё раз..."
            )

        except Exception:
            # Логируем ошибку и пробуем ещё раз (если есть вторая попытка)
            logging.exception(
                f"Ошибка при обращении к OpenAI в translate_to_russian "
                f"(попытка {attempt + 1})"
            )
            await asyncio.sleep(1.0)

    # Если после всех попыток так и не получилось получить перевод —
    # возвращаем понятное сообщение.
    return (
        "Не получилось перевести этот текст автоматически. 😔\n"
        "Скорее всего, он слишком длинный или сложный по структуре.\n"
        "Попробуй попросить меня перевести только одну часть или переформулировать запрос."
    )


async def simplify_english(text: str) -> str:
    """
    Переписать английский текст более простым английским.
    - Всегда отвечаем на английском.
    - Используем более простой словарь (уровень A2–B1).
    - Делаем фразы короче и понятнее.
    - Не добавляем лишних приветствий/пояснений — только упрощённый текст.
    """
    system_prompt = (
        "You are an English tutor. "
        "Rewrite the user's message in simpler English. "
        "Target level: A2–B1 (beginner to pre-intermediate). "
        "Use short, clear sentences. "
        "Keep the original meaning, but make vocabulary and grammar easier. "
        "Do NOT translate into other languages. "
        "Do NOT explain what you are doing. "
        "Just return the simplified English text. "
        "IMPORTANT: Never respond with an empty message."
    )

    for attempt in range(2):
        try:
            response = openai_client.chat.completions.create(
                model="gpt-5-nano",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": text},
                ],
                max_completion_tokens=512,
                reasoning_effort="minimal",
                verbosity="low",
            )

            message = response.choices[0].message
            reply_text = (message.content or "").strip()

            if reply_text:
                return reply_text

            logging.warning(
                f"Пустой ответ модели при упрощении (попытка {attempt + 1}). "
                "Пробуем ещё раз..."
            )

        except Exception:
            logging.exception(
                f"Ошибка при обращении к OpenAI в simplify_english "
                f"(попытка {attempt + 1})"
            )
            await asyncio.sleep(1.0)

    return (
        "Sorry, I couldn't simplify this answer automatically. "
        "Please try asking me to explain only one part or rephrase your question."
    )
