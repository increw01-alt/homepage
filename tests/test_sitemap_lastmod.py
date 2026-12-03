"""상품권딜 sitemap lastmod 는 딜 내용이 실제로 바뀐 실행에서만 갱신한다.

구글은 lastmod 를 실제 내용 변경 때만 올리라고 권고한다. 수집 시각만 바뀐
실행에서 날짜를 올리면 lastmod 신호를 믿지 않게 된다.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import collect_deals as cd  # noqa: E402

DEALS = [{"category": "에그머니", "items": [
    {"seller": "11번가", "rate": 8.0, "title": "에그머니 1만원", "url": "https://example.com/1",
     "price": 9200, "face": 10000}]}]


class DealsContentChangedTest(unittest.TestCase):
    def prev(self, deals):
        return {"updated_at": "2026-12-03 09:17", "deals": deals}

    def test_same_deals_is_unchanged(self):
        self.assertFalse(cd.deals_content_changed(self.prev(DEALS), DEALS))

    def test_price_change_is_changed(self):
        new = [{**DEALS[0], "items": [{**DEALS[0]["items"][0], "price": 9100, "rate": 9.0}]}]
        self.assertTrue(cd.deals_content_changed(self.prev(DEALS), new))

    def test_removed_deal_is_changed(self):
        self.assertTrue(cd.deals_content_changed(self.prev(DEALS), []))

    def test_no_previous_file_is_changed(self):
        self.assertTrue(cd.deals_content_changed({}, DEALS))


if __name__ == "__main__":
    unittest.main()
