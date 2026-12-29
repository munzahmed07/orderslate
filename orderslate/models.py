"""Typed contracts for OrderSlate."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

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
    size_value: float | None = Field(default=None, description="pack size if stated, as written: 250 for '250g', 1 for '1 kg'")
    size_unit: Literal["g", "kg", "ml", "l", "any"] | None = Field(
        default=None, description="unit as written (litre/ltr = l); 'any' if no unit is written")
    total_value: float | None = Field(default=None, description="total weight/volume if ordered that way, e.g. 5 for '5 kg'")
    total_unit: Literal["g", "kg", "ml", "l"] | None = Field(default=None, description="unit as written")

    @model_validator(mode="after")
    def _to_base_units(self) -> Mention:
        # The model copies units as written; code converts (kg -> g, l -> ml). Arithmetic stays in code.
        for key in ("size", "total"):
            unit, value = getattr(self, f"{key}_unit"), getattr(self, f"{key}_value")
            if unit in ("kg", "l") and value is not None:
                setattr(self, f"{key}_value", value * 1000)
                setattr(self, f"{key}_unit", "g" if unit == "kg" else "ml")
        return self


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
