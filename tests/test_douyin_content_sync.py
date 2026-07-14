from __future__ import annotations

import unittest

from myUtils.douyin_content_sync import (
    _dedupe_limit,
    _empty_capture_outcome,
    _looks_like_login_wall,
    _payload_has_works_list_key,
    _should_count_as_api_hit,
)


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

    def test_login_wall_detects_login_url(self):
        self.assertTrue(
            _looks_like_login_wall(
                "https://creator.douyin.com/login/?enter_from=content"
            )
        )

    def test_login_wall_detects_in_page_scan_text(self):
        self.assertTrue(
            _looks_like_login_wall(
                "https://creator.douyin.com/creator-micro/content/manage",
                page_text="欢迎使用\n扫码登录\n使用抖音APP",
                page_title="抖音创作者中心",
            )
        )

    def test_login_wall_detects_creator_center_marker(self):
        self.assertTrue(
            _looks_like_login_wall(
                "https://creator.douyin.com/creator-micro/content/manage",
                page_text="请登录创作者中心后继续",
            )
        )

    def test_login_wall_false_on_normal_manage_page(self):
        self.assertFalse(
            _looks_like_login_wall(
                "https://creator.douyin.com/creator-micro/content/manage",
                page_text="作品管理 全部作品 发布时间",
                page_title="作品管理",
            )
        )

    def test_hit_api_true_for_empty_aweme_list(self):
        self.assertTrue(_should_count_as_api_hit({"aweme_list": []}, []))
        self.assertTrue(_payload_has_works_list_key({"data": {"item_list": []}}))

    def test_hit_api_false_for_unrelated_json(self):
        self.assertFalse(
            _should_count_as_api_hit({"status_code": 0, "user_info": {"uid": "1"}}, [])
        )

    def test_hit_api_true_when_items_extracted(self):
        self.assertTrue(
            _should_count_as_api_hit({"foo": "bar"}, [{"aweme_id": "1"}])
        )


if __name__ == "__main__":
    unittest.main()
