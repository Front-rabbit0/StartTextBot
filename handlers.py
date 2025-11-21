import asyncio
import time
import re

from aiogram import F
from aiogram.types import Message, CallbackQuery
from aiogram.filters import CommandStart, Command
from aiogram.exceptions import TelegramNetworkError

from config import dp, bot, logger, conversations, ai_answers, user_levels, DEFAULT_LEVEL
from services import ask_gpt, translate_to_russian, simplify_english
from keyboards import get_translate_keyboard, get_main_reply_keyboard, get_level_keyboard


@dp.message(CommandStart())
async def cmd_start(message: Message):
    """
    Обработчик команды /start.
    Сбрасываем контекст для этого пользователя.
    Даём приветствие на русском с объяснением возможностей.
    """
    user_id = message.from_user.id

    # Сбрасываем историю диалога (если была)
    if user_id in conversations:
        del conversations[user_id]
        logger.info(f"История диалога для пользователя {user_id} очищена командой /start")

    await message.answer(
        "Привет! 👋\n"
        "Я бот для практики английского языка.\n\n"
        "🗣 Пиши мне сообщения на английском или на русском — я ВСЕГДА буду отвечать на английском.\n"
        "❓ Если мой ответ на английском показался сложным, нажми кнопку «Перевести 🇷🇺» под ответом, "
        "и я покажу тот же текст на русском с простыми объяснениями."
    )


@dp.message(Command("level"))
async def cmd_level(message: Message):
    """
    Команда /level:
    Показываем пользователю текущий уровень (если есть)
    и предлагаем выбрать новый из списка A1–C2 через кнопки.
    """
    user_id = message.from_user.id
    current_level = user_levels.get(user_id, DEFAULT_LEVEL)

    text = (
        "Давай выберем твой уровень английского. 🎯\n\n"
        "Это поможет мне подстраивать сложность объяснений и примеров.\n\n"
        f"Текущий сохранённый уровень: <b>{current_level}</b>\n\n"
        "Выбери уровень, который тебе ближе:\n"
        "A1–A2 — начинающий,\n"
        "B1–B2 — средний,\n"
        "C1–C2 — продвинутый."
    )

    await message.answer(
        text,
        reply_markup=get_level_keyboard()
    )


async def send_thinking_message(message: Message) -> Message | None:
    """
    Пытаемся отправить пользователю сообщение '🧠 I'm thinking...'
    Делаем до двух попыток, но:
    - ставим жёсткий таймаут на отправку (например, 3 секунды),
    - если Telegram "висит", не ждём долго и просто идём дальше без этого сообщения.
    """
    for attempt in range(2):  # максимум 2 попытки
        try:
            sent = await asyncio.wait_for(
                message.answer("🧠 I'm thinking about a good answer for you..."),
                timeout=3.0,  # <-- ключевой момент: не ждём дольше 3 секунд
            )
            return sent

        except asyncio.TimeoutError:
            # Если Telegram не ответил за 3 секунды — не блокируем работу бота
            logger.warning(
                f"Таймаут при отправке сообщения ожидания (попытка {attempt + 1}). "
                "Пропускаем сообщение 'думаю...' и продолжаем."
            )
            break  # нет смысла пытаться ещё раз прямо сейчас

        except TelegramNetworkError as e:
            logger.warning(
                f"Не удалось отправить сообщение ожидания (попытка {attempt + 1}): {e}"
            )
            await asyncio.sleep(1.0)

        except Exception:
            logger.exception("Неожиданная ошибка при отправке сообщения ожидания")
            break

    return None


def detect_level_from_free_text(text: str) -> str | None:
    """
    Пытается вытащить уровень (A1, A2, B1, B2, C1, C2) из свободного текста.
    Поддерживает как латиницу (C1), так и кириллицу (С1, В2, А2).

    Примеры фраз:
    - "Эй, бро, если что, я С1..."
    - "мой уровень B2"
    - "I think my level is A2"
    """

    # Нормализуем текст: всё в верхний регистр
    upper = text.upper()

    # Простейшая "кириллица -> латиница" для A/B/C (А/В/С)
    translit_map = {
        "А": "A",
        "В": "B",
        "С": "C",
    }
    normalized_chars = []
    for ch in upper:
        normalized_chars.append(translit_map.get(ch, ch))
    normalized = "".join(normalized_chars)

    # Ищем упоминание уровня A1–C2 в нормализованном тексте
    match = re.search(r"\b(A1|A2|B1|B2|C1|C2)\b", normalized)
    if not match:
        return None

    level = match.group(1)

    # Дополнительная простая проверка: есть ли в тексте "уровень", "level", "я", "I'm"
    keywords = ["УРОВЕНЬ", "LEVEL", "Я ", " I ", "I'M", "IM "]
    if any(kw in upper for kw in keywords):
        return level

    # Если хотим быть более строгими — можно оставить только с ключевыми словами.
    # Сейчас вернём уровень, даже если ключевых слов нет (но при желании можно закомментировать).
    return level


def detect_translation_intent(text: str) -> bool:
    """
    Определяет, просит ли пользователь перевод текста на русский.
    Работает на русском и английском языке.
    """

    text_lower = text.lower()

    patterns = [
        # Русские варианты
        r"переведи",
        r"сделай перевод",
        r"что это значит",
        r"как это переводится",
        r"переведи.*на русский",

        # Английские варианты
        r"translate to russian",
        r"translate this",
        r"give me translation",
        r"russian translation",
        r"what does it mean",
    ]

    for pattern in patterns:
        if re.search(pattern, text_lower):
            return True

    return False


@dp.message(F.text)
async def handle_text_message(message: Message):
    """
    Обработчик обычных текстовых сообщений.
    Включает:
    - показ промежуточного сообщения ("думаю..."),
    - замер времени ответа,
    - логирование текста ответа,
    - прикрепление кнопки 'Перевести' к ответу.
    """

    user_text = message.text
    user_id = message.from_user.id
    logger.info(f"Получено сообщение от {user_id}: {user_text!r}")

    # 0. Проверяем, хочет ли пользователь перевод текста
    if detect_translation_intent(user_text):
        logger.info(f"Обнаружено намерение перевода у пользователя {user_id}")

        translating = None

        # 0.1 Пытаемся отправить "Перевожу..." с таймаутом и защитой от сетевых ошибок
        for attempt in range(2):  # максимум 2 попытки
            try:
                translating = await asyncio.wait_for(
                    message.reply("🔄 Перевожу этот текст на русский..."),
                    timeout=3.0,  # не ждём ответа Telegram дольше 3 секунд
                )
                break  # успешно отправили — выходим из цикла

            except asyncio.TimeoutError:
                logger.warning(
                    f"Таймаут при отправке сообщения 'Перевожу...' "
                    f"(попытка {attempt + 1}). Пропускаем это сообщение."
                )
                # нет смысла пытаться ещё раз прямо сейчас
                break

            except TelegramNetworkError as e:
                logger.warning(
                    f"Сетевая ошибка при отправке сообщения 'Перевожу...' "
                    f"(попытка {attempt + 1}): {e}"
                )
                await asyncio.sleep(1.0)

            except Exception:
                logger.exception(
                    "Неожиданная ошибка при отправке сообщения 'Перевожу...'"
                )
                break

        # 0.2 Делаем перевод текста через существующую функцию
        translated = await translate_to_russian(user_text)

        # 0.3 Пытаемся отправить сам перевод с повторами при сетевой ошибке
        sent_translation = None
        for attempt in range(2):
            try:
                sent_translation = await message.reply(translated)
                break
            except TelegramNetworkError as e:
                logger.warning(
                    f"Сетевая ошибка при отправке перевода "
                    f"(попытка {attempt + 1}): {e}"
                )
                await asyncio.sleep(1.0)
            except Exception:
                logger.exception("Неожиданная ошибка при отправке перевода")
                break

        if sent_translation is None:
            logger.error(
                "Не удалось отправить перевод пользователю даже после повторных попыток. "
                "Скорее всего, проблемы с подключением к Telegram."
            )

        # 0.4 Пробуем удалить временное сообщение 'Перевожу...', если оно было
        if translating is not None:
            try:
                await translating.delete()
            except Exception:
                logger.exception("Не удалось удалить сообщение 'Перевожу...'")

        # Заканчиваем обработку этого сообщения — в GPT не идём
        return

    # Пытаемся вытащить уровень из свободного текста
    detected_level = detect_level_from_free_text(user_text)
    if detected_level:
        user_levels[user_id] = detected_level
        logger.info(
            f"Уровень пользователя {user_id} обновлён из текста сообщения: {detected_level}"
        )

        # Красивый блок лога про смену уровня из обычного сообщения
        print("\n================ LEVEL CHANGE ================")
        print(f"👤 User: {user_id}")
        print(f"📝 Source: free text")
        print(f"🔁 New level: {detected_level}")
        print(f"💬 User text: {user_text!r}")
        print("============================================\n")

        # Отправляем пользователю фидбек (как при выборе через кнопки)
        try:
            await message.reply(
                f"Запомнил! Теперь я буду подстраиваться под уровень {detected_level}. 🎓\n"
                "Если что, ты всегда можешь поменять уровень через /level или просто написать мне свой уровень."
            )
        except Exception:
            logger.exception("Не удалось отправить фидбек о смене уровня пользователю")

    # 1. Пытаемся отправить "думаю..." с повторной попыткой при сетевой ошибке
    waiting_message = await send_thinking_message(message)

    try:
        start_time = time.monotonic()

        # Передаём user_id, чтобы ask_gpt мог использовать/обновлять контекст
        gpt_reply = await ask_gpt(user_id, user_text)

        elapsed = time.monotonic() - start_time

        # Красивый информативный блок
        print("\n================ GPT ANSWER ================")
        print(f"👤 User: {user_id}")
        print(f"💬 User text: {user_text!r}")
        print(f"⏱ Time: {elapsed:.2f} sec")
        print(f"💬 GPT text: {gpt_reply}")
        print("============================================\n")

        # 2. Пытаемся отправить ответ с кнопками, с повтором при сетевой ошибке
        sent_message = None

        for attempt in range(2):  # максимум 2 попытки
            try:
                sent_message = await message.answer(
                    gpt_reply,
                    reply_markup=get_main_reply_keyboard(),
                )
                # если сюда дошли — отправка прошла успешно
                break

            except TelegramNetworkError as e:
                logger.warning(
                    f"Не удалось отправить основной ответ пользователю "
                    f"(попытка {attempt + 1}): {e}"
                )
                # ждём чуть-чуть и пробуем ещё раз
                await asyncio.sleep(1.0)

            except Exception:
                # любая другая ошибка — логируем и выходим без повторов
                logger.exception("Неожиданная ошибка при отправке основного ответа")
                break

        if sent_message is None:
            # Совсем не получилось отправить ответ — логируем и выходим из хендлера
            logger.error(
                "Не удалось отправить основной ответ пользователю "
                "даже после повторных попыток. "
                "Скорее всего, проблемы с соединением с Telegram."
            )
            return

        # 3. Сохраняем текст ответа, привязанный к конкретному message_id
        chat_id = sent_message.chat.id
        msg_id = sent_message.message_id
        ai_answers[(chat_id, msg_id)] = gpt_reply

        # 3. Сохраняем текст ответа, привязанный к конкретному message_id
        chat_id = sent_message.chat.id
        msg_id = sent_message.message_id
        ai_answers[(chat_id, msg_id)] = gpt_reply

    except Exception:
        logger.exception("Ошибка при обращении к OpenAI или отправке ответа")
        try:
            await message.answer("Sorry, something went wrong while talking to AI. 🛠")
        except Exception:
            logger.exception("Не удалось отправить сообщение об ошибке пользователю")

    finally:
        # 4. Убираем сообщение о "размышлении" (если оно было успешно отправлено)
        if waiting_message is not None:
            try:
                await waiting_message.delete()
            except Exception:
                # Если не получилось удалить — просто логируем и идём дальше
                logger.exception("Не удалось удалить сообщение ожидания")


@dp.callback_query(F.data == "translate")
async def handle_translate_callback(callback: CallbackQuery):
    """
    Обрабатываем нажатие на кнопку 'Перевести 🇷🇺'.
    Переводим ИМЕННО тот ответ бота, под которым была нажата кнопка.
    После перевода кнопка убирается.
    Во время перевода показываем обычное сообщение в чате: 'Перевожу...'.
    """
    try:
        # 1. Быстро отвечаем на callback, чтобы кнопка не крутилась бесконечно
        # Здесь можно не показывать текст, чтобы не мешал своим тостом
        try:
            await callback.answer()
        except Exception:
            # Не критично, если тост не отправился
            logger.exception("Не удалось отправить callback.answer")

        if not callback.message:
            return

        chat_id = callback.message.chat.id
        msg_id = callback.message.message_id
        key = (chat_id, msg_id)

        original_text = ai_answers.get(key)

        if not original_text:
            # На всякий случай, если в словаре ничего нет
            try:
                await callback.message.reply(
                    "Не удалось найти этот ответ для перевода. "
                    "Попробуй отправить новый вопрос."
                )
            except Exception:
                logger.exception("Не удалось отправить сообщение о том, что ответ не найден")
            return

        # 2. Удаляем кнопку "Перевести", чтобы её нельзя было жать снова
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            logger.exception("Не удалось удалить кнопку 'Перевести'")

        # 3. Показываем пользователю живое сообщение в чате: "Перевожу..."
        translating_message = None
        try:
            translating_message = await callback.message.reply(
                "🔄 Перевожу этот ответ на русский..."
            )
        except Exception:
            logger.exception("Не удалось отправить сообщение 'Перевожу...'")

        # 4. Делаем запрос в OpenAI для перевода
        start_time = time.monotonic()
        translated = await translate_to_russian(original_text)
        elapsed = time.monotonic() - start_time

        # Красивый лог-блок для кнопки Translate
        print("\n================ TRANSLATE BUTTON ================")
        print(f"👤 User: {callback.from_user.id}")
        print(f"💬 Original text: {original_text!r}")
        print('\n')
        print(f"🌐 Translated text: {translated}")
        print(f"⏱ Time: {elapsed:.2f} sec")
        print("============================================\n")

        # 5. Отправляем перевод как ответ на сообщение бота (reply),
        # чтобы визуально он был "под" исходным английским текстом.
        try:
            await callback.message.reply(translated)
        except Exception:
            logger.exception("Не удалось отправить сообщение с переводом")

        # 6. Удаляем временное сообщение 'Перевожу...', если оно было
        if translating_message is not None:
            try:
                await translating_message.delete()
            except Exception:
                logger.exception("Не удалось удалить сообщение 'Перевожу...'")

    except Exception:
        # Ловим любые неожиданные ошибки, чтобы бот не падал
        logger.exception("Неожиданная ошибка при обработке перевода")


@dp.callback_query(F.data == "simplify")
async def handle_simplify_callback(callback: CallbackQuery):
    """
    Обрабатываем нажатие на кнопку 'Simpler English'.
    - Берём исходный английский ответ бота.
    - Просим OpenAI переписать его более простым английским.
    - Отправляем НОВОЕ сообщение-ответ с упрощённым текстом.
    - Под новым сообщением показываем кнопку 'Перевести 🇷🇺'.
    """
    try:
        # 1. Быстро отвечаем на callback, чтобы убрать "часики" на кнопке
        try:
            await callback.answer()
        except Exception:
            logger.exception("Не удалось отправить callback.answer для simplify")

        if not callback.message:
            return

        chat_id = callback.message.chat.id
        msg_id = callback.message.message_id
        key = (chat_id, msg_id)

        original_text = ai_answers.get(key)

        if not original_text:
            # На всякий случай, если не нашли текст в словаре
            try:
                await callback.message.reply(
                    "Не удалось найти этот ответ для упрощения. "
                    "Попробуй отправить новый вопрос."
                )
            except Exception:
                logger.exception(
                    "Не удалось отправить сообщение о том, что ответ для упрощения не найден"
                )
            return

        # 2. Убираем кнопки под исходным сообщением,
        # чтобы не нажимать 'Simpler English' бесконечно
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            logger.exception("Не удалось удалить кнопки под исходным ответом")

        # 3. Показать пользователю, что идёт упрощение
        simplifying_message = None
        try:
            simplifying_message = await callback.message.reply(
                "✏️ Упрощаю этот ответ на более простой английский..."
            )
        except Exception:
            logger.exception("Не удалось отправить сообщение 'Упрощаю...'")

        # 4. Делаем запрос к OpenAI для упрощения
        start_time = time.monotonic()
        simplified_text = await simplify_english(original_text)
        elapsed = time.monotonic() - start_time

        # Красивый лог-блок для кнопки Simplify
        print("\n================ SIMPLIFY BUTTON ================")
        print(f"👤 User: {callback.from_user.id}")
        print(f"💬 Original text: {original_text!r}")
        print('\n')
        print(f"✏️ Simplified text: {simplified_text}")
        print(f"⏱ Time: {elapsed:.2f} sec")
        print("============================================\n")

        # 5. Отправляем УПРОЩЁННЫЙ ответ как reply к исходному,
        #    с одной повторной попыткой при сетевой ошибке
        simplified_message = None

        for attempt in range(2):  # максимум 2 попытки
            try:
                simplified_message = await callback.message.reply(
                    simplified_text,
                    reply_markup=get_translate_keyboard(),  # под упрощённым ответом только 'Перевести 🇷🇺'
                )
                # если сюда дошли — отправка прошла успешно, выходим из цикла
                break

            except TelegramNetworkError as e:
                # Сетевая ошибка Telegram — подождём и попробуем ещё раз
                logger.warning(
                    f"Не удалось отправить упрощённый ответ (попытка {attempt + 1}): {e}"
                )
                await asyncio.sleep(1.0)

            except Exception:
                # Любая другая ошибка — логируем и не повторяем
                logger.exception("Неожиданная ошибка при отправке упрощённого ответа")
                break

        if simplified_message is None:
            # Совсем не получилось отправить — сообщим пользователю и выходим
            try:
                await callback.message.reply(
                    "Не получилось отправить упрощённый ответ из-за проблем с соединением. "
                    "Попробуй нажать кнопку ещё раз чуть позже."
                )
            except Exception:
                logger.exception(
                    "Не удалось отправить сообщение об ошибке при упрощении ответа"
                )
            return

        # Если мы сюда дошли — всё хорошо, сохраняем текст для возможного перевода
        simp_chat_id = simplified_message.chat.id
        simp_msg_id = simplified_message.message_id
        ai_answers[(simp_chat_id, simp_msg_id)] = simplified_text

        # 6. Удаляем временное сообщение 'Упрощаю...', если оно было
        if simplifying_message is not None:
            try:
                await simplifying_message.delete()
            except Exception:
                logger.exception("Не удалось удалить сообщение 'Упрощаю...'")

    except Exception:
        logger.exception("Неожиданная ошибка при обработке упрощения текста")


@dp.callback_query(F.data.startswith("set_level_"))
async def handle_set_level_callback(callback: CallbackQuery):
    """
    Обработка выбора уровня через кнопки.
    callback.data имеет вид: 'set_level_A1', 'set_level_B2', ...
    """
    try:
        data = callback.data or ""
        parts = data.split("_")
        if len(parts) != 3:
            # Непонятный формат callback_data — просто игнорируем
            await callback.answer("Не удалось понять выбранный уровень.")
            return

        level = parts[-1]  # A1 / A2 / B1 / B2 / C1 / C2

        valid_levels = {"A1", "A2", "B1", "B2", "C1", "C2"}
        if level not in valid_levels:
            await callback.answer("Неизвестный уровень.")
            return

        user_id = callback.from_user.id

        # Сохраняем уровень в память
        user_levels[user_id] = level
        logger.info(f"Уровень пользователя {user_id} установлен через кнопку: {level}")

        # Красивый блок лога про смену уровня через кнопку
        print("\n================ LEVEL CHANGE ================")
        print(f"👤 User: {user_id}")
        print(f"📝 Source: button /level")
        print(f"🔁 New level: {level}")
        if callback.message:
            print(f"💬 Context message: {callback.message.text!r}")
        print("============================================\n")

        # Убираем клавиатуру с уровнями (чтобы не нажимать бесконечно)
        try:
            if callback.message:
                await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            logger.exception("Не удалось удалить клавиатуру выбора уровня")

        # Краткий "toast" для Telegram (маленькое всплывающее уведомление)
        try:
            await callback.answer(f"Уровень обновлён: {level}")
        except Exception:
            logger.exception("Не удалось отправить callback.answer для set_level")

        # Отдельное сообщение в чат для наглядности
        if callback.message:
            await callback.message.reply(
                f"Запомнил! Теперь я буду подстраиваться под уровень {level}. 🎓\n"
                "Если что, ты всегда можешь поменять уровень через /level "
                "или просто написать мне в сообщении свой уровень (например: 'мой уровень B2')."
            )

    except Exception:
        logger.exception("Неожиданная ошибка при обработке выбора уровня")
