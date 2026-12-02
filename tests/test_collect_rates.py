# -*- coding: utf-8 -*-
"""시세 수집기 테스트 (네트워크 없이 도는 부분만)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import collect_rates as cr
import rate_parsers as rp


class TestShopRegistry(unittest.TestCase):
    def test_every_shop_has_a_parser(self):
        for s in cr.SHOPS:
            self.assertIn(s["key"], rp.PARSERS, f"{s['name']}: 파서 없음")

    def test_parsers_may_outlive_shops(self):
        """수집 대상에서 빠진 업체의 파서는 남겨 둔다.

        차단·인증서 만료 등으로 잠시 제외된 업체가 대부분이라,
        파서를 지우면 복구할 때 처음부터 다시 만들어야 한다.
        (파서는 픽스처 테스트로 계속 검증된다)
        """
        keys = {s["key"] for s in cr.SHOPS}
        self.assertTrue(keys <= set(rp.PARSERS), "SHOPS 에 파서 없는 업체가 있다")

    def test_shop_fields(self):
        for s in cr.SHOPS:
            for f in ("key", "name", "url", "area", "encoding"):
                self.assertIn(f, s, f"{s.get('name')}: {f} 누락")
            self.assertTrue(s["url"].startswith("http"))

    def test_no_aggregator_sources(self):
        """비교 사이트를 수집원으로 넣으면 안 된다(남의 DB 복제)."""
        for s in cr.SHOPS:
            self.assertNotIn("sisego", s["url"])

    def test_shop_names_unique(self):
        names = [s["name"] for s in cr.SHOPS]
        self.assertEqual(len(names), len(set(names)))


class TestRequestHeaders(unittest.TestCase):
    def test_user_agent_is_latin1_encodable(self):
        """HTTP 헤더는 latin-1 로만 인코딩된다.

        UA 에 한글을 넣으면 요청 단계에서 UnicodeEncodeError 가 나
        전 업체 수집이 통째로 실패한다(실제로 겪은 버그).
        """
        cr.UA.encode("latin-1")

    def test_user_agent_identifies_us(self):
        self.assertIn("koreagiftcard.co.kr", cr.UA)


class TestSummary(unittest.TestCase):
    def test_picks_cheapest_buy_and_highest_sell(self):
        shops = [
            {"name": "A", "rows": [{"brand": "신세계", "buy": 96800, "buyRate": 3.2,
                                    "sell": 96000, "sellRate": 4.0}]},
            {"name": "B", "rows": [{"brand": "신세계", "buy": 96200, "buyRate": 3.8,
                                    "sell": 96700, "sellRate": 3.3}]},
        ]
        s = {x["brand"]: x for x in cr.build_summary(shops)}["신세계"]
        self.assertEqual(s["bestBuy"]["price"], 96200)   # 살 때는 싼 쪽
        self.assertEqual(s["bestBuy"]["shop"], "B")
        self.assertEqual(s["bestSell"]["price"], 96700)  # 팔 때는 비싼 쪽
        self.assertEqual(s["bestSell"]["shop"], "B")

    def test_handles_missing_side(self):
        shops = [{"name": "A", "rows": [{"brand": "롯데", "buy": 95700, "buyRate": 4.3,
                                         "sell": None, "sellRate": None}]}]
        s = {x["brand"]: x for x in cr.build_summary(shops)}["롯데"]
        self.assertIsNotNone(s["bestBuy"])
        self.assertIsNone(s["bestSell"])

    def test_brand_with_no_data_is_none(self):
        s = {x["brand"]: x for x in cr.build_summary([])}["AK"]
        self.assertIsNone(s["bestBuy"])
        self.assertIsNone(s["bestSell"])

    def test_summary_covers_all_brands(self):
        summary = cr.build_summary([])
        self.assertEqual([x["brand"] for x in summary], cr.BRANDS)


class TestTrendChart(unittest.TestCase):
    """히어로 미니 차트 — 이력 파일을 임시로 바꿔치기해 검증한다."""

    def setUp(self):
        self._orig = cr.HISTORY_PATH
        self._tmp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "_tmp_history.json")

    def tearDown(self):
        cr.HISTORY_PATH = self._orig
        if os.path.exists(self._tmp):
            os.remove(self._tmp)

    def _write(self, points):
        import json
        with open(self._tmp, "w", encoding="utf-8") as f:
            json.dump({"points": points}, f, ensure_ascii=False)
        cr.HISTORY_PATH = self._tmp

    def test_returns_none_when_too_few_points(self):
        """점 2개로는 '동향'이 되지 않으므로 차트를 그리지 않는다."""
        self._write([{"t": "2026-08-12 10:00", "신세계": 96800},
                     {"t": "2026-08-12 11:00", "신세계": 96700}])
        self.assertIsNone(cr.build_trend())

    def test_returns_none_when_history_missing(self):
        cr.HISTORY_PATH = os.path.join(os.path.dirname(self._tmp), "_no_such_file.json")
        self.assertIsNone(cr.build_trend())

    def test_builds_coords_from_min_buy(self):
        self._write([
            {"t": "2026-08-12 10:00", "신세계": 96800, "롯데": 95700},
            {"t": "2026-08-12 11:00", "신세계": 96700, "롯데": 95500},
            {"t": "2026-08-12 12:00", "신세계": 96600, "롯데": 95900},
        ])
        t = cr.build_trend()
        self.assertIsNotNone(t)
        self.assertEqual(len(t["coords"]), 3)
        # 각 시점의 '전체 최저 살때'가 계열이 된다
        self.assertEqual([s["v"] for s in t["series"]], [95700, 95500, 95900])
        self.assertEqual(t["lo"], 95500)
        self.assertEqual(t["hi"], 95900)
        # 값이 낮을수록 y 가 커진다(SVG 좌표계는 위가 0)
        ys = [y for _, y in t["coords"]]
        self.assertGreater(ys[1], ys[2], "최저값 지점이 가장 아래여야 한다")
        # x 는 왼쪽에서 오른쪽으로 증가
        xs = [x for x, _ in t["coords"]]
        self.assertEqual(xs, sorted(xs))

    def test_chart_html_empty_without_history(self):
        cr.HISTORY_PATH = os.path.join(os.path.dirname(self._tmp), "_no_such_file.json")
        self.assertEqual(cr.build_hero_chart(), "")

    def test_chart_html_has_area_line_points(self):
        self._write([
            {"t": "2026-08-12 10:00", "신세계": 96800},
            {"t": "2026-08-12 11:00", "신세계": 96700},
            {"t": "2026-08-12 12:00", "신세계": 96600},
        ])
        html = cr.build_hero_chart()
        self.assertIn("kgc-chart-area", html)
        self.assertIn("kgc-chart-line", html)
        self.assertEqual(html.count("kgc-chart-point"), 3)
        # 면적은 반드시 닫혀야 한다(Z) — 안 닫히면 그라디언트가 이상하게 채워진다
        self.assertIn("Z", html)

    def test_chart_time_labels(self):
        self._write([{"t": f"2026-08-12 1{i}:00", "신세계": 96800 - i * 10}
                     for i in range(9)])
        labels = cr.build_hero_chart_time()
        # 점이 많아도 라벨은 6개까지만
        self.assertEqual(labels.count("<span>"), 6)
        self.assertIn("10:00", labels)


class TestHeroBoard(unittest.TestCase):
    def test_arrow_reflects_dir_field(self):
        """화살표는 summary[].dir 로만 결정된다(프리렌더·JS 가 같은 값을 쓰도록)."""
        data = {"summary": [
            {"brand": "신세계", "bestBuy": {"price": 96680, "shop": "A"},
             "bestSell": {"price": 96650, "shop": "B"}, "dir": "down"},
            {"brand": "롯데", "bestBuy": {"price": 95700, "shop": "A"},
             "bestSell": None, "dir": "up"},
            {"brand": "현대", "bestBuy": {"price": 96700, "shop": "A"},
             "bestSell": None},
        ]}
        html = cr.build_hero_table(data)
        self.assertIn("kgc-trend--down", html)
        self.assertIn("kgc-trend--up", html)
        # dir 이 없는 행은 빈 자리만 둔다(그리드 열이 밀리지 않게)
        self.assertEqual(html.count("kgc-trend--"), 2)
        self.assertIn('<span class="kgc-trend"></span>', html)

    def test_row_has_aria_labels(self):
        """헤더 없는 role="table" 대신 aria-label 로 열 의미를 준다."""
        data = {"summary": [
            {"brand": "신세계", "bestBuy": {"price": 96680, "shop": "A"},
             "bestSell": {"price": 96650, "shop": "B"}, "dir": "down"}]}
        html = cr.build_hero_table(data)
        self.assertIn('aria-label="살 때 최저 96,680원"', html)
        self.assertIn('aria-label="팔 때 최고 96,650원"', html)

    def test_skips_brand_without_data(self):
        data = {"summary": [{"brand": "AK", "bestBuy": None, "bestSell": None}]}
        self.assertNotIn("AK", cr.build_hero_table(data))


class TestPrerenderHelpers(unittest.TestCase):
    def test_won_formats_and_handles_none(self):
        self.assertEqual(cr.won(96700), "96,700원")
        self.assertEqual(cr.won(None), "—")

    def test_esc_escapes_html(self):
        self.assertEqual(cr.esc('<a href="x">&'), "&lt;a href=&quot;x&quot;&gt;&amp;")


class TestDailyHistory(unittest.TestCase):
    """일별 시세 이력 + 30일 추이 차트."""

    def setUp(self):
        import tempfile, json
        self.tmp = tempfile.mkdtemp()
        self._daily, self._hourly = cr.DAILY_HISTORY_PATH, cr.HISTORY_PATH
        cr.DAILY_HISTORY_PATH = os.path.join(self.tmp, "daily.json")
        cr.HISTORY_PATH = os.path.join(self.tmp, "hourly.json")
        self.json = json

    def tearDown(self):
        cr.DAILY_HISTORY_PATH, cr.HISTORY_PATH = self._daily, self._hourly

    def _result(self, updated_at, buy=96500, sell=96400):
        return {"updated_at": updated_at, "summary": [
            {"brand": "신세계",
             "bestBuy": {"price": buy, "shop": "A"},
             "bestSell": {"price": sell, "shop": "A"}}]}

    def _days(self):
        with open(cr.DAILY_HISTORY_PATH, encoding="utf-8") as f:
            return self.json.load(f)["days"]

    def test_같은_날짜는_마지막_값으로_덮어쓴다(self):
        cr.update_daily_history(self._result("2026-10-19 09:00", buy=96500))
        cr.update_daily_history(self._result("2026-10-19 23:00", buy=96300))
        days = self._days()
        self.assertEqual(len(days), 1)
        self.assertEqual(days[0]["신세계"]["buy"], 96300)
        self.assertEqual(days[0]["신세계"]["sell"], 96400)

    def test_첫_생성시_시간별_이력에서_살때를_백필한다(self):
        with open(cr.HISTORY_PATH, "w", encoding="utf-8") as f:
            self.json.dump({"points": [
                {"t": "2026-10-17 09:00", "신세계": 96700},
                {"t": "2026-10-17 18:00", "신세계": 96600},  # 같은 날 — 늦은 값이 남아야
                {"t": "2026-10-18 09:00", "신세계": 96500},
            ]}, f, ensure_ascii=False)
        cr.update_daily_history(self._result("2026-10-19 09:00"))
        days = self._days()
        self.assertEqual([d["d"] for d in days],
                         ["2026-10-17", "2026-10-18", "2026-10-19"])
        self.assertEqual(days[0]["신세계"]["buy"], 96600)
        self.assertNotIn("sell", days[0]["신세계"])  # 백필에는 팔때가 없다

    def test_이력_3일_미만이면_안내문구(self):
        cr.update_daily_history(self._result("2026-10-19 09:00"))
        self.assertIn("쌓는 중", cr.build_history_chart())

    def test_이력_3일이면_SVG_선과_범례가_나온다(self):
        for i, d in enumerate(["2026-10-17", "2026-10-18", "2026-10-19"]):
            cr.update_daily_history(self._result(f"{d} 09:00", buy=96500 - i * 100))
        html = cr.build_history_chart()
        self.assertIn("<svg", html)
        self.assertIn("신세계", html)
        self.assertIn("<path", html)
        self.assertIn("hist_legend", html)

    def test_수집_공백은_선을_끊고_데이터없음으로_표시(self):
        for i, d in enumerate(["2026-10-01", "2026-10-02", "2026-10-03",
                               "2026-10-10", "2026-10-11"]):
            cr.update_daily_history(self._result(f"{d} 09:00", buy=96500 - i * 50))
        html = cr.build_history_chart()
        self.assertIn("데이터 없음 10/4~10/9", html)
        self.assertIn("hist_gapline", html)
        self.assertIn('data-chart="', html)
        # 공백 사유 한 줄 — 추정값 미사용 고지
        self.assertIn("hist_gapnote", html)
        self.assertIn("10/4~10/9 구간은 수집 시스템 점검 등으로", html)

    def test_공백이_없으면_사유_문단도_없다(self):
        for i, d in enumerate(["2026-10-17", "2026-10-18", "2026-10-19"]):
            cr.update_daily_history(self._result(f"{d} 09:00", buy=96500 - i * 100))
        self.assertNotIn("hist_gapnote", cr.build_history_chart())

    def test_30일_통계_카드와_요약_문장(self):
        # 96500, 96400, 96300 → 최저 96300 / 최고 96500 / 중앙값 96400
        for i, d in enumerate(["2026-10-17", "2026-10-18", "2026-10-19"]):
            cr.update_daily_history(self._result(f"{d} 09:00", buy=96500 - i * 100))
        html = cr.build_history_chart()
        self.assertIn("hist_stats", html)
        self.assertIn("<i>최저</i>96,300원", html)
        self.assertIn("<i>최고</i>96,500원", html)
        self.assertIn("<i>중앙값</i>96,400원", html)
        # 날짜가 박힌 인용 가능 문장 + 집계 주체(협회) 명시
        self.assertIn("10/17~10/19 집계 3일 기준", html)
        self.assertIn("한국상품권협회가 매시간 수집한", html)

    def test_중앙값은_짝수_개수에서_가운데_두_값의_평균(self):
        for i, d in enumerate(["2026-10-16", "2026-10-17", "2026-10-18", "2026-10-19"]):
            cr.update_daily_history(self._result(f"{d} 09:00", buy=96000 + i * 100))
        # 96000,96100,96200,96300 → 중앙값 96150
        self.assertIn("<i>중앙값</i>96,150원", cr.build_history_chart())


class TestRatesCsv(unittest.TestCase):
    """일별 이력 CSV 내보내기 (화면 링크·Dataset distribution 대상)."""

    def setUp(self):
        import tempfile, json
        self.tmp = tempfile.mkdtemp()
        self._daily, self._csv = cr.DAILY_HISTORY_PATH, cr.CSV_PATH
        cr.DAILY_HISTORY_PATH = os.path.join(self.tmp, "daily.json")
        cr.CSV_PATH = os.path.join(self.tmp, "rates.csv")
        self.json = json

    def tearDown(self):
        cr.DAILY_HISTORY_PATH, cr.CSV_PATH = self._daily, self._csv

    def _write_days(self, days):
        with open(cr.DAILY_HISTORY_PATH, "w", encoding="utf-8") as f:
            self.json.dump({"days": days}, f, ensure_ascii=False)

    def test_헤더와_값과_빈칸(self):
        self._write_days([
            {"d": "2026-10-17", "신세계": {"buy": 96500, "sell": 96400}},
            {"d": "2026-10-18", "롯데": {"buy": 96000}},
        ])
        self.assertTrue(cr.write_rates_csv())
        with open(cr.CSV_PATH, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0].split(",")[:3], ["날짜", "신세계 살때", "신세계 팔때"])
        self.assertEqual(len(lines[0].split(",")), 1 + 2 * len(cr.BRANDS))
        self.assertEqual(lines[1].split(",")[:3], ["2026-10-17", "96500", "96400"])
        row2 = lines[2].split(",")
        self.assertEqual(row2[0], "2026-10-18")
        self.assertEqual(row2[1:3], ["", ""])          # 신세계 없음 → 빈칸 (추정값 금지)
        self.assertEqual(row2[3], "96000")              # 롯데 살때
        # 엑셀 호환 BOM
        with open(cr.CSV_PATH, "rb") as f:
            self.assertEqual(f.read(3), b"\xef\xbb\xbf")

    def test_이력을_못_읽으면_기존_CSV를_보존(self):
        with open(cr.CSV_PATH, "w", encoding="utf-8") as f:
            f.write("기존 내용")
        self.assertFalse(cr.write_rates_csv())          # daily.json 없음
        with open(cr.CSV_PATH, encoding="utf-8") as f:
            self.assertEqual(f.read(), "기존 내용")


if __name__ == "__main__":
    unittest.main()
