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


class HolidayTest(unittest.TestCase):
    def test_nse_holiday_is_closed(self):
        self.assertFalse(mc.is_market_open(ist(2026, 12, 25, 11, 0)))       # Christmas (Friday)
        self.assertTrue(mc.is_market_open(ist(2026, 12, 24, 11, 0)))        # normal Thursday
        self.assertEqual(mc.next_open(ist(2026, 12, 24, 16, 0)), ist(2026, 12, 28, 9, 15))  # skips Fri + weekend

    def test_expiry_on_holiday_moves_to_previous_trading_day(self):
        import fno
        from datetime import date
        exp = fno.expiries("NIFTY", today=date(2026, 11, 2))
        self.assertIn("2026-11-23", exp)        # last Tuesday 24 Nov is Guru Nanak Jayanti -> Monday 23 Nov
        self.assertNotIn("2026-11-24", exp)
        self.assertNotIn("2026-11-10", exp)     # Diwali Balipratipada (weekly) -> Monday 9 Nov
        self.assertIn("2026-11-09", exp)


if __name__ == "__main__":
    unittest.main()
