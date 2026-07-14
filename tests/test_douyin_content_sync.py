from __future__ import annotations

import unittest

from myUtils.douyin_content_sync import _dedupe_limit, _empty_capture_outcome


class TestDouyinContentSyncHelpers(unittest.TestCase):
    def test_dedupe_limit_preserves_order_and_caps(self):
        items = [
            {"platform_item_id": "a"},
            {"platform_item_id": "b"},
            {"platform_item_id": "a"},
            {"platform_item_id": "c"},
        ]
        self.assertEqual(
            [m["platform_item_id"] for m in _dedupe_limit(items, 2)],
            ["a", "b"],
        )

    def test_empty_capture_hit_api_is_success(self):
        status, message = _empty_capture_outcome(True)
        self.assertEqual(status, "success")
        self.assertIsNone(message)

    def test_empty_capture_no_api_is_failed(self):
        status, message = _empty_capture_outcome(False)
        self.assertEqual(status, "failed")
        self.assertIn("未能获取作品列表", message or "")


if __name__ == "__main__":
    unittest.main()
