"""
Точка входа приложения.

Инициализирует БД и запускает Telegram-бота через polling.
"""

import asyncio
import logging
import os
from logging.handlers import RotatingFileHandler

from app.bot.bot import bot, dp, setup_bot_commands
from app.bot.handlers import (
    calculation_router,
    discounts_router,
    excel_router,
    image_router,
    kp_router,
    manual_input_router,
    materials_router,
    nav_router,
    order_router,
    price_router,
    project_router,
    start_router,
)
from app.bot.middlewares import AllowlistMiddleware
from app.config import mask_database_url, settings
from app.db import init_db

# Логирование
# Уровень берётся из LOG_LEVEL (по умолчанию INFO — DEBUG слишком шумный для прода,
# пишет base64 изображений и полные ответы LLM).
# Ротация: до 10МБ на файл, 3 бэкапа — защищает от переполнения диска.
_log_level = getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO)
logging.basicConfig(
    level=_log_level,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        RotatingFileHandler(
            "bot_debug.log", maxBytes=10_000_000, backupCount=3, encoding="utf-8"
        ),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


async def main():
    """Главная функция запуска приложения."""

    # 0. Проверяем критичные настройки до старта: в prod пустой
    # ADMIN_TELEGRAM_IDS означает, что управлять прайсом некому (P0-05).
    settings.validate_startup()

    logger.info("🚀 Запуск мебельного калькулятора...")
    if not settings.admin_ids:
        logger.warning(
            "ADMIN_TELEGRAM_IDS пуст: админ-команды отключены (fail-closed). "
            "Заполните список ID в .env, чтобы управлять прайсом."
        )

    # 1. Создаём таблицы в БД
    try:
        await init_db()
        logger.info("✓ Таблицы в БД созданы/актуальны")
    except Exception as e:
        logger.error(f"✗ Ошибка при инициализации БД: {e}")
        raise

    # 2. Allowlist: если ALLOWED_TELEGRAM_IDS заполнен, посторонние не пройдут
    # дальше этого middleware (пустой список — ограничения нет).
    dp.message.outer_middleware(AllowlistMiddleware())
    dp.callback_query.outer_middleware(AllowlistMiddleware())

    # 3. Подключаем routers (обработчики)
    dp.include_router(start_router)
    dp.include_router(price_router)
    dp.include_router(project_router)
    dp.include_router(image_router)
    dp.include_router(manual_input_router)
    dp.include_router(materials_router)
    dp.include_router(calculation_router)
    dp.include_router(discounts_router)
    dp.include_router(excel_router)
    dp.include_router(kp_router)
    dp.include_router(nav_router)
    dp.include_router(order_router)
    logger.info("✓ Handlers подключены")

    # 3. Устанавливаем команды бота
    try:
        await setup_bot_commands()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"⚠ Ошибка при установке команд: {e}")

    # 4. Удаляем вебхуки (если были)
    await bot.delete_webhook(drop_pending_updates=True)
    logger.info("✓ Вебхуки очищены")

    # 5. Запускаем polling
    logger.info("✓ Бот запущен на polling")
    logger.info("📝 Токен бота: ****<скрыт>")  # не логируем токен — секрет
    logger.info(f"📦 БД: {mask_database_url(settings.database_url)}")

    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
        )
    except Exception as e:
        logger.error(f"✗ Ошибка при запуске polling: {e}")
        raise
    finally:
        await bot.session.close()
        logger.info("👋 Бот остановлен")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("⛔ Приложение остановлено пользователем")
    except Exception as e:
        logger.critical(f"💥 Критическая ошибка: {e}")
        raise
