# -*- coding: utf-8 -*-
"""상품권딜: 서버 렌더러(collect_deals.py)와 브라우저 렌더러(인라인 JS)의 규칙이 같은지 확인한다."""
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import collect_deals as cd  # noqa: E402

PAGE = (ROOT / "html" / "상품권딜.html").read_text(encoding="utf-8")
SOURCE = (ROOT / "collect_deals.py").read_text(encoding="utf-8")


def pairs(text):
    return dict(re.findall(r"""['"]([^'"]+)['"]\s*:\s*['"]([^'"]+)['"]""", text))


def deal(category, rate, **extra):
    return {"category": category, "items": [
        {"seller": "지마켓", "rate": rate, "title": category, "url": "https://item.gmarket.co.kr/1", **extra}]}


class DealRenderersTest(unittest.TestCase):
    def test_tables_match(self):
        js_order = re.search(r"const CATEGORY_ORDER = \[(.*?)\];", PAGE, re.S).group(1)
        self.assertEqual(re.findall(r"'([^']+)'", js_order), cd.CATEGORY_ORDER)
        for js_name, py_name in [("CATEGORY_TAB", "category_tabs"), ("BRAND_ICON", "brand_icons")]:
            js = re.search(r"const %s = Object\.assign\(Object\.create\(null\), \{(.*?)\}\);" % js_name, PAGE, re.S).group(1)
            py = re.search(r"    %s = \{(.*?)\n    \}" % py_name, SOURCE, re.S).group(1)
            self.assertTrue(pairs(js))
            self.assertEqual(pairs(js), pairs(py))

    def test_category_order_and_links(self):
        parts = cd.build_prerender({"updated_at": "2026-12-30 16:00", "deals": [
            deal("새종류 상품권", 3), deal("신세계 상품권", 1, price=99000, face=100000),
            deal("다른종류 상품권", 9), deal("컬쳐랜드 문화상품권", 5)]})
        nav = parts["catChips"]
        # 순서표에 있는 종류가 먼저, 나머지는 할인율 순. 링크는 딜 묶음 번호를 가리킨다
        self.assertEqual(re.findall(r'href="#dealcat-(\d)"', nav), ["3", "1", "2", "0"])
        self.assertIn("99,000원 <s>100,000원</s>", nav)
        self.assertEqual(re.findall(r'class="cat-block on" id="dealcat-(\d)"', parts["dealGroups"]), ["3"])

    def test_every_known_category_has_logo_file(self):
        icons = pairs(re.search(r"const BRAND_ICON = (.*?)\}\);", PAGE, re.S).group(1))
        for name in cd.CATEGORY_ORDER:
            self.assertIn(name, icons)
        for icon in icons.values():
            self.assertTrue((ROOT / "html/img/seo/brands" / (icon + ".webp")).is_file(), icon)

    def test_regular_price_items_are_marked_and_kept_out_of_stats(self):
        parts = cd.build_prerender({"updated_at": "2026-12-30 16:00", "deals": [
            deal("컬쳐랜드 문화상품권", 5, price=47500, face=50000),
            deal("CGV 교환권", 33.3, price=6000, face=9000, regular=True)]})
        self.assertIn("<div>정가 9,000원</div>", parts["dealGroups"])
        self.assertIn("<div>액면가 50,000원</div>", parts["dealGroups"])
        self.assertEqual(parts["catChips"].count(" data-regular"), 1)
        self.assertNotIn("33.3", parts["metaDesc"])
        self.assertNotIn("CGV", parts["jsonld"])

    def test_every_marker_exists_once(self):
        for name in cd.build_prerender({}):
            self.assertEqual(PAGE.count("<!--PR:%s-->" % name), 1, name)
            self.assertEqual(PAGE.count("<!--/PR:%s-->" % name), 1, name)


if __name__ == "__main__":
    unittest.main()
