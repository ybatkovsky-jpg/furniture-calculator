"""
Модели для управления прайсом и историей цен.
"""


from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.db.time import utc_now
from app.models.base import Base


class PriceItem(Base):
    """
    Позиция в прайсе.
    
    Поля для разных типов позиция (материалы, фурнитура, фасады и т.д.).
    """
    __tablename__ = "price_items"

    id = Column(Integer, primary_key=True, index=True)
    
    # Основные данные
    name = Column(String(255), nullable=False, index=True)  # Название позиции
    # P1.4: внутренний id (CAT-00001). Это НЕ заводской артикул.
    internal_id = Column(String(64), nullable=True, unique=True, index=True)
    sku = Column(String(100), nullable=True, index=True)  # Артикул поставщика (legacy)
    manufacturer_sku = Column(String(120), nullable=True)  # Артикул производителя
    supplier_sku = Column(String(120), nullable=True)  # Артикул поставщика
    category = Column(String(100), nullable=False, index=True)  # Категория (ЛДСП, фасады и т.д.)
    subcategory = Column(String(100), nullable=True)  # Подкатегория
    brand = Column(String(100), nullable=True)  # Производитель
    manufacturer = Column(String(120), nullable=True)  # Производитель (P1.4)
    series = Column(String(120), nullable=True)  # Серия/коллекция
    
    # Цена
    unit_price = Column(Float, nullable=True)  # Цена за единицу
    price_unit = Column(String(50), default="шт")  # Единица измерения (шт, м, м², лист, комплект)
    # P1.4: единица закупки и расчёта могут различаться (рулон/метр, лист/м²).
    purchase_unit = Column(String(50), nullable=True)
    calculation_unit = Column(String(50), nullable=True)
    unit_conversion = Column(Float, nullable=False, default=1.0)
    length_mm = Column(Integer, nullable=True)  # длина изделия (кромка/столешница)
    grain_direction = Column(String(20), nullable=True)  # вдоль/поперёк/нет
    # Толщина кромки/плиты, мм (P0-07). Отдельное поле: толщину нельзя
    # определять поиском подстроки «2» в названии («0.8*22» → 0.8, не 2).
    thickness_mm = Column(Float, nullable=True)
    pack_size = Column(Float, nullable=True)  # листов/метров в упаковке, если цена за упаковку
    # P1-05: формат листа для позиций, у которых цена за лист, а расход — м²
    # (EMDIWAY/AGT/EVOGLOSS). Пусто — пересчёт невозможен, строка блокирует КП.
    sheet_width_mm = Column(Integer, nullable=True)
    sheet_height_mm = Column(Integer, nullable=True)
    # P1.4: источник/дата цены и статус подтверждения.
    price_source = Column(String(255), nullable=True)
    price_date = Column(DateTime, nullable=True)
    vat_rate = Column(Float, nullable=True)  # NULL = неизвестно, не 0
    supplier_discount = Column(Float, nullable=True)  # NULL = неизвестно
    confirmation_status = Column(String(20), nullable=False, default="legacy")
    
    # Флаг требования ручного ввода
    requires_manual_price = Column(Integer, default=0)  # 1 = оператор должен ввести цену
    
    # Дополнительная информация
    description = Column(Text, nullable=True)
    metadata_json = Column(JSON, nullable=True)  # Доп. параметры (размеры, цвета и т.д.)
    
    # Управление
    is_active = Column(Integer, default=1)  # 1 = активна, 0 = архив
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
    
    # Связь с историей цен
    history = relationship("PriceHistory", back_populates="price_item", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<PriceItem {self.name} ({self.unit_price}₽)>"


class PriceMatch(Base):
    """Подтверждённое соответствие строки книги и позиции каталога."""

    __tablename__ = "price_matches"

    id = Column(Integer, primary_key=True, index=True)
    source_name = Column(String(255), nullable=False, index=True)
    source_category = Column(String(100), nullable=True)
    source_unit = Column(String(50), nullable=True)
    price_item_id = Column(
        Integer, ForeignKey("price_items.id"), nullable=False, index=True
    )
    grade = Column(String(20), nullable=False, default="confirmed")
    confirmed_by = Column(String(100), nullable=True)
    confirmed_at = Column(DateTime, default=utc_now)
    note = Column(Text, nullable=True)


class PriceHistory(Base):
    """
    История изменения цен позиций.

    Позволяет отслеживать все изменения цен для аудита и аналитики.
    """

    __tablename__ = "price_history"

    id = Column(Integer, primary_key=True, index=True)
    
    # Связь с позицией прайса
    item_id = Column(Integer, ForeignKey("price_items.id"), nullable=False, index=True)
    price_item = relationship("PriceItem", back_populates="history")
    
    # История цен
    old_price = Column(Float, nullable=True)  # Старая цена
    new_price = Column(Float, nullable=False)  # Новая цена
    
    # Метаданные
    changed_by = Column(String(100), nullable=True)  # Кто изменил (логин оператора)
    change_reason = Column(String(255), nullable=True)  # Причина изменения
    changed_at = Column(DateTime, default=utc_now, index=True)

    def __repr__(self):
        return f"<PriceHistory {self.item_id}: {self.old_price}→{self.new_price}>"
