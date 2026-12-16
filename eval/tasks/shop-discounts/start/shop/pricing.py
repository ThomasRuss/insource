from decimal import Decimal, ROUND_HALF_UP

TAX_RATE = Decimal("0.21")
CENT = Decimal("0.01")


def money(x):
    """Round a Decimal to cents, half up."""
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def subtotal(order):
    return money(sum((li.product.price * li.qty for li in order.items), Decimal("0")))


def tax(amount):
    return money(amount * TAX_RATE)


def total(order):
    sub = subtotal(order)
    return money(sub + tax(sub))
