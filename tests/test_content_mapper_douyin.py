import json
import unittest
from pathlib import Path

from myUtils.content_mapper_douyin import (
    extract_items_from_payload,
    looks_like_works_list_url,
    map_douyin_item,
)


FIXTURE = Path(__file__).parent / "fixtures" / "douyin_content_list_sample.json"


class TestDouyinContentMapper(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_extract_two_items(self):
        items = extract_items_from_payload(self.payload)
        self.assertEqual(len(items), 2)

    def test_map_core_fields(self):
        item = extract_items_from_payload(self.payload)[0]
        mapped = map_douyin_item(item)
        self.assertIsNotNone(mapped)
        self.assertEqual(mapped["platform_item_id"], "7123456789012345678")
        self.assertEqual(mapped["title"], "示例作品标题A")
        self.assertEqual(mapped["play_count"], 12000)
        self.assertEqual(mapped["like_count"], 345)
        self.assertEqual(mapped["comment_count"], 12)
        self.assertEqual(mapped["share_count"], 8)
        self.assertEqual(mapped["collect_count"], 20)
        self.assertTrue(str(mapped["publish_time"]).startswith("2024-"))

    def test_url_matcher(self):
        self.assertTrue(
            looks_like_works_list_url(
                "https://creator.douyin.com/aweme/v1/creator/item/list/?count=20"
            )
        )
        self.assertFalse(
            looks_like_works_list_url("https://creator.douyin.com/static/app.js")
        )

    def test_zero_metrics_preserved_from_root(self):
        """Confirmed 0 must stay 0 (not None); unknown stays None."""
        mapped = map_douyin_item(
            {
                "aweme_id": "zero-metrics-item",
                "desc": "zero plays",
                "play_count": 0,
                "digg_count": 0,
                "comment_count": 0,
                "share_count": 0,
                "collect_count": 0,
            }
        )
        self.assertIsNotNone(mapped)
        self.assertEqual(mapped["play_count"], 0)
        self.assertEqual(mapped["like_count"], 0)
        self.assertEqual(mapped["comment_count"], 0)
        self.assertEqual(mapped["share_count"], 0)
        self.assertEqual(mapped["collect_count"], 0)


if __name__ == "__main__":
    unittest.main()
