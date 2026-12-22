# -*- coding: utf-8 -*-
"""상품권딜: 판매처 링크 클릭 측정 회귀 테스트."""
import pathlib
import re
import unittest

PAGE = (pathlib.Path(__file__).resolve().parent.parent / "html" / "상품권딜.html").read_text(encoding="utf-8")


class DealClickTrackingTest(unittest.TestCase):
    def test_seller_click_event(self):
        self.assertIn("'deal_link_click'", PAGE)
        self.assertIn("a[rel~=\"sponsored\"]", PAGE)

    def test_every_seller_link_has_known_area(self):
        # 새 링크 종류가 생기면 측정 위치 표(DEAL_CLICK_AREAS)에도 추가해야 한다
        table = re.search(r"DEAL_CLICK_AREAS = \[(.*?)\];", PAGE, re.S).group(1)
        for tag in re.findall(r'<a [^>]*rel="[^"]*sponsored[^"]*"[^>]*>', PAGE):
            first = re.search(r'class="([\w-]+)', tag).group(1)
            self.assertIn("'%s'" % first, table)


if __name__ == "__main__":
    unittest.main()
