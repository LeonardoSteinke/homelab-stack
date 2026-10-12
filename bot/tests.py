#!/usr/bin/env python3
"""Testes unitários da autorização de um único administrador."""
import os
import sys
import unittest

os.environ.setdefault("TELEGRAM_TOKEN", "test:fake_token")
os.environ.setdefault("TELEGRAM_USER_ID", "99999")
os.environ.setdefault("WORKSPACE", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot  # noqa: E402


class TestSingleAdminAuthorization(unittest.TestCase):
    def test_accepts_one_positive_id(self):
        self.assertEqual(bot._parse_user_id(" 12345 "), 12345)

    def test_rejects_multiple_ids(self):
        self.assertIsNone(bot._parse_user_id("12345,67890"))
        self.assertIsNone(bot._parse_user_id("12345;67890"))

    def test_rejects_invalid_or_nonpositive_ids(self):
        for value in ("", "abc", "0", "-123"):
            with self.subTest(value=value):
                self.assertIsNone(bot._parse_user_id(value))


if __name__ == "__main__":
    unittest.main()
