/* 채널톡 상담 유입 GA4 이벤트 추적
 * - chat_cta_click: channel.io 링크 클릭 (cta_page = ?page= 구분값, cta_text = 링크 문구)
 * - chat_open / chat_created: 채널톡 SDK가 있는 페이지에서 메신저 열림 / 상담 생성
 */
(function () {
    'use strict';

    function send(name, params) {
        if (typeof window.gtag === 'function') {
            window.gtag('event', name, params || {});
        }
    }

    function pageValue(href) {
        try {
            var u = new URL(href, window.location.href);
            return decodeURIComponent(u.searchParams.get('page') || '');
        } catch (e) {
            return '';
        }
    }

    document.addEventListener('click', function (ev) {
        var el = ev.target;
        var a = el && el.closest ? el.closest('a[href*="channel.io"]') : null;
        if (!a) return;
        send('chat_cta_click', {
            cta_page: pageValue(a.getAttribute('href') || ''),
            cta_text: (a.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 50),
            page_path: window.location.pathname
        });
    }, true);

    function hookChannel() {
        if (!window.ChannelIO) return false;
        try {
            window.ChannelIO('onShowMessenger', function () {
                send('chat_open', { method: 'sdk', page_path: window.location.pathname });
            });
            window.ChannelIO('onChatCreated', function () {
                send('chat_created', { method: 'sdk', page_path: window.location.pathname });
            });
        } catch (e) { /* SDK 미부팅 등은 무시 */ }
        return true;
    }

    if (!hookChannel()) {
        var tries = 0;
        var timer = setInterval(function () {
            if (hookChannel() || ++tries >= 20) clearInterval(timer);
        }, 500);
    }
})();
