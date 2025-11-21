import asyncio

from config import bot, dp, logger
import handlers  # ВАЖНО: импорт нужен, чтобы зарегистрировать хендлеры


async def main():
    """
    Точка входа: запускаем бота в режиме long polling.
    """
    logger.info("Бот запускается...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
