from .pricing import subtotal, tax, total


def format_receipt(order):
    lines = [f"Order {order.id} for {order.customer}"]
    for li in order.items:
        lines.append(f"  {li.qty} x {li.product.name:<20}{li.product.price * li.qty:>10.2f}")
    sub = subtotal(order)
    lines.append(f"{'Subtotal':<26}{sub:>10.2f}")
    lines.append(f"{'Tax 21%':<26}{tax(sub):>10.2f}")
    lines.append(f"{'Total':<26}{total(order):>10.2f}")
    return "\n".join(lines)
