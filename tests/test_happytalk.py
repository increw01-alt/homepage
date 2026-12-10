# -*- coding: utf-8 -*-
"""채널톡 → 해피톡 교체(2026-12-07) 회귀 테스트.

- 모든 페이지에서 채널톡(channel.io / ChannelIO) 잔재가 없어야 한다.
- chat-track.js를 쓰는 페이지는 해피톡 로더(happytalk.js)도 함께 불러야 한다.
- 상담 링크(data-ht-page)는 빈 구분값이 없어야 한다.
- happytalk.js / chat-track.js 설정이 교체 설계와 일치해야 한다.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = ROOT / "html"


def iter_pages():
    for p in sorted(HTML.rglob("*")):
        if p.suffix.lower() in {".html", ".php"} and "css" not in p.parts:
            yield p


class HappytalkMigrationTest(unittest.TestCase):
    def test_no_channeltalk_left(self):
        for p in iter_pages():
            text = p.read_text(encoding="utf-8")
            self.assertNotIn("channel.io", text, "%s: channel.io 잔재" % p.name)
            self.assertNotIn("ChannelIO", text, "%s: ChannelIO 잔재" % p.name)

    def test_chat_pages_load_happytalk(self):
        for p in iter_pages():
            text = p.read_text(encoding="utf-8")
            if "/js/chat-track.js" in text:
                self.assertIn("/js/happytalk.js", text,
                              "%s: chat-track만 있고 happytalk 로더가 없다" % p.name)

    def test_chat_links_have_page_value(self):
        for p in iter_pages():
            text = p.read_text(encoding="utf-8")
            for m in re.finditer(r'data-ht-page="([^"]*)"', text):
                self.assertTrue(m.group(1).strip(),
                                "%s: 빈 data-ht-page 구분값" % p.name)

    def test_chat_links_do_not_open_new_tab(self):
        # href="#" 링크에 target="_blank"가 남아 있으면 새 탭에 빈 페이지가 뜬다
        anchor_re = re.compile(r"<a\b[^>]*data-ht-page[^>]*>", re.S)
        for p in iter_pages():
            text = p.read_text(encoding="utf-8")
            for m in anchor_re.finditer(text):
                self.assertNotIn("target=", m.group(0),
                                 "%s: 상담 링크에 target 속성 잔재" % p.name)

    def test_happytalk_js_config(self):
        text = (HTML / "js" / "happytalk.js").read_text(encoding="utf-8")
        self.assertIn("chat-static.happytalkio.com/sdk/happytalk.chat.v2.min.js", text)
        self.assertIn("'4000004895'", text)
        self.assertIn("data-ht-page", text)

    def test_custom_chat_switch(self):
        # 자체 상담챗 시험 운영(2026-12-08): 상담 링크와 window.ht.open() 직접 호출이 자체 챗으로 가야 한다
        text = (HTML / "js" / "happytalk.js").read_text(encoding="utf-8")
        self.assertIn("CUSTOM_CHAT_URL = 'https://chat.koreagiftcard.co.kr/'", text)
        self.assertIn("installCustomShim", text)
        self.assertIn("noopener", text)

    def test_chat_track_js_hooks(self):
        text = (HTML / "js" / "chat-track.js").read_text(encoding="utf-8")
        self.assertIn("data-ht-page", text)
        self.assertIn("happytalk:open", text)
        self.assertIn("happytalk:createChatRoom", text)
        # GA4 이벤트 이름은 채널톡 시절과 동일해야 보고 연속성이 유지된다
        for event in ("chat_cta_click", "chat_open", "chat_created"):
            self.assertIn(event, text)


if __name__ == "__main__":
    unittest.main()
