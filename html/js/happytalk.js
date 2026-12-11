/* 상담 링크 연결 로더 (2026-12)
 * - 자체 상담챗 시험 운영(2026-12-08): CUSTOM_CHAT_URL 값이 있으면
 *   a[data-ht-page] 상담 링크와 window.ht.open() 직접 호출이 모두 자체 상담챗을 새 탭으로 연다.
 *   유입 구분값(data-ht-page, 또는 window.ht.setParams('parameter1=값'))은 ?from=으로 전달한다.
 * - CUSTOM_CHAT_URL을 빈 문자열('')로 바꾸면 아래 해피톡 SDK 방식으로 되돌아간다.
 * - 해피톡 방식에서는 SDK(happytalk.chat.v2)를 비동기 로드해 window.ht 인스턴스를 만들고,
 *   페이지별 버튼 위치 등은 include 전에 window.HAPPYTALK_OPTIONS(SDK options 객체)로 지정한다.
 */
(function () {
    'use strict';

    var CUSTOM_CHAT_URL = 'https://chat.koreagiftcard.co.kr/';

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
    var lastOpenAt = 0;
    var visitKey = 'koreagift-first-visit';
    var campaignSources = ['google', 'naver', 'daum', 'bing', 'kakao', 'instagram', 'facebook', 'youtube'];
    var campaignMedia = ['organic', 'cpc', 'ppc', 'paid', 'paidsearch', 'paid-search', 'paid_social', 'display', 'social', 'referral'];

    function firstVisit() {
        var current = new URL(window.location.href);
        var visit = { entry: current.origin + current.pathname };
        try {
            var previous = JSON.parse(sessionStorage.getItem(visitKey) || 'null');
            if (previous && typeof previous.entry === 'string' && new URL(previous.entry).origin === current.origin) return previous;
        } catch (e) { /* Storage may be unavailable. */ }
        try {
            var referrer = new URL(document.referrer);
            if (referrer.protocol === 'https:' && referrer.origin !== current.origin) visit.referrer = referrer.origin;
        } catch (e) { /* No referrer was supplied. */ }
        var source = (current.searchParams.get('utm_source') || '').trim().toLowerCase();
        var medium = (current.searchParams.get('utm_medium') || '').trim().toLowerCase();
        if (campaignSources.indexOf(source) !== -1) visit.source = source;
        if (campaignMedia.indexOf(medium) !== -1) visit.medium = medium;
        visit.googleAd = ['gclid', 'gbraid', 'wbraid'].some(function (key) { return current.searchParams.has(key); });
        try { sessionStorage.setItem(visitKey, JSON.stringify(visit)); } catch (e) { /* Current page remains available. */ }
        return visit;
    }

    var consultationVisit = CUSTOM_CHAT_URL ? firstVisit() : null;

    /* 같은 클릭에서 링크 위임 처리와 onclick의 window.ht.open()이 겹쳐도 새 탭은 한 번만 연다 */
    function openCustomChat(page) {
        var now = new Date().getTime();
        if (now - lastOpenAt < 1000) return;
        lastOpenAt = now;
        var url = new URL(CUSTOM_CHAT_URL);
        if (page) url.searchParams.set('from', page);
        var visit = consultationVisit;
        url.searchParams.set('site_entry', visit.entry);
        if (visit.referrer) url.searchParams.set('site_ref', visit.referrer);
        if (visit.source) url.searchParams.set('site_src', visit.source);
        if (visit.medium) url.searchParams.set('site_medium', visit.medium);
        if (visit.googleAd) url.searchParams.set('site_google_ad', '1');
        window.open(url.href, '_blank', 'noopener');
    }

    /* 기존 코드가 window.ht.setParams()/open()을 직접 부르는 페이지도 그대로 동작하게 하는 대체 객체 */
    function installCustomShim() {
        var param = '';
        window.ht = {
            setParams: function (s) {
                var m = /(?:^|&)parameter1=([^&]*)/.exec(String(s || ''));
                if (m) {
                    try { param = decodeURIComponent(m[1]); } catch (e) { param = m[1]; }
                }
            },
            open: function () { openCustomChat(param); },
            close: function () {},
            event: { on: function () {} }
        };
    }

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

    if (CUSTOM_CHAT_URL) {
        installCustomShim();
    } else {
        (function load() {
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
    }

    document.addEventListener('click', function (ev) {
        var a = ev.target && ev.target.closest ? ev.target.closest('a[data-ht-page]') : null;
        if (!a) return;
        ev.preventDefault();
        var page = a.getAttribute('data-ht-page') || '';
        if (CUSTOM_CHAT_URL) { openCustomChat(page); return; }
        if (ready) { openChat(page); }
        else { pendingPage = page; }
    }, true);
})();
