import unittest

from sns import products

CFG = {
    "video": {"outro": "フォローで、毎日お金の話。"},
    "products": {
        "nencho_note": {"label": "記事", "url": "https://note.com/x/n/abc", "keywords": ["年末調整"],
                        "until": "2026-12-25", "outro": "書類の書き方は、チャンネルのリンクにまとめました。",
                        "description": "記事はチャンネルのリンクから。", "tiktok": False},
        "draft": {"label": "下書き", "url": "", "keywords": ["確定申告"]},
    },
}
TAX = {"title": "年末調整の落とし穴", "hook": "年末調整で、保険の書類を出し忘れないで。", "lines": ["戻るお金が減ります。"], "cta": "保存してね"}
OTHER = {"title": "電気代", "hook": "電気代、まだ高いまま？", "lines": ["切り替えで下がります。"], "cta": "保存してね"}


class Match(unittest.TestCase):
    def test_keyword_in_script_matches_before_until(self):
        self.assertEqual(products.match(CFG, TAX, today="2026-12-04"), "nencho_note")
        self.assertEqual(products.match(CFG, TAX, today="2026-12-25"), "nencho_note")

    def test_no_match_after_until_or_off_topic_or_without_url(self):
        self.assertIsNone(products.match(CFG, TAX, today="2026-12-26"))
        self.assertIsNone(products.match(CFG, OTHER, today="2026-12-04"))
        self.assertIsNone(products.match(CFG, {**OTHER, "hook": "確定申告、必要な会社員もいます。"}, today="2026-12-04"))

    def test_live_lists_only_products_with_url_in_date(self):
        self.assertEqual(list(products.live(CFG, today="2026-12-04")), ["nencho_note"])
        self.assertEqual(products.live(CFG, today="2027-01-05"), {})


class Outro(unittest.TestCase):
    def test_product_video_points_to_the_link(self):
        from sns.render import outro_for
        self.assertEqual(outro_for(CFG, {**TAX, "product": "nencho_note"}), "書類の書き方は、チャンネルのリンクにまとめました。")
        self.assertEqual(outro_for(CFG, {**TAX, "product": None}), "フォローで、毎日お金の話。")
        self.assertEqual(outro_for(CFG, {**TAX, "product": "removed"}), "フォローで、毎日お金の話。")


class YouTubeDescription(unittest.TestCase):
    def test_description_has_the_article_without_pr(self):
        from sns.upload_youtube import build_metadata
        s = {**TAX, "hashtags": ["年末調整", "節約", "お金", "税金"], "product": "nencho_note", "category": "tax_system"}
        _, desc, _ = build_metadata(CFG, s)
        self.assertIn("記事はチャンネルのリンクから。", desc)
        self.assertIn("https://note.com/x/n/abc", desc)
        self.assertNotIn("PR", desc)
        _, plain, _ = build_metadata(CFG, {**s, "product": None})
        self.assertNotIn("note.com", plain)


if __name__ == "__main__":
    unittest.main()
