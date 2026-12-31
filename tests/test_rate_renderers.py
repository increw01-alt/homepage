# -*- coding: utf-8 -*-
"""상품권시세: 서버 렌더러(collect_rates.py)와 브라우저 렌더러(인라인 JS)의 결과가 같은지 확인한다."""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import collect_rates as cr  # noqa: E402

PAGE = (ROOT / "html" / "상품권시세.html").read_text(encoding="utf-8")


def sample():
    """값이 빠진 거래소, 동가, 1곳만 공시, 공시 없음이 모두 들어 있는 자료."""
    quotes = {"신세계": [(96700, 96500), (96800, 96500), (96700, 96300), (None, 96600)],
              "롯데": [(96430, None), (96500, 96300), (None, None), (96555, 96410)],
              "현대": [(96600, 96400), (None, None), (None, None), (96650, 96450)],
              "갤러리아": [(None, None), (95000, 94000), (None, None), (None, None)],
              "AK": [(None, None)] * 4}
    shops = [{"name": "가게<%d>" % i, "area": "명동", "url": "https://example.com/?a=1&b=%d" % i,
              "rows": [{"brand": b, "buy": v[i][0], "sell": v[i][1]}
                       for b, v in quotes.items() if v[i] != (None, None)]} for i in range(4)]
    return {"updated_at": "2026-12-31 19:48", "face": 100000, "brands": cr.BRANDS, "shops": shops,
            "summary": cr.build_summary(shops)}


DAYS = [{"d": "2026-10-05", "신세계": {"buy": 97500, "sell": 97000}, "롯데": {"buy": 96000, "sell": 95900}},
        {"d": "2026-12-20", "신세계": {"buy": 96100, "sell": 95900}, "갤러리아": {"buy": 95000, "sell": 94000}},
        {"d": "2026-12-28", "신세계": {"buy": 96900}, "롯데": {"buy": 96700, "sell": 96500}},
        {"d": "2026-12-31", "신세계": {"buy": 96700, "sell": 96600}, "롯데": {"buy": 96430, "sell": 96410},
         "갤러리아": {"buy": 95000, "sell": 94000}}]


@unittest.skipUnless(shutil.which("node"), "node 가 없으면 브라우저 렌더러를 실행할 수 없다")
class RateRenderersTest(unittest.TestCase):
    def run_js(self, data, days, cases):
        code = re.search(r"/\* RATE-RENDER-START \*/(.*?)/\* RATE-RENDER-END \*/", PAGE, re.S).group(1)
        code += ("\nvar i=JSON.parse(require('fs').readFileSync(0,'utf8'));"
                 "process.stdout.write(JSON.stringify({list:brandList(i.data,'신세계'),matrix:rateMatrix(i.data),"
                 "detail:i.cases.map(function(c){return rateDetail(i.data,i.days,c[0],c[1],c[2]);})}));")
        done = subprocess.run(["node", "-e", code], input=json.dumps({"data": data, "days": days, "cases": cases}),
                              capture_output=True, encoding="utf-8", check=True)
        return json.loads(done.stdout)

    def assert_same(self, data, days):
        cases = [(b, s, p) for b in cr.BRANDS for s in ("buy", "sell") for p in (7, 30, 0)]
        js = self.run_js(data, days, cases)
        self.assertEqual(js["list"], cr.build_brand_list(data))
        self.assertEqual(js["matrix"], cr.build_prerender(data)["ratesMatrix"])
        for case, html in zip(cases, js["detail"]):
            with self.subTest(case=case):
                self.assertEqual(html, cr.build_rate_detail(data, days, *case))

    def test_same_markup_with_gaps_and_ties(self):
        self.assert_same(sample(), DAYS)

    def test_same_markup_without_history(self):
        self.assert_same(sample(), [])

    def test_same_markup_with_live_data(self):
        data = json.loads((ROOT / "html/rates.json").read_text(encoding="utf-8"))
        self.assert_same(data, cr.load_days())


class RateDetailTest(unittest.TestCase):
    def test_brand_order_buy_first_and_both_prices(self):
        html = cr.build_brand_list(sample())
        self.assertEqual(re.findall(r'data-brand="([^"]+)"', html), ["신세계", "롯데", "현대", "갤러리아", "AK"])
        self.assertIn('살 때 최저 </i>96,700원', html)
        self.assertIn('팔 때 최고 </i>96,600원', html)
        self.assertEqual(html.count("1곳만 공시"), 1)
        self.assertEqual(html.count("—"), 2)

    def test_ranks_ties_and_missing_prices(self):
        html = cr.build_rate_detail(sample(), DAYS)
        self.assertEqual(re.findall(r'class="rank">([^<]+)<', html), ["1", "1", "3", "—"])
        self.assertEqual(html.count('<tr class="best">'), 2)
        self.assertIn("기록된 3일 중 오늘보다 <strong>더 싸게 산 날 1일</strong>", html)
        self.assertIn("가게&lt;0&gt;", html)

    def test_no_quote_is_not_estimated(self):
        self.assertIn("공시 가격이 없습니다", cr.build_rate_detail(sample(), DAYS, "AK"))

    def test_page_opens_with_buy_side(self):
        self.assertIn('<main id="sec-1" class="rates-page" data-mode="buy">', PAGE)
        self.assertIn('data-side="buy" aria-pressed="true"', PAGE)


if __name__ == "__main__":
    unittest.main()
