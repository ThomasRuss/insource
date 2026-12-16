import unittest
from decimal import Decimal
from shop.models import Product, LineItem, Order
from shop.pricing import subtotal, total
from shop.store import OrderStore
from shop.receipt import format_receipt

PEN = Product("P1", "Pen", Decimal("1.50"))
BOOK = Product("B1", "Book", Decimal("12.00"))


class TestShop(unittest.TestCase):
    def test_totals(self):
        o = Order("1", "ann", [LineItem(PEN, 2), LineItem(BOOK, 1)])
        self.assertEqual(subtotal(o), Decimal("15.00"))
        self.assertEqual(total(o), Decimal("18.15"))

    def test_store(self):
        s = OrderStore()
        s.place(Order("1", "ann", [LineItem(PEN, 1)]))
        with self.assertRaises(ValueError):
            s.place(Order("1", "ann", [LineItem(PEN, 1)]))

    def test_receipt(self):
        r = format_receipt(Order("7", "bob", [LineItem(BOOK, 2)]))
        self.assertIn("Total", r)
        self.assertTrue(r.splitlines()[-1].endswith("29.04"))


if __name__ == "__main__":
    unittest.main()
