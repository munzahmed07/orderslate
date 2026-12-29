"""Typed contracts for OrderSlate."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Unit = Literal["case", "unit"]


class CatalogItem(BaseModel):
    sku: str
    name: str
    brand: str
    category: str
    pack_qty: float  # grams or millilitres per selling unit
    pack_unit: Literal["g", "ml"]
    case_size: int  # selling units per case ("peti")
    price_inr: float
    aliases: list[str]

    def search_texts(self) -> list[str]:
        return [self.name.lower(), *self.aliases]


class Mention(BaseModel):
    """One item the customer asked for, as written. Produced by extraction."""

    item_text: str = Field(description="the product words only, e.g. 'parle g' or 'toor dal'")
    count: float | None = Field(default=None, description="how many, if a count was given")
    count_unit: Literal["case", "unit", "dozen"] | None = None
    size_value: float | None = Field(default=None, description="pack size if stated, e.g. 250 for '250g'")
    size_unit: Literal["g", "ml", "any"] | None = None
    total_value: float | None = Field(default=None, description="total weight/volume if ordered that way, e.g. 5 for '5 kg'")
    total_unit: Literal["g", "ml"] | None = None


class ExtractedOrder(BaseModel):
    is_order: bool
    refers_to_history: bool = False
    mentions: list[Mention] = Field(default_factory=list)
    ignored_instructions: list[str] = Field(default_factory=list)


class OrderLine(BaseModel):
    sku: str
    qty: int
    unit: Unit
    name: str = ""
    mention: str = ""


class Clarification(BaseModel):
    mention: str
    reason: str
    options: list[str] = Field(default_factory=list, description="candidate SKUs, best first")


class OrderDraft(BaseModel):
    customer_id: str
    text: str
    lines: list[OrderLine] = Field(default_factory=list)
    clarifications: list[Clarification] = Field(default_factory=list)
    confirm_qty: list[str] = Field(default_factory=list, description="SKUs whose quantity needs explicit confirmation")
    ignored_instructions: list[str] = Field(default_factory=list)
    llm_calls: int = 0
    cost_usd: float = 0.0

    @property
    def needs_human(self) -> bool:
        return bool(self.clarifications or self.confirm_qty)
