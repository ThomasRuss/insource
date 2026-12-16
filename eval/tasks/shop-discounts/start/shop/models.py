from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    price: Decimal


@dataclass
class LineItem:
    product: Product
    qty: int


@dataclass
class Order:
    id: str
    customer: str
    items: list = field(default_factory=list)
