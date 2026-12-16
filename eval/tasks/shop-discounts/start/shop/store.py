class OrderStore:
    """Keeps placed orders in memory."""

    def __init__(self):
        self._orders = {}

    def place(self, order):
        if order.id in self._orders:
            raise ValueError(f"duplicate order id {order.id}")
        if not order.items:
            raise ValueError("an order needs at least one item")
        self._orders[order.id] = order
        return order

    def get(self, order_id):
        return self._orders[order_id]

    def by_customer(self, customer):
        return [o for o in self._orders.values() if o.customer == customer]
