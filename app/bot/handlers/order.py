"""Telegram: вход в основной заказной Web-интерфейс.

Не отдельный калькулятор: кнопка/команда только открывает существующую
страницу /order основного приложения.
"""

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

router = Router()
ORDER_URL = "http://127.0.0.1:8000/order"


@router.message(Command("order"))
async def cmd_order(message: Message) -> None:
    await message.answer(
        "Заказ из нескольких изделий открывается в основной Web-панели:\n"
        f"{ORDER_URL}\n\n"
        "Telegram остаётся каналом загрузки чертежей и уведомлений; "
        "расчёт и версии КП ведутся на этой же странице."
    )
