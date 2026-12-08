/* 해피톡 웹채팅 로더 + 상담 링크 연결 (2026-12 채널톡에서 교체)
 * - SDK(happytalk.chat.v2)를 비동기 로드해 window.ht 인스턴스를 만든다.
 * - a[data-ht-page] 클릭 → 채팅창 열기. data-ht-page 값은 상담 유입 구분값으로
 *   GA4 추적(chat-track.js)과 해피톡 parameter1에 함께 쓴다.
 * - 페이지별 버튼 위치 등은 include 전에 window.HAPPYTALK_OPTIONS(SDK options 객체)로 지정한다.
 */
(function () {
    'use strict';

    /* 자체 상담챗 시험 운영(2026-12-08): 값이 있으면 상담 링크가 해피톡 대신
     * 이 주소를 새 탭으로 연다(data-ht-page 구분값은 ?from=으로 전달).
     * 빈 문자열('')로 바꾸면 아래 해피톡 SDK 방식으로 되돌아간다. */
    var CUSTOM_CHAT_URL = 'https://chat-test.koreagift.cc/';

    var SDK_ID = 'happytalkSDK';
    var SDK_SRC = 'https://chat-static.happytalkio.com/sdk/happytalk.chat.v2.min.js';
    var SITE = {
        siteId: '4000004895',
        siteName: '한국상품권협회',
        categoryId: '220200',
        divisionId: '220201'
    };

    var ready = false;
    var pendingPage = null; /* SDK 준비 전에 클릭된 상담 링크의 구분값 */

    function openChat(page) {
        if (!window.ht) return;
        try { if (page) window.ht.setParams('parameter1=' + page); } catch (e) { /* 구분값 전달 실패는 무시 */ }
        try { window.ht.open(); } catch (e) { /* 열기 실패는 무시 */ }
    }

    /* 모바일 하단 고정 바가 있는 페이지에서 버튼을 바 위로 올린다.
     * SDK options.mobileButtonBottom이 인라인 스타일(bottom:10px)에 반영되지 않아
     * 버튼 iframe(#HappytalkIframe)의 스타일을 직접 보정한다. */
    function fixButtonOffset() {
        var off = window.HAPPYTALK_OPTIONS && window.HAPPYTALK_OPTIONS.mobileButtonBottom;
        if (!off || !window.matchMedia('(max-width: 768px)').matches) return;
        /* SDK가 초기화 중 스타일을 다시 쓰므로 일정 시간 반복 적용한다 */
        var tries = 0;
        var timer = setInterval(function () {
            var f = document.getElementById('HappytalkIframe');
            if (f && f.style.bottom !== off + 'px') { f.style.bottom = off + 'px'; }
            if (++tries >= 50) clearInterval(timer);
        }, 300);
    }

    function boot() {
        if (window.ht || typeof window.Happytalk !== 'function') return;
        var conf = {
            siteId: SITE.siteId,
            siteName: SITE.siteName,
            categoryId: SITE.categoryId,
            divisionId: SITE.divisionId
        };
        if (window.HAPPYTALK_OPTIONS) conf.options = window.HAPPYTALK_OPTIONS;
        window.ht = new window.Happytalk(conf);
        try {
            window.ht.event.on('happytalk:ready', function () {
                ready = true;
                if (pendingPage !== null) {
                    var p = pendingPage;
                    pendingPage = null;
                    openChat(p);
                }
            });
            window.ht.event.on('happytalk:close', fixButtonOffset);
        } catch (e) { ready = true; /* ready 이벤트를 못 걸어도 열기는 시도한다 */ }
        fixButtonOffset();
    }

    (function load() {
        if (CUSTOM_CHAT_URL) return; /* 자체 챗 시험 중에는 SDK를 싣지 않는다 */
        if (document.getElementById(SDK_ID)) return;
        var s = document.createElement('script');
        s.id = SDK_ID;
        s.async = true;
        s.src = SDK_SRC;
        s.addEventListener('load', boot, false);
        var x = document.getElementsByTagName('script')[0];
        if (x && x.parentNode) { x.parentNode.insertBefore(s, x); }
        else { document.head.appendChild(s); }
    })();

    document.addEventListener('click', function (ev) {
        var a = ev.target && ev.target.closest ? ev.target.closest('a[data-ht-page]') : null;
        if (!a) return;
        ev.preventDefault();
        var page = a.getAttribute('data-ht-page') || '';
        if (CUSTOM_CHAT_URL) {
            var url = CUSTOM_CHAT_URL + (page ? '?from=' + encodeURIComponent(page) : '');
            window.open(url, '_blank', 'noopener');
            return;
        }
        if (ready) { openChat(page); }
        else { pendingPage = page; }
    }, true);
})();
