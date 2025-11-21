from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def get_translate_keyboard() -> InlineKeyboardMarkup:
    """
    Клавиатура только с кнопкой 'Перевести 🇷🇺'.
    Мы будем использовать её под УПРОЩЁННЫМ ответом.
    """
    button = InlineKeyboardButton(text="Перевести 🇷🇺", callback_data="translate")
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[button]])
    return keyboard


def get_main_reply_keyboard() -> InlineKeyboardMarkup:
    """
    Клавиатура под основным ответом бота:
    - 'Simpler English' — упростить английский текст
    - 'Перевести 🇷🇺' — перевести ответ на русский
    """
    simplify_button = InlineKeyboardButton(
        text="Упростить ответ ✏️", callback_data="simplify"
    )
    translate_button = InlineKeyboardButton(
        text="Перевести 🇷🇺", callback_data="translate"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[simplify_button], [translate_button]]
    )
    return keyboard


def get_level_keyboard() -> InlineKeyboardMarkup:
    """
    Клавиатура для выбора уровня пользователя.
    Каждая кнопка устанавливает один из уровней A1–C2.
    """
    buttons = [
        [InlineKeyboardButton(text="A1 – Beginner", callback_data="set_level_A1")],
        [InlineKeyboardButton(text="A2 – Elementary", callback_data="set_level_A2")],
        [InlineKeyboardButton(text="B1 – Pre-Intermediate", callback_data="set_level_B1")],
        [InlineKeyboardButton(text="B2 – Upper-Intermediate", callback_data="set_level_B2")],
        [InlineKeyboardButton(text="C1 – Advanced", callback_data="set_level_C1")],
        [InlineKeyboardButton(text="C2 – Proficient", callback_data="set_level_C2")],
    ]

    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
    return keyboard
