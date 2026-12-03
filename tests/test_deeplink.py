"""링크프라이스 딥링크 변환 테스트.

2026-12-02 머천트 목록에서 11번가가 협회 채널 '승인'으로 확인돼 변환을 켰다.
11번가 실시간 조회와 캐시는 원래 상품 주소로 해야 하고, 화면에 나가는 링크만
제휴 링크로 감싸야 한다.
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import collect_deals as cd  # noqa: E402

URL_11ST = "https://www.11st.co.kr/products/1234567890"


class DeeplinkTest(unittest.TestCase):
    def test_11st_is_wrapped(self):
        link = cd.to_deeplink(URL_11ST)
        self.assertTrue(link.startswith("https://click.linkprice.com/click.php?m=11st&"), link)
        self.assertIn(f"a={cd.LP_AFFILIATE_ID}", link)
        self.assertIn("tu=" + urllib.parse.quote(URL_11ST, safe=""), link)

    def test_emart_is_not_wrapped(self):
        # 이마트몰은 제휴링크로 상품권에 접속하면 구매가 제한된다
        url = "https://emart.ssg.com/item/itemView.ssg?itemId=1"
        self.assertEqual(cd.to_deeplink(url), url)

    def test_unknown_domain_is_unchanged(self):
        url = "https://example.com/item/1"
        self.assertEqual(cd.to_deeplink(url), url)


class LiveFetchUsesRawUrlTest(unittest.TestCase):
    def test_fetch_and_cache_use_raw_url_output_is_deeplink(self):
        seen = []

        def fake_fetch(url, face):
            seen.append(url)
            return {"title": "[5만원권] 테스트 문화상품권", "price": 47500, "face": 50000, "rate": 5.0}

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "manual_deals.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"deals": [{"category": "문화상품권", "url": URL_11ST}]}, f)
            cache = {}
            with patch.object(cd, "fetch_11st_live", fake_fetch), \
                 patch.object(cd.time, "sleep", lambda *_: None):
                by_cat = cd.load_manual_deals(cache, path=path)[0]

        self.assertEqual(seen, [URL_11ST])
        self.assertIn(URL_11ST, cache)
        self.assertEqual(by_cat["문화상품권"][0]["url"], cd.to_deeplink(URL_11ST))


if __name__ == "__main__":
    unittest.main()
