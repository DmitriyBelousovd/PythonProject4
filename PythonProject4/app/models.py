from __future__ import annotations

from datetime import datetime, date

from sqlalchemy import Date, DateTime, Integer, String, Boolean, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class InnBankruptcy(Base):
    """
    Таблица с результатами по ИНН с Федресурса (Задача №1).

    Хранит:
    - ИНН
    - номер дела о банкротстве
    - последнюю дату по делу
    - дату парсинга
    """

    __tablename__ = "inn_bankruptcy"
    __table_args__ = (
        UniqueConstraint("inn", "case_number", "parsed_at", name="uq_inn_case_parsed"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inn: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    case_number: Mapped[str] = mapped_column(String(128), nullable=False)
    last_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    parsed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    kad_documents: Mapped[list["CaseDocument"]] = relationship(
        back_populates="inn_bankruptcy",
        cascade="all, delete-orphan",
    )


class CaseDocument(Base):
    """
    Таблица с документами по делу из kad.arbitr.ru (Задача №2).

    Хранит:
    - ссылку на запись InnBankruptcy (ИНН + дело)
    - номер дела
    - дату документа
    - наименование документа
    - признак наличия электронной подписи.
    """

    __tablename__ = "case_document"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inn_bankruptcy_id: Mapped[int] = mapped_column(ForeignKey("inn_bankruptcy.id"), nullable=False, index=True)

    case_number: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    document_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    document_title: Mapped[str] = mapped_column(String(512), nullable=False)
    has_signature: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    inn_bankruptcy: Mapped[InnBankruptcy] = relationship(back_populates="kad_documents")

