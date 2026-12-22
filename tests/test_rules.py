import datetime as dt
import unittest
from decimal import Decimal
from unittest.mock import Mock, patch

import requests

from shipfast.api import ApiClient, ApiError
from shipfast.parsing import parse_amount, parse_datetime, parse_weight, normalize_phone


class ParsingTests(unittest.TestCase):
    def test_amount_formats(self):
        for value in ["1,250.50", "1.250,50", "1\u202f250,5 so'm", Decimal("1250.5")]:
            self.assertEqual(str(parse_amount(value)), "1250.50")
        self.assertEqual(str(parse_amount("-1.250.000")), "-1250000.00")
        for value in ["1,23,456", "12.345,123", "1234,567", "1e3", Decimal("1.234")]:
            with self.assertRaises(ValueError):
                parse_amount(value)

    def test_offsets_and_invalid_dates(self):
        self.assertEqual(parse_datetime("2026-12-31T23:30+03:00"), dt.datetime(2027, 1, 1, 1, 30))
        self.assertEqual(parse_datetime("1000000000"), dt.datetime(2001, 9, 9, 6, 46, 40))
        for value in ["31.11.2026 00:00", "2026-10-01", "2026-01-01 24:00"]:
            with self.assertRaises(ValueError):
                parse_datetime(value)

    def test_phone_and_units(self):
        self.assertEqual(normalize_phone("8 90 123-45-67"), "+998901234567")
        self.assertIsNone(normalize_phone("n/a"))
        self.assertEqual(parse_weight("0,7KG"), 0.7)
        with self.assertRaises(ValueError):
            parse_weight("3 lbs")


def response(status, body=None, **headers):
    return Mock(status_code=status, headers=headers, json=lambda: body)


class PartnerTests(unittest.TestCase):
    def setUp(self):
        self.waits = []
        self.client = ApiClient("http://localhost", "test", max_retries=2, sleep=self.waits.append)

    @patch("shipfast.api.requests.get")
    def test_retry_budget(self, get):
        get.side_effect = [response(429, **{"Retry-After": "3"}), response(503), requests.Timeout()]
        with self.assertRaises(ApiError) as error:
            self.client.get_json("/rates")
        self.assertIsNone(error.exception.status)
        self.assertEqual(self.waits, [3, 1])
        self.assertEqual(get.call_count, 3)

    @patch("shipfast.api.requests.get")
    def test_unauthorized(self, get):
        get.return_value = response(401)
        with self.assertRaises(ApiError) as error:
            self.client.get_json("/customers")
        self.assertEqual(error.exception.status, 401)
        self.assertFalse(self.waits)

    @patch("shipfast.api.requests.get")
    def test_fallback_window_and_cache(self, get):
        day = dt.date(2026, 11, 8)
        get.side_effect = [response(404)] * 7 + [response(200, {"rates": {"KZT": 500}}), response(404)]
        self.assertEqual(self.client.get_rate(day, "USD"), 1.0)
        for _ in range(2):
            self.assertEqual(self.client.get_rate(day, "KZT"), 500)
        self.assertEqual(get.call_count, 8)
        with self.assertRaises(ApiError):
            self.client.get_rates(day + dt.timedelta(days=1))

    @patch("shipfast.api.requests.get")
    def test_pagination(self, get):
        get.side_effect = [response(200, {"items": [1], "next_page": 4}),
                           response(200, {"items": [2], "next_page": None})]
        self.assertEqual(self.client.get_all_customers(), [1, 2])
        self.assertEqual(get.call_args.kwargs["params"], {"page": 4})
