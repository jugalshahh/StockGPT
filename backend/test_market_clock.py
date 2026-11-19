"""Prices are frozen at the last close while the market is shut. Run: python -m unittest test_market_clock"""
import unittest
from datetime import datetime

import market_clock as mc


def ist(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=mc.IST)


class PricingTimeTest(unittest.TestCase):
    def test_during_session_is_now(self):
        t = ist(2026, 11, 19, 11, 7)               # Thursday 11:07
        self.assertEqual(mc.pricing_time(t), t)

    def test_after_close_pins_to_todays_close(self):
        self.assertEqual(mc.pricing_time(ist(2026, 11, 19, 21, 0)), ist(2026, 11, 19, 15, 30))
        self.assertEqual(mc.pricing_time(ist(2026, 11, 19, 15, 31)), ist(2026, 11, 19, 15, 30))

    def test_before_open_uses_previous_close(self):
        self.assertEqual(mc.pricing_time(ist(2026, 11, 19, 8, 0)), ist(2026, 11, 18, 15, 30))

    def test_weekend_and_monday_premarket_use_friday_close(self):
        friday_close = ist(2026, 11, 20, 15, 30)
        self.assertEqual(mc.pricing_time(ist(2026, 11, 21, 12, 0)), friday_close)   # Saturday
        self.assertEqual(mc.pricing_time(ist(2026, 11, 23, 9, 0)), friday_close)    # Monday 09:00

    def test_option_premium_does_not_decay_after_close(self):
        import fno
        a = fno.years_to_expiry("2026-11-26", mc.pricing_time(ist(2026, 11, 19, 16, 0)))
        b = fno.years_to_expiry("2026-11-26", mc.pricing_time(ist(2026, 11, 19, 23, 59)))
        c = fno.years_to_expiry("2026-11-26", mc.pricing_time(ist(2026, 11, 20, 9, 10)))
        self.assertEqual(a, b)
        self.assertEqual(a, c)


if __name__ == "__main__":
    unittest.main()
