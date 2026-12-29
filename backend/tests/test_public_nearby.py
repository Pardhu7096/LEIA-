import os
import unittest
from unittest.mock import patch
from uuid import UUID

from fastapi import HTTPException, Response
from starlette.requests import Request

from nearby_places import public_nearby_places

ID = UUID("00000000-0000-4000-8000-000000000001")
ENV = {
    "LEIA_PUBLIC_NEARBY_ENABLED": "true",
    "LEIA_PUBLIC_GOOGLE_PLACES_API_KEY": "mock-key-not-real",
    "LEIA_PUBLIC_NEARBY_DAILY_LIMIT": "100",
}


class PublicNearbyTests(unittest.TestCase):
    def invoke(self):
        request = Request({"type": "http", "client": ("192.0.2.10", 1), "headers": []})
        response = Response()
        result = public_nearby_places(ID, "schools", request, response)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return result

    def setUp(self):
        self.env = patch.dict(os.environ, ENV)
        self.env.start()
        self.addCleanup(self.env.stop)
        for name in ("consume", "get_connection", "find_places"):
            patcher = patch("nearby_places." + name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        cursor = self.get_connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        self.cursor = cursor
        cursor.fetchone.return_value = {"latitude": 17.7, "longitude": 83.2}
        self.find_places.return_value = [{"name": "Synthetic school"}]

    def test_disabled_no_db_or_paid_call(self):
        os.environ["LEIA_PUBLIC_NEARBY_ENABLED"] = "false"
        with self.assertRaises(HTTPException) as error:
            self.invoke()
        self.assertEqual(error.exception.status_code, 503)
        self.consume.assert_not_called()
        self.get_connection.assert_not_called()
        self.find_places.assert_not_called()

    def test_missing_key_no_paid_call(self):
        os.environ["LEIA_PUBLIC_GOOGLE_PLACES_API_KEY"] = ""
        with self.assertRaises(HTTPException) as error:
            self.invoke()
        self.assertEqual(error.exception.status_code, 503)
        self.find_places.assert_not_called()

    def test_bad_budget_fails_closed(self):
        os.environ["LEIA_PUBLIC_NEARBY_DAILY_LIMIT"] = "100000"
        with self.assertRaises(HTTPException) as error:
            self.invoke()
        self.assertEqual(error.exception.status_code, 503)
        self.find_places.assert_not_called()

    def test_public_result_and_quotas(self):
        self.assertEqual(self.invoke(), {"status": "ready", "places": [{"name": "Synthetic school"}]})
        self.assertEqual(self.consume.call_count, 2)
        self.consume.assert_any_call("nearby-public-client-minute", "192.0.2.10", 8, 60,
                                     ("nearby-public-client-day", "192.0.2.10", 25, 86400))
        self.consume.assert_any_call("nearby-public-global-minute", "all", 15, 60,
                                     ("nearby-public-global-day", "all", 100, 86400))
        self.find_places.assert_called_once_with(17.7, 83.2, "schools", "mock-key-not-real")
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("status = 'approved'", sql)
        self.assertIn("availability = 'available'", sql)
        self.assertEqual(params, (ID,))

    def test_missing_or_invalid_pin_never_calls_google(self):
        for pin in ({"latitude": None, "longitude": None}, {"latitude": 999, "longitude": 83}, {"latitude": float("nan"), "longitude": 0}):
            self.cursor.fetchone.return_value = pin
            self.assertEqual(self.invoke(), {"status": "missing_pin", "places": []})
        self.find_places.assert_not_called()

    def test_unpublished_or_missing_listing_no_paid_call(self):
        self.cursor.fetchone.return_value = None
        with self.assertRaises(HTTPException) as error:
            self.invoke()
        self.assertEqual(error.exception.status_code, 404)
        self.find_places.assert_not_called()

    def test_global_limit_prevents_paid_call(self):
        self.consume.side_effect = [None, HTTPException(429, "Quota")]
        with self.assertRaises(HTTPException) as error:
            self.invoke()
        self.assertEqual(error.exception.status_code, 429)
        self.find_places.assert_not_called()

    def test_quota_store_failure_prevents_paid_call(self):
        self.consume.side_effect = HTTPException(503, "Quota store unavailable")
        with self.assertRaises(HTTPException) as error:
            self.invoke()
        self.assertEqual(error.exception.status_code, 503)
        self.find_places.assert_not_called()
