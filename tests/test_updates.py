# -*- coding: utf-8 -*-
"""更新检查逻辑测试。"""

import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import updates


class VersionTests(unittest.TestCase):

    def test_parse(self):
        self.assertEqual(updates.parse_version("1.2.3"), (1, 2, 3, 0))
        self.assertEqual(updates.parse_version("v2.0"), (2, 0, 0, 0))

    def test_newer(self):
        self.assertTrue(updates.is_newer("1.0.1", "1.0.0"))
        self.assertFalse(updates.is_newer("1.0.0", "1.0.0"))
        self.assertFalse(updates.is_newer("0.9.9", "1.0.0"))

    def test_no_feed(self):
        old = updates.UPDATE_FEED_URL
        old_env = os.environ.pop("INVOICE_PRINT_UPDATE_URL", None)
        try:
            updates.UPDATE_FEED_URL = ""
            with self.assertRaises(updates.UpdateError):
                updates.check_for_update("1.0.0")
        finally:
            updates.UPDATE_FEED_URL = old
            if old_env is not None:
                os.environ["INVOICE_PRINT_UPDATE_URL"] = old_env


class FeedTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.payload = {
            "version": "1.0.1",
            "url": "https://example.com/download/InvoiceMergePrint-1.0.1.exe",
            "notes": "test release",
            "sha256": "abc",
        }

        class Handler(BaseHTTPRequestHandler):
            payload = cls.payload

            def do_GET(self):
                body = json.dumps(self.payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = "http://127.0.0.1:%d/latest.json" % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.old = updates.UPDATE_FEED_URL
        self.old_env = os.environ.pop("INVOICE_PRINT_UPDATE_URL", None)
        updates.UPDATE_FEED_URL = self.url

    def tearDown(self):
        updates.UPDATE_FEED_URL = self.old
        if self.old_env is not None:
            os.environ["INVOICE_PRINT_UPDATE_URL"] = self.old_env

    def test_finds_newer(self):
        info = updates.check_for_update("1.0.0")
        self.assertIsNotNone(info)
        self.assertEqual(info.version, "1.0.1")
        self.assertEqual(info.notes, "test release")

    def test_ignores_same_or_older(self):
        self.assertIsNone(updates.check_for_update("1.0.1"))
        self.assertIsNone(updates.check_for_update("1.0.2"))


if __name__ == "__main__":
    unittest.main()
