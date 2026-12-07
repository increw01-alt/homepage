/* 1:1 채팅 상담(해피톡) 유입 GA4 이벤트 추적
 * - chat_cta_click: a[data-ht-page] 상담 링크 클릭 (cta_page = data-ht-page 구분값, cta_text = 링크 문구)
 * - chat_open / chat_created: 채팅창 열림 / 상담 방 생성 (해피톡 SDK 이벤트, happytalk.js가 만든 window.ht 사용)
 * - 이벤트 이름은 채널톡 시절과 동일하게 유지해 GA4 보고 연속성을 지킨다.
 */
(function () {
    'use strict';

    function send(name, params) {
        if (typeof window.gtag === 'function') {
            window.gtag('event', name, params || {});
        }
    }

    document.addEventListener('click', function (ev) {
        var el = ev.target;
        var a = el && el.closest ? el.closest('a[data-ht-page]') : null;
        if (!a) return;
        send('chat_cta_click', {
            cta_page: a.getAttribute('data-ht-page') || '',
            cta_text: (a.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 50),
            page_path: window.location.pathname
        });
    }, true);

    function hookHappytalk() {
        var ht = window.ht;
        if (!(ht && ht.event && typeof ht.event.on === 'function')) return false;
        try {
            ht.event.on('happytalk:open', function () {
                send('chat_open', { method: 'sdk', page_path: window.location.pathname });
            });
            ht.event.on('happytalk:createChatRoom', function () {
                send('chat_created', { method: 'sdk', page_path: window.location.pathname });
            });
        } catch (e) { /* SDK 미준비 등은 무시 */ }
        return true;
    }

    if (!hookHappytalk()) {
        var tries = 0;
        var timer = setInterval(function () {
            if (hookHappytalk() || ++tries >= 40) clearInterval(timer);
        }, 500);
    }
})();
