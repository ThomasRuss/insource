import datetime as dt, unittest
from decimal import Decimal
from shop.models import Product, LineItem, Order
from shop import pricing, discounts
from shop.discounts import Discount, InvalidDiscount
from shop.store import OrderStore
from shop.receipt import format_receipt

PEN = Product("P1", "Pen", Decimal("1.50")); BOOK = Product("B1", "Book", Decimal("12.00"))
T = dt.date(2026, 6, 1)

class Hidden(unittest.TestCase):
    def setUp(self):
        self.saved = dict(discounts.DISCOUNTS)
        discounts.DISCOUNTS.clear()
        discounts.DISCOUNTS.update({
            "TEN": Discount(kind="percent", value=Decimal("10")),
            "FIVEOFF": Discount(kind="fixed", value=Decimal("5"), min_subtotal=Decimal("20")),
            "OLD": Discount(kind="percent", value=Decimal("50"), expires=dt.date(2026, 5, 31)),
            "LASTDAY": Discount(kind="percent", value=Decimal("50"), expires=dt.date(2026, 6, 1)),
            "WELCOME": Discount(kind="fixed", value=Decimal("100"), once_per_customer=True),
            "THIRD": Discount(kind="percent", value=Decimal("33.333")),
        })
    def tearDown(self):
        discounts.DISCOUNTS.clear(); discounts.DISCOUNTS.update(self.saved)

    def order(self, code=None, items=None, oid="1", cust="ann"):
        o = Order(oid, cust, items or [LineItem(PEN, 2), LineItem(BOOK, 1)]); o.discount_code = code; return o

    def test_no_code_unchanged(self):
        self.assertEqual(pricing.total(self.order()), Decimal("18.15"))
        self.assertEqual(pricing.discount_amount(self.order(), T), Decimal("0.00"))

    def test_percent_and_case(self):
        o = self.order("ten")
        self.assertEqual(pricing.discount_amount(o, T), Decimal("1.50"))
        self.assertEqual(pricing.total(o, T), Decimal("16.34"))      # 13.50 + 2.835 -> 2.84

    def test_rounding_half_up(self):
        o = self.order("THIRD", [LineItem(BOOK, 1)])                   # 12 * 0.33333 = 3.99996 -> 4.00
        self.assertEqual(pricing.discount_amount(o, T), Decimal("4.00"))

    def test_fixed_min_and_cap(self):
        with self.assertRaises(InvalidDiscount) as cm:
            pricing.discount_amount(self.order("FIVEOFF"), T)
        self.assertEqual(cm.exception.reason, "minimum")
        big = self.order("FIVEOFF", [LineItem(BOOK, 2)])
        self.assertEqual(pricing.discount_amount(big, T), Decimal("5.00"))
        capped = self.order("WELCOME", [LineItem(PEN, 1)])
        self.assertEqual(pricing.discount_amount(capped, T), Decimal("1.50"))
        self.assertEqual(pricing.total(capped, T), Decimal("0.00"))

    def test_unknown_and_expiry(self):
        for code, reason in (("NOPE", "unknown"), ("OLD", "expired")):
            with self.assertRaises(InvalidDiscount) as cm:
                pricing.total(self.order(code), T)
            self.assertEqual(cm.exception.reason, reason)
        self.assertEqual(pricing.discount_amount(self.order("LASTDAY"), T), Decimal("7.50"))

    def test_once_per_customer(self):
        s = OrderStore()
        s.place(self.order("WELCOME", oid="1"), T)
        with self.assertRaises(InvalidDiscount) as cm:
            s.place(self.order("welcome", oid="2"), T)
        self.assertEqual(cm.exception.reason, "used")
        with self.assertRaises(KeyError):
            s.get("2")
        s.place(self.order("WELCOME", oid="3", cust="bob"), T)

    def test_rejected_placement_does_not_mark_used(self):
        s = OrderStore()
        empty = Order("1", "ann", []); empty.discount_code = "WELCOME"
        with self.assertRaises(ValueError):
            s.place(empty, T)
        bad = self.order("OLD", oid="2")
        with self.assertRaises(InvalidDiscount):
            s.place(bad, T)
        with self.assertRaises(KeyError):
            s.get("2")
        s.place(self.order("WELCOME", oid="3"), T)       # first real use still allowed

    def test_receipt(self):
        r = format_receipt(self.order("ten"), T).splitlines()
        self.assertEqual(r[-4], f"{'Subtotal':<26}{Decimal('15.00'):>10.2f}")
        self.assertEqual(r[-3], f"{'Discount (TEN)':<26}{Decimal('-1.50'):>10.2f}")
        self.assertEqual(r[-2], f"{'Tax 21%':<26}{Decimal('2.84'):>10.2f}")
        self.assertEqual(r[-1], f"{'Total':<26}{Decimal('16.34'):>10.2f}")
        self.assertNotIn("Discount", format_receipt(self.order(), T))

if __name__ == "__main__":
    unittest.main()
