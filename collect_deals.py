# -*- coding: utf-8 -*-
"""
상품권 최저가를 모아 할인율을 계산하고 html/deals.json 과 프리렌더를
자동 생성하는 스크립트.

데이터 소스:
  - 11번가 등록 딜: 상품 페이지의 JSON-LD 를 매 실행 조회해 현재가·품절 자동 반영
  - 수동 등록 딜(지마켓·옥션 등): manual_deals.json, 14일 지나면 자동 만료
  - 네이버 쇼핑 검색 API: 2026-07-31 폐지(SE05)되어 현재 비활성
    → NAVER_SHOP_SEARCH_ENABLED 주석 참고

사용법 (Windows PowerShell):
    python collect_deals.py

네이버 검색을 다시 켤 때만 키가 필요합니다. 키는 코드에 절대 넣지 말고
환경변수로만 전달합니다.
    $env:NAVER_CLIENT_ID="발급받은_Client_ID"
    $env:NAVER_CLIENT_SECRET="발급받은_Client_Secret"
"""

import os
import re
import sys
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

# 콘솔 한글 출력 안전 처리 (윈도우 cp949 대비)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

CLIENT_ID = os.environ.get("NAVER_CLIENT_ID")
CLIENT_SECRET = os.environ.get("NAVER_CLIENT_SECRET")

API_URL = "https://openapi.naver.com/v1/search/shop.json"

# ── 네이버 쇼핑 검색 API 중단 (2026-08-12 원인 확정) ─────────────
# 2026-07-31 18:43 KST 실행을 마지막으로 모든 검색어가 HTTP 404 로 실패해 왔다.
# 2026-08-12 Actions 에서 같은 키로 두 API 를 대조 호출한 결과:
#   /v1/search/shop.json → HTTP 404  errorCode "SE05"
#                          "Invalid search api (존재하지 않는 검색 api 입니다.)"
#   /v1/search/blog.json → HTTP 200  정상 응답 (같은 키·같은 앱)
# 블로그 검색이 성공하므로 키·앱·쿼터는 정상이며, 401(인증)도 429(한도)도 아닌
# SE05 는 "그 API 가 존재하지 않는다"는 뜻이다 → 쇼핑 검색 API 자체가 폐지됐다.
# 코드로 고칠 수 있는 장애가 아니므로 무의미한 매시간 404 호출을 중단한다.
# CATEGORIES 의 검색어·필터 정의는 그대로 남겨 둔다 — 네이버가 API 를 되살리거나
# 동등한 검색형 소스를 붙일 때 이 값을 True 로 되돌리면 즉시 복구된다.
NAVER_SHOP_SEARCH_ENABLED = False

# 수집 대상: 상품권 종류(컬럼) → 액면가별 검색어
# key     : 요약표 컬럼명
# name    : 딜 목록 카테고리 제목
# items   : 검색어(q)와 액면가(face)
# include : 제목에 이 중 하나가 반드시 있어야 인정
# deny    : 제목에 이 중 하나라도 있으면 제외(타 브랜드/묶음권 걸러냄)
CATEGORIES = [
    {"key": "컬처", "name": "컬쳐랜드 문화상품권",
     "include": ["컬쳐", "컬처"],
     "deny": ["신세계", "롯데", "현대", "백화점", "투썸", "스타벅스", "해피머니"],
     "items": [
        {"q": "컬쳐랜드 모바일 문화상품권 5만원", "face": 50000},
        {"q": "컬쳐랜드 모바일 문화상품권 3만원", "face": 30000},
        {"q": "컬쳐랜드 모바일 문화상품권 1만원", "face": 10000},
     ]},
    {"key": "문화", "name": "도서문화상품권 (북앤라이프)",
     "include": ["북앤라이프", "도서문화"],
     "deny": ["컬쳐", "컬처", "신세계", "롯데", "현대", "백화점", "투썸", "스타벅스"],
     "items": [
        {"q": "북앤라이프 도서문화상품권 5만원", "face": 50000},
        {"q": "북앤라이프 도서문화상품권 3만원", "face": 30000},
     ]},
    {"key": "롯데", "name": "롯데 상품권",
     "include": ["롯데"],
     "deny": ["신세계", "현대", "컬쳐", "컬처", "투썸", "스타벅스", "갤러리아",
              "시네마", "하이마트", "슈퍼", "면세", "홈쇼핑", "리아", "월드"],
     "items": [
        {"q": "롯데백화점 상품권 5만원", "face": 50000},
        {"q": "롯데백화점 상품권 10만원", "face": 100000},
        {"q": "롯데 모바일상품권 5만원", "face": 50000},
        {"q": "롯데상품권 10만원권", "face": 100000},
     ]},
    {"key": "현대", "name": "현대백화점 상품권",
     "include": ["현대"],
     "deny": ["신세계", "롯데", "컬쳐", "컬처", "투썸", "스타벅스", "갤러리아",
              "홈쇼핑", "면세", "자동차", "카드"],
     "items": [
        {"q": "현대백화점 상품권 5만원", "face": 50000},
        {"q": "현대백화점 상품권 10만원", "face": 100000},
        {"q": "현대백화점 모바일상품권", "face": 50000},
        {"q": "현대백화점상품권 10만원권", "face": 100000},
     ]},
    {"key": "신세계", "name": "신세계 상품권",
     "include": ["신세계"],
     "deny": ["롯데", "현대", "컬쳐", "컬처", "투썸", "스타벅스", "갤러리아",
              "면세", "아울렛"],
     "items": [
        {"q": "신세계 모바일상품권 5만원", "face": 50000},
        {"q": "신세계상품권 10만원", "face": 100000},
        {"q": "신세계 상품권 5만원권", "face": 50000},
        {"q": "SSG 신세계상품권", "face": 100000},
     ]},
]

# 신뢰할 수 있는 판매처만 노출.
# 1순위: 링크 도메인이 아래 신뢰 도메인이면 통과 (네이버 브랜드스토어/공식, 대형 오픈마켓).
#   → 현금화·소액결제성 사이트(상품권판다·달인페이 등 자체 도메인)는 자동 제외됨.
TRUST_DOMAINS = [
    "smartstore.naver.com", "brand.naver.com",   # 네이버 브랜드스토어/스마트스토어(공식)
    "gmarket.co.kr", "auction.co.kr", "11st.co.kr",
    "coupang.com", "ssg.com", "lotteon.com", "gsshop.com",
    "wemakeprice.com", "tmon.co.kr", "hmall.com", "cjonstyle.com", "hyundaihmall.com",
]
# 2순위: 판매처 이름에 아래가 포함돼도 통과 (도메인만으론 놓칠 수 있는 공식/대형몰 보완).
TRUST_ALLOW = [
    "지마켓", "G마켓", "gmarket", "옥션", "auction", "11번가", "위메프", "티몬",
    "인터파크", "쿠팡", "coupang", "SSG", "쓱", "롯데on", "lotteon",
    "플러스유", "플러스문", "모아핀", "핀큐", "플러스존",  # 협회 자체몰
]

# ── 노출 금지 브랜드 (신뢰 필터와 별개로 무조건 차단) ────────────
# 발행사 부도·지급불능 등으로 소비자 피해가 발생한 상품권은 할인율이 아무리 높아도
# 협회가 소개해서는 안 된다. 자동수집·수동등록 어느 경로로 들어와도 차단한다.
#   해피머니: 발행사 부도로 사용 불가 — 2026-08-12 실수로 등록됐다가 제거된 이력 있음
# 주의: 컬쳐랜드 딜 제목에 흔히 붙는 "해피캐시 충전 지원"은 별개 상품이므로
#       걸리지 않도록 브랜드명 자체("해피머니")로만 판정한다.
BLOCKED_BRANDS = ["해피머니"]


def is_blocked_brand(*texts):
    """상품명·카테고리 등에 노출 금지 브랜드가 있으면 True."""
    joined = " ".join(t for t in texts if t)
    return any(b in joined for b in BLOCKED_BRANDS)


# ── 링크프라이스 딥링크 자동 변환 ──────────────────────────────
# 승인완료 머천트의 상품 링크를 제휴(실적) 링크로 감쌉니다.
# 어필리에이트 ID는 링크프라이스 '한국상품권협회' 채널 기준.
LP_AFFILIATE_ID = "A100706248"
LP_MERCHANTS = {            # 도메인 → 머천트 코드 (승인완료만 등록)
    "gmarket.co.kr": "gmarket",
    "auction.co.kr": "auction",
    "lotteon.com": "lotteon",
    "11st.co.kr": "11st",       # 2026-12-02 머천트 목록에서 협회 채널 승인 확인
    # "emart.ssg.com": "emart", # 주의: 이마트몰은 제휴링크로 상품권 접속 시 구매 제한 → 변환 금지
    "gsshop.com": "gseshop",
    "hmall.com": "hmall",
    "lotteimall.com": "woori",
}


def to_deeplink(url):
    """신뢰 링크가 승인 머천트 도메인이면 링크프라이스 딥링크로 변환."""
    low = (url or "").lower()
    for domain, mcode in LP_MERCHANTS.items():
        if domain in low:
            return ("https://click.linkprice.com/click.php"
                    f"?m={mcode}&a={LP_AFFILIATE_ID}&l=9999"
                    f"&tu={urllib.parse.quote(url, safe='')}")
    return url


TAG_RE = re.compile(r"<[^>]+>")

# 모든 카테고리 공통 차단어 — 상품권이 '증정/사은품'으로 딸린 일반 상품 오탐 방지
GLOBAL_DENY = ["세트", "사은품", "증정", "파운데이션", "화장품", "크림", "에센스",
               "향수", "쿠션", "립스틱", "선물세트", "기획"]

# 11번가 상품 페이지는 일반 요청으로 접근 가능 → 등록 딜의 가격을 실행 시마다 자동 갱신.
# (지마켓·옥션은 스크립트 접근을 차단하므로 수동 등록가를 그대로 사용)
BROWSER_HDRS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
}


def parse_face_from_name(name):
    """상품명에서 액면가 추출: '5만원' → 50000, '100,000원' → 100000."""
    m = re.search(r"(\d+)\s*만\s*원", name or "")
    if m:
        return int(m.group(1)) * 10000
    m = re.search(r"([\d,]{4,9})\s*원", name or "")
    if m:
        v = int(m.group(1).replace(",", ""))
        if v >= 1000:
            return v
    return None


def fetch_11st_live(url, face=None):
    """11번가 상품 페이지의 JSON-LD에서 상품명·판매가·정가·재고를 읽는다.

    반환: {"title", "price", "face", "rate"} / 품절·파싱실패·비정상가면 None.
    face 를 넘기지 않으면 정가(또는 상품명)에서 액면가를 자동 판별한다.
    """
    req = urllib.request.Request(url, headers=BROWSER_HDRS)
    with urllib.request.urlopen(req, timeout=12) as r:
        html = r.read().decode("utf-8", errors="ignore")

    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        ld = json.loads(m.group(1))
    except Exception:
        return None

    offers = ld.get("offers") or {}
    price = offers.get("price")
    if not isinstance(price, (int, float)) or price <= 0:
        return None

    # 품절/판매중단이면 제외
    if "InStock" not in str(offers.get("availability", "")):
        return None

    name = (ld.get("name") or "").strip()
    # 액면가 판정: 등록 시 지정한 face 가 있으면 그것이 우선.
    # 없으면 "정가(priceSpecification)"와 "상품명에서 읽은 액면가" 중 **큰 값**을 쓴다.
    #   11번가는 할인 상품에서도 priceSpecification 에 정가가 아니라 판매가를 그대로
    #   넣어두는 경우가 있다(예: [10만원권] 현대백화점 상품권 → 판매가·정가 모두 98,000).
    #   그 값을 액면가로 믿으면 할인율이 0%로 계산돼 정상 딜이 통째로 누락된다.
    #   액면가는 판매가보다 작을 수 없으므로 둘 중 큰 값을 택하는 편이 안전하며,
    #   과도하게 큰 값은 아래 상식 범위 검증(70~102%)에서 걸러진다.
    if not face:
        spec = offers.get("priceSpecification") or {}
        spec_face = spec.get("price")
        name_face = parse_face_from_name(name)
        cands = [v for v in (spec_face, name_face) if isinstance(v, (int, float)) and v > 0]
        face = max(cands) if cands else None
    if not face:
        return None

    price = int(price)
    face = int(face)
    # 액면가 대비 상식적 범위(70~102%)만 인정 — 오탐 방지
    if not (face * 0.70 <= price <= face * 1.02):
        return None
    rate = round((face - price) / face * 100, 1)
    if rate <= 0:
        return None
    return {"title": name, "price": price, "face": face, "rate": rate}


def is_trusted(link, seller):
    url = (link or "").lower()
    if any(d in url for d in TRUST_DOMAINS):
        return True
    s = (seller or "").lower()
    return any(k.lower() in s for k in TRUST_ALLOW)


def clean(text):
    """검색 결과 title 의 <b> 태그 등 제거."""
    return TAG_RE.sub("", text).replace("&amp;", "&").strip()


def search_shop(query, display=100):
    """네이버 쇼핑 검색 API 호출 → items 리스트 반환."""
    params = urllib.parse.urlencode({"query": query, "display": display, "sort": "asc"})
    req = urllib.request.Request(API_URL + "?" + params)
    req.add_header("X-Naver-Client-Id", CLIENT_ID)
    req.add_header("X-Naver-Client-Secret", CLIENT_SECRET)
    with urllib.request.urlopen(req, timeout=10) as res:
        data = json.loads(res.read().decode("utf-8"))
    return data.get("items", [])


def best_deals_for(query, face, include, deny, must):
    """한 검색어에 대해 액면가 근처 + 브랜드 일치 매물만 골라 할인율 계산."""
    out = []
    for it in search_shop(query):
        # 신뢰 판매처만 통과 (현금화·소액결제성 사이트 제외)
        seller = clean(it.get("mallName", "기타"))
        link = it.get("link", "")
        if not is_trusted(link, seller):
            continue
        title = clean(it.get("title", ""))
        # 노출 금지 브랜드(발행사 부도 등)는 할인율과 무관하게 제외
        if is_blocked_brand(title):
            continue
        # 브랜드 필터: include 중 하나 이상 포함 / must 는 모두 포함 / deny 는 하나도 없어야
        if include and not any(k in title for k in include):
            continue
        if must and not all(k in title for k in must):
            continue
        if deny and any(k in title for k in deny):
            continue
        # 상품권이 '사은품'으로 딸린 일반 상품(화장품 세트 등) 오탐 차단
        if any(k in title for k in GLOBAL_DENY):
            continue
        try:
            price = int(it.get("lprice", 0))
        except ValueError:
            continue
        if price <= 0:
            continue
        # 액면가의 80%~102% 범위만 (묶음/사은품/오인식 제거)
        if not (face * 0.80 <= price <= face * 1.02):
            continue
        rate = round((face - price) / face * 100, 1)
        if rate <= 0:
            continue
        out.append({
            "seller": seller,
            "rate": rate,
            "price": price,
            "face": face,
            "title": title,
            "url": to_deeplink(link or "#"),
        })
    return out


# 수동 등록 딜의 유효 기간(일) — 가격 자동 갱신이 불가능한 판매처(지마켓·옥션)는
# 등록일이 오래되면 시세가 틀어질 수 있으므로 자동으로 노출에서 제외한다.
MANUAL_STALE_DAYS = 14
# 11번가 조회가 막혔을 때(2026-12-15부터 Cloudflare 차단) 핫딜 메일에서 옮겨 적은 가격을 대신 쓰는 기한(일).
# 메일은 2시간마다 오므로 짧게 둔다 — 메일 반영이 멈추면 낡은 가격이 계속 보이지 않게.
MANUAL_11ST_FALLBACK_DAYS = 3


def days_since_checked(checked):
    """checked 날짜(YYYY-MM-DD)로부터 KST 오늘까지 경과 일수. 없거나 형식 오류면 None."""
    if not checked:
        return None  # 확인일이 없으면 신뢰할 수 없음
    try:
        d = datetime.strptime(checked, "%Y-%m-%d").date()
    except ValueError:
        return None
    kst_today = datetime.now(timezone(timedelta(hours=9))).date()
    return (kst_today - d).days


# 11번가 실시간 조회 직전 성공값 캐시.
# 11번가가 러너 IP에 502/503을 돌려주는 일이 있다(2026-11-02~ 실제 사례). 이때 URL만
# 등록된 11번가 딜은 통째로 사라져, 수동딜 만료와 겹치면 딜 0건 → 수집 실패가 된다.
# 조회 "오류"(네트워크·HTTP 오류)일 때만 직전 성공값을 유효 시간 동안 대신 쓰고,
# 조회는 됐는데 품절·판매중단·비정상가인 경우에는 캐시를 지워 다시 노출하지 않는다.
# 캐시로 채운 딜은 live_items 에 세지 않으므로 live_zero_streak 감시는 그대로 동작한다.
LIVE_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live_11st_cache.json")
LIVE_CACHE_TTL_HOURS = 48
KST = timezone(timedelta(hours=9))


def _cache_age_hours(entry, now):
    try:
        fetched = datetime.fromisoformat(entry["fetched_at"])
    except Exception:
        return None
    return (now - fetched).total_seconds() / 3600


def load_live_cache(path=LIVE_CACHE_PATH):
    """11번가 직전 성공값 캐시를 읽는다. 없거나 깨졌으면 빈 dict."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"[경고] {os.path.basename(path)} 읽기 실패: {e}")
        return {}


def live_cache_get(cache, url, now=None):
    """유효 시간(LIVE_CACHE_TTL_HOURS) 안의 캐시 항목만 돌려준다."""
    entry = cache.get(url)
    if not isinstance(entry, dict):
        return None
    age = _cache_age_hours(entry, now or datetime.now(KST))
    if age is None or age < 0 or age > LIVE_CACHE_TTL_HOURS:
        return None
    if not entry.get("rate") or not entry.get("title"):
        return None
    return entry


def save_live_cache(cache, path=LIVE_CACHE_PATH, now=None):
    """유효 시간이 지난 항목을 버리고 저장한다 (파일이 무한히 커지지 않게)."""
    now = now or datetime.now(KST)
    kept = {}
    for url, entry in sorted(cache.items()):
        age = _cache_age_hours(entry, now) if isinstance(entry, dict) else None
        if age is not None and 0 <= age <= LIVE_CACHE_TTL_HOURS:
            kept[url] = entry
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(kept, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return kept


def load_manual_deals(live_cache=None, path=None):
    """manual_deals.json 의 수동 등록 딜을 읽어 카테고리별로 반환.

    반환: (카테고리별 딜, 11번가 실시간 조회 성공 수, 캐시로 대신 채운 11번가 딜 수,
           수동딜 만료 현황 {"expiring": ["D-n 판매처 상품명", ...], "expired": 만료 제외 건수})
    live_cache 를 넘기면 11번가 조회 성공값을 기록하고, 조회 오류 시 그 값을 쓴다.
    """
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual_deals.json")
    if not os.path.exists(path):
        return {}, 0, 0, {"expiring": [], "expired": 0}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"[경고] manual_deals.json 읽기 실패: {e}")
        return {}, 0, 0, {"expiring": [], "expired": 0}
    by_cat = {}
    expired = []   # 만료로 제외된 수동 딜 (요약 경고용)
    expiring = []  # 만료 임박 수동 딜 (요약 경고용)
    # 네이버 쇼핑 검색 폐지 후 11번가 실시간 조회가 유일하게 남은 자동 갱신 경로다.
    # 이 건수가 0 이 되면 페이지에 자동 검증되는 딜이 하나도 없다는 뜻이므로 감시한다.
    live_ok = 0
    live_cached = 0  # 조회 오류로 직전 성공값(캐시)을 대신 쓴 11번가 딜 수
    for d in data.get("deals", []):
        url = d.get("url", "")
        # URL 미입력(플레이스홀더) 항목은 건너뜀
        if not url or url.startswith("여기에") or url == "#":
            continue
        rate = d.get("rate", 0)
        face = d.get("face")
        price = d.get("price")
        title = d.get("title", "")
        seller = d.get("seller", "")

        # 노출 금지 브랜드는 등록돼 있어도 화면에 내보내지 않는다.
        # (11번가 실시간 조회 전에 판정 — 상품명이 뒤늦게 바뀌는 경우는 아래에서 한 번 더)
        if is_blocked_brand(title, d.get("category", "")):
            print(f"::warning::[차단] 노출 금지 브랜드 딜 제외: {d.get('category','')} {title[:30] or url}")
            continue

        # 11번가 딜: 상품명·가격·할인율을 실행마다 자동 갱신 (URL만 등록해도 동작)
        if "11st.co.kr" in url:
            try:
                live = fetch_11st_live(url, face)
                if live:
                    rate = live["rate"]
                    title = live["title"] or title
                    face = live["face"]
                    price = live["price"]
                    seller = seller or "11번가"
                    # 실시간 조회로 상품명이 바뀌었을 수 있으므로 갱신된 이름으로 재판정
                    if is_blocked_brand(title):
                        print(f"::warning::[차단] 노출 금지 브랜드 딜 제외(실시간 상품명): {title[:40]}")
                        continue
                    live_ok += 1
                    if live_cache is not None:
                        live_cache[url] = {
                            "title": title, "price": price, "face": face, "rate": rate,
                            "fetched_at": datetime.now(KST).isoformat(timespec="minutes"),
                        }
                else:
                    # 품절·판매중단·비정상가 → 노출 제외 (등록값으로 잘못 노출하지 않음)
                    print(f"[제외] 11번가 딜 확인 불가(품절/변경): {title[:30] or url}")
                    if live_cache is not None:
                        live_cache.pop(url, None)  # 품절 상품을 캐시로 되살리지 않게
                    continue
            except Exception as e:
                print(f"[경고] 11번가 조회 오류({title[:20] or url}): {e}")
                cached = live_cache_get(live_cache, url) if live_cache is not None else None
                if cached:
                    rate = cached["rate"]
                    title = cached["title"]
                    face = cached.get("face")
                    price = cached.get("price")
                    seller = seller or "11번가"
                    if is_blocked_brand(title):
                        continue
                    live_cached += 1
                    print(f"[캐시] 11번가 직전 성공값 사용({cached['fetched_at']}): {title[:30]}")
                elif not rate or not title:
                    continue  # 등록 정보도 없으면 건너뜀
                else:
                    # 핫딜 메일에서 옮겨 적은 가격: 확인일이 기한 안일 때만 쓴다
                    days = days_since_checked(d.get("checked"))
                    if days is None or days > MANUAL_11ST_FALLBACK_DAYS:
                        print(f"[만료] 11번가 메일 가격 기한 지남(checked={d.get('checked') or '없음'}): {title[:30]}")
                        continue
                    seller = seller or "11번가"
            time.sleep(0.3)

        else:
            # 11번가가 아닌 딜(지마켓·옥션 등)은 가격 자동 갱신이 안 되므로
            # 확인일이 오래되면 잘못된 시세를 노출하지 않도록 자동 제외한다.
            days = days_since_checked(d.get("checked"))
            if days is None or days > MANUAL_STALE_DAYS:
                print(f"[만료] 제외(checked={d.get('checked') or '없음'}): {seller} {title[:30] or url}")
                expired.append(f"{seller} {title[:20] or url}")
                continue
            # 자정(KST) 경계에서 소리 없이 일괄 소멸하는 일을 막기 위한 사전 예고
            days_left = MANUAL_STALE_DAYS - days + 1  # 노출 제외까지 남은 일수
            if days_left <= 3:
                print(f"[만료 임박] D-{days_left}: {seller} {title[:30] or url}")
                expiring.append(f"D-{days_left} {seller} {title[:20] or url}")

        if not rate or not title:
            print(f"[제외] 정보 부족(rate/title 없음): {url}")
            continue

        by_cat.setdefault(d.get("category", "기타"), []).append({
            "seller": seller,
            "rate": rate,
            "price": price,
            "face": face,
            "title": title,
            "url": to_deeplink(url),
            "manual": True,
        })

    # 경고는 건당이 아니라 요약 한 줄로 — GitHub Actions 애너테이션은 스텝당
    # warning 10개까지만 표시되므로, 일괄 만료(11건 등)가 다른 중요 경고
    # (자동수집 0건 등)를 애너테이션에서 밀어내지 않게 한다. 상세는 개별 로그 참조.
    if expired:
        print(f"::warning::[만료] 수동 딜 {len(expired)}건 노출 제외({MANUAL_STALE_DAYS}일 경과/checked 누락) — 시세 확인 후 manual_deals.json 의 checked 갱신 시 재노출: "
              + "; ".join(expired[:5]) + (f" 외 {len(expired) - 5}건" if len(expired) > 5 else ""))
    if expiring:
        print(f"::warning::[만료 임박] 수동 딜 {len(expiring)}건 — manual_deals.json 의 checked 갱신 필요: "
              + "; ".join(expiring[:5]) + (f" 외 {len(expiring) - 5}건" if len(expiring) > 5 else ""))
    if live_cached:
        print(f"::warning::[캐시] 11번가 조회 오류로 딜 {live_cached}건을 직전 성공값"
              f"({LIVE_CACHE_TTL_HOURS}시간 이내)으로 노출했습니다 — 11번가 응답(502/503 등)을 점검하세요.")
    return by_cat, live_ok, live_cached, {"expiring": expiring, "expired": len(expired)}


# ─────────────────────────────────────────────────────────────
# 프리렌더: 수집 결과를 상품권딜.html 의 마커 구간에 정적 HTML로 굽는다.
# 네이버 크롤러(Yeti)는 JS를 렌더링하지 않으므로, 딜 데이터가 원본 HTML에
# 있어야 검색에 노출된다. JS는 페이지를 열 때 deals.json 으로 다시 그리므로
# 이중 렌더 문제는 없다 (성공 시 innerHTML 통째 교체).
# ─────────────────────────────────────────────────────────────

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEAL_PAGE = os.path.join(BASE_DIR, "html", "상품권딜.html")
SITEMAP_PATH = os.path.join(BASE_DIR, "html", "sitemap.xml")
HISTORY_PATH = os.path.join(BASE_DIR, "html", "rates_history.json")  # 시세 트렌드 이력 (14일)
PAGE_URL = "https://koreagiftcard.co.kr/상품권딜"
# IndexNow 공개 키 — html/<키>.txt 파일과 반드시 일치해야 한다 (공개되어도 무방한 값)
INDEXNOW_KEY = "d907cfe3732b7f0d4a64d7f84e3c9c28"

# ── 핫딜 알림 (고할인 복귀 감지) ─────────────────────────────────
# 카테고리 최고 할인율이 '직전 수집보다 오르면서' 이 값 이상이 될 때만 알림을 만든다.
# 상승-교차 방식이라 상시 고할인 품목(예: 에그머니 8%)이 매시간 울리지 않는다.
ALERT_MIN_RATE = 6.0
ALERT_KEEP_DAYS = 60
ALERTS_PATH = os.path.join(BASE_DIR, "html", "deal_alerts.json")  # 알림 이력
DEALS_RSS_PATH = os.path.join(BASE_DIR, "html", "deals_rss.xml")  # 구독용 알림 피드

# 아래 상수·마크업은 상품권딜.html 의 JS 렌더러와 1:1 동일해야 한다.
# 마크업 구조를 바꿀 때는 반드시 양쪽을 함께 수정할 것.
CHEVRON_SVG = ('<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
               '<path d="M9 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2"'
               ' stroke-linecap="round" stroke-linejoin="round"/></svg>')

# ── 검색 노출용 텍스트 자산 (SEO) ────────────────────────────────
# 배경: 이 페이지는 제목과 가격 목록뿐이라 검색엔진이 읽을 문장이 거의 없었다.
# 네이버 연관검색어("{종류} 핫딜")로 잡히려면 ① 제목이 그 문구와 일치하고
# ② 그 주제를 설명하는 문장이 본문에 있어야 한다.
# 아래 두 상수는 상품권딜.html 의 JS 렌더러에 있는 동명의 객체와 **내용이 같아야 한다**
# (프리렌더와 JS 렌더 결과가 달라지면 크롤러와 사용자가 다른 화면을 보게 된다).

# 딜 그룹 제목 — 연관검색어 형태("{종류} 핫딜")에 맞춘다. 없으면 "{카테고리} 핫딜".
CATEGORY_HEADING = {
    "도서문화상품권 (북앤라이프)": "도서문화상품권 핫딜 (북앤라이프)",
    "에그머니": "에그머니 핫딜",
    "구글플레이 기프트카드": "구글플레이 기프트카드 핫딜",
}

# 종류별 설명 문단 — 사용처·할인율 특성·구매 요령을 2~3문장으로.
# 시세처럼 시간에 따라 변하는 값은 넣지 않는다(정적 문안이라 금방 낡는다).
CATEGORY_INTRO = {
    "컬쳐랜드 문화상품권":
        "컬쳐랜드 문화상품권은 문화상품권 가운데 거래가 가장 활발한 종류입니다. "
        "컬쳐캐시로 충전해 두면 온라인 서점과 게임, 음원, 영화 예매 등에 두루 쓸 수 있습니다. "
        "액면가에 따라 할인율이 다르게 형성되니 1만원권부터 10만원권까지 실구매가를 비교해 보세요.",
    "도서문화상품권 (북앤라이프)":
        "도서문화상품권은 북앤라이프가 발행하며 교보문고·예스24·알라딘 등 주요 인터넷 서점에서 "
        "도서 구매에 사용할 수 있습니다. 같은 액면가라도 판매 상품에 따라 할인율이 달라지므로 "
        "아래 목록에서 실구매가를 확인하고 고르시는 편이 좋습니다.",
    "롯데 상품권":
        "롯데 상품권은 롯데백화점을 비롯한 롯데 계열 매장에서 사용하는 상품권입니다. "
        "백화점 상품권은 문화상품권과 달리 온라인 할인 폭이 1% 안팎으로 작게 유지됩니다. "
        "큰 금액이 필요하다면 할인보다 결제 방식을 바꾸는 편이 유리할 수 있습니다.",
    "현대백화점 상품권":
        "현대백화점 상품권은 현대백화점과 현대아울렛에서 사용합니다. "
        "발행사가 온라인 대량 할인을 제한해 할인율이 낮게 유지되는 종류라, "
        "정가보다 조금이라도 싼 매물이 나왔을 때를 잡는 것이 사실상의 요령입니다.",
    "신세계 상품권":
        "신세계 상품권은 신세계백화점과 이마트 등 계열 매장에서 두루 쓸 수 있어 활용도가 높습니다. "
        "SSG 상품권과 신세계백화점 교환권은 사용처와 할인율이 조금씩 다르므로 "
        "아래 목록에서 조건을 확인하고 선택하세요.",
    "구글플레이 기프트카드":
        "구글플레이 기프트카드는 안드로이드 앱·게임 결제와 구독료 납부에 사용하는 충전형 상품권입니다. "
        "코드로 발송되는 상품이 많아 할인 물량이 빠르게 소진되는 편입니다.",
    "에그머니":
        "에그머니는 온라인 게임 결제에 주로 쓰이는 상품권입니다. "
        "소액권 위주로 유통되므로 필요한 금액만큼 나누어 구매하는 경우가 많습니다.",
    "이마트 상품권":
        "이마트 상품권은 이마트와 트레이더스 등 대형마트 장보기에 사용합니다. "
        "할인 폭 자체는 작지만 생활비 지출이 큰 가구일수록 누적 효과가 있어 "
        "정기적으로 시세를 확인해 두면 도움이 됩니다.",
}


def cat_heading(category):
    """딜 그룹 제목 — 연관검색어 형태로."""
    return CATEGORY_HEADING.get(category) or f"{category} 핫딜"


MALL_LOGO = {
    "11번가": "img/mall/11st.png",
    "지마켓": "img/mall/gmarket.png",
    "옥션": "img/mall/auction.png",
    "롯데온": "img/mall/lotteon.png",
    "롯데on": "img/mall/lotteon.png",
    "네이버": "img/mall/naver.png",
    "카카오 선물하기": "img/mall/kakaogift.png",
}
LOGO_FALLBACK = "this.parentNode.classList.remove('has_logo');this.outerHTML=this.alt;"
NAVER_STORE_RE = re.compile(r"(smartstore|brand|shopping)\.naver\.com")

# 라이브 시세 스트림 티커 — 카테고리(첫 단어) → 브랜드 로고 / 폴백 칩 색상
# JS 렌더러의 TICKER_LOGO/TICKER_CHIP 과 동일해야 함.
TICKER_LOGO = {
    # 파일명은 ASCII 로 유지 — 한글 파일명은 URL 인코딩·캐시 키 문제를 일으킬 수 있음
    "컬쳐랜드": "img/1/ticker-cultureland.png",
    "도서문화상품권": "img/1/ticker-booknlife.png",
    "롯데": "img/1/ticker-lotte.png",
    "신세계": "img/1/ticker-shinsegae.png",
}
TICKER_CHIP = {
    "컬쳐랜드": "#7A5AF8",
    "도서문화상품권": "#0FA47F",
    "롯데": "#E60013",
    "신세계": "#1F2937",
    "현대백화점": "#0B4A32",
}


def esc(s):
    """JS 렌더러의 esc() 와 동일한 HTML 이스케이프."""
    return (str("" if s is None else s)
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


def fmt_rate(v):
    """5.0 → '5', 5.2 → '5.2' — JS 의 숫자 문자열 표기와 동일하게."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return str(int(f)) if f == int(f) else str(f)


def seller_mark(name, naver_sellers):
    """판매처 표기: 로고 마켓은 로고, 네이버 스토어는 네이버 로고+스토어명, 그 외 이름."""
    src = MALL_LOGO.get(name)
    if src:
        return f'<img class="mall_logo" src="{src}" alt="{esc(name)}" onerror="{LOGO_FALLBACK}">'
    if name in naver_sellers:
        return ('<img class="platform_logo" src="img/mall/naver.png" alt="네이버" onerror="this.remove();">'
                f'<span class="store_name" title="{esc(name)}">{esc(name)}</span>')
    return esc(name)


def seller_class(name, naver_sellers):
    if name in MALL_LOGO:
        return " has_logo"
    return " has_platform" if name in naver_sellers else ""


def pill_class(rate):
    """할인율 크기에 따른 pill 농도 차등 — JS 렌더러의 pillClass() 와 동일해야 함."""
    if rate >= 6:
        return " hot"
    if rate >= 5:
        return " r5"
    if rate >= 3:
        return ""
    return " r1"


def item_price(it):
    """딜 목록의 실구매가 표기 (가격 정보가 있는 딜만)."""
    price = it.get("price")
    if not price:
        return ""
    return f'<span class="d_price">{price:,}원</span>'


def fmt_face(face):
    """액면가 표기: 50000 → '5만원권' — JS 렌더러의 fmtFace() 와 동일해야 함."""
    if not face:
        return ""
    face = int(face)  # float 로 들어와도 JS 표기('5만원권')와 어긋나지 않게
    if face % 10000 == 0:
        return f"{face // 10000}만원권"
    return f"{face:,}원권"


def append_history(result):
    """매시간 최고 할인율 1점을 rates_history.json 에 기록 (트렌드 차트용, 14일 보관).
    이력 기록 실패가 수집 자체를 막지는 않는다."""
    try:
        rates = [it["rate"] for g in result.get("deals", []) for it in g.get("items", [])]
        if not rates:
            return
        if os.path.exists(HISTORY_PATH):
            try:
                with open(HISTORY_PATH, encoding="utf-8") as f:
                    hist = json.load(f).get("points", [])
            except Exception as e:
                # 파일이 있는데 못 읽으면 덮어쓰지 않는다 — 조용한 이력 소실 방지.
                # 다음 정상 실행에서 파일이 복구되면 자연히 재개된다.
                print(f"::warning::rates_history.json 파싱 실패({e}) — 이번 시간 기록 생략")
                return
        else:
            hist = []
        t = result["updated_at"]
        if hist and hist[-1].get("t") == t:
            return
        hist.append({"t": t, "best": round(max(rates), 1),
                     "avg": round(sum(rates) / len(rates), 2)})
        cutoff = (datetime.now(timezone(timedelta(hours=9)))
                  - timedelta(days=14)).strftime("%Y-%m-%d %H:%M")
        hist = [p for p in hist if isinstance(p, dict) and p.get("t", "") >= cutoff]
        # 임시 파일 + 원자적 교체 — 쓰기 도중 중단돼도 잘린 파일이 남지 않게
        tmp = HISTORY_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"points": hist}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, HISTORY_PATH)
    except Exception as e:
        print(f"::warning::시세 이력 기록 실패: {e}")


TREND_EMPTY = '<p class="trend_empty">시세 이력을 수집하는 중입니다. 잠시 후 다시 확인해 주세요.</p>'


def build_trend():
    """rates_history.json → 최근 7일 최고 할인율 스파크라인 SVG + 전일 대비 요약.
    프리렌더 전용 구간 — JS 렌더러는 이 영역을 다시 그리지 않는다.
    이력이 어떻게 오염돼 있어도 수집 잡을 죽이지 않는다 (실패 시 안내 문구)."""
    try:
        return _build_trend_inner()
    except Exception as e:
        print(f"::warning::트렌드 차트 생성 실패: {e}")
        return TREND_EMPTY


def _median3(vals):
    """3점 중앙값 필터 — 단일 포인트 결측 스파이크 제거 (표시 전용, 원본 미변경)."""
    if len(vals) < 3:
        return list(vals)
    out = [vals[0]]
    for i in range(1, len(vals) - 1):
        out.append(sorted(vals[i - 1:i + 2])[1])
    out.append(vals[-1])
    return out


def _smooth_path(coords):
    """Catmull-Rom → Bezier 변환으로 부드러운 곡선 경로 생성."""
    if len(coords) < 3:
        return "M" + " L".join(f"{x},{y}" for x, y in coords)
    d = f"M{coords[0][0]},{coords[0][1]}"
    for i in range(len(coords) - 1):
        p0 = coords[i - 1] if i else coords[i]
        p1, p2 = coords[i], coords[i + 1]
        p3 = coords[i + 2] if i + 2 < len(coords) else p2
        c1x = round(p1[0] + (p2[0] - p0[0]) / 6, 1)
        c1y = round(p1[1] + (p2[1] - p0[1]) / 6, 1)
        c2x = round(p2[0] - (p3[0] - p1[0]) / 6, 1)
        c2y = round(p2[1] - (p3[1] - p1[1]) / 6, 1)
        d += f" C{c1x},{c1y} {c2x},{c2y} {p2[0]},{p2[1]}"
    return d


def _build_trend_inner():
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            pts = json.load(f).get("points", [])
    except Exception:
        pts = []
    kst_now = datetime.now(timezone(timedelta(hours=9)))
    cutoff = (kst_now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    # 항목 형태를 엄격히 검증 — dict 아님·t 문자열 아님·best 숫자 아님(bool 포함)은 제외
    pts = [p for p in pts
           if isinstance(p, dict)
           and isinstance(p.get("t"), str)
           and isinstance(p.get("best"), (int, float))
           and not isinstance(p.get("best"), bool)
           and p["t"] >= cutoff]
    if len(pts) < 2:
        return TREND_EMPTY

    # 표시용 보정: 단일 포인트 수집 결측 스파이크는 3점 중앙값으로 제거 (원본 이력은 그대로 보존)
    best_raw = [p["best"] for p in pts]
    best_vals = _median3(best_raw)
    lo, hi = min(best_raw), max(best_raw)  # 문구 표기는 원본 기준
    avg_raw = [p.get("avg") for p in pts]
    has_avg = all(isinstance(a, (int, float)) and not isinstance(a, bool) for a in avg_raw)
    avg_vals = _median3(avg_raw) if has_avg else None

    series_all = best_vals + (avg_vals or [])
    s_lo, s_hi = min(series_all), max(series_all)
    pad = max(0.3, (s_hi - s_lo) * 0.15)
    vmin, vmax = s_lo - pad, s_hi + pad

    W, H = 280, 100
    PL, PR, PT, PB = 30, 10, 8, 6
    n = len(pts)

    def xy(i, v):
        x = round(PL + (W - PL - PR) * (i / (n - 1)), 1)
        y = round(PT + (H - PT - PB) * (1 - (v - vmin) / (vmax - vmin)), 1)
        return x, y

    # 가로 그리드 + % 눈금 (상·중·하)
    grid_parts = []
    for gv in (s_hi, (s_hi + s_lo) / 2, s_lo):
        gy = xy(0, gv)[1]
        grid_parts.append(
            f'<line x1="{PL}" y1="{gy}" x2="{W - PR}" y2="{gy}" stroke="#e7edf6"'
            f' stroke-width="1" stroke-dasharray="3 3"/>'
            f'<text x="{PL - 4}" y="{gy + 3}" font-size="8.5" fill="#a6adba"'
            f' text-anchor="end">{round(gv, 1)}%</text>')

    best_c = [xy(i, v) for i, v in enumerate(best_vals)]
    line_best = _smooth_path(best_c)
    area = line_best + f" L{best_c[-1][0]},{H - PB} L{best_c[0][0]},{H - PB} Z"
    bx, by = best_c[-1]

    avg_svg = ""
    if avg_vals:
        avg_c = [xy(i, v) for i, v in enumerate(avg_vals)]
        ax, ay = avg_c[-1]
        avg_svg = (f'<path class="t_avg" d="{_smooth_path(avg_c)}" fill="none" stroke="#9dc4f2"'
                   f' stroke-width="1.6" stroke-dasharray="4 3" stroke-linecap="round"/>'
                   f'<circle class="t_avg_dot" cx="{ax}" cy="{ay}" r="2.4" fill="#9dc4f2"/>')

    svg = (f'<svg class="trend_svg" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg"'
           f' role="img" aria-label="최근 7일 상품권 할인율 추이 (최고·평균)">'
           f'<defs><linearGradient id="trendFill" x1="0" y1="0" x2="0" y2="1">'
           f'<stop offset="0" stop-color="#097cff" stop-opacity="0.16"/>'
           f'<stop offset="1" stop-color="#097cff" stop-opacity="0"/></linearGradient></defs>'
           f'{"".join(grid_parts)}'
           f'<path class="t_area" d="{area}" fill="url(#trendFill)"/>'
           f'{avg_svg}'
           f'<path class="t_line" d="{line_best}" pathLength="100" fill="none" stroke="#097cff"'
           f' stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>'
           f'<circle class="t_halo" cx="{bx}" cy="{by}" r="7" fill="#097cff" opacity="0"/>'
           f'<circle class="t_dot" cx="{bx}" cy="{by}" r="3.4" fill="#097cff"/></svg>')
    legend = ('<div class="trend_legend"><span class="lg b">최고 할인율</span>'
              '<span class="lg a">평균 할인율</span></div>' if avg_vals else "")
    svg = legend + svg
    # 마지막 포인트가 오늘이 아닐 수도 있으므로 (이력 갱신 지연 등) 날짜를 정직하게 표기
    today = kst_now.strftime("%Y-%m-%d")
    last_t = pts[-1]["t"]
    last_label = (f"오늘 {last_t[11:]}" if last_t[:10] == today
                  else f'{last_t[5:10].replace("-", ".")} {last_t[11:]}')
    axis = (f'<div class="trend_axis"><span>{pts[0]["t"][5:10].replace("-", ".")}</span>'
            f'<span>{last_label}</span></div>')

    yday = (kst_now - timedelta(days=1)).strftime("%Y-%m-%d")
    t_vals = [p["best"] for p in pts if p["t"][:10] == today]
    y_vals = [p["best"] for p in pts if p["t"][:10] == yday]
    if t_vals and y_vals:
        diff = round(sum(t_vals) / len(t_vals) - sum(y_vals) / len(y_vals), 2)
        if diff >= 0.05:
            delta = f'<div class="trend_delta up">▲ 할인율 전일 대비 평균 +{diff}%p</div>'
        elif diff <= -0.05:
            delta = f'<div class="trend_delta down">▼ 할인율 전일 대비 평균 {diff}%p</div>'
        else:
            delta = '<div class="trend_delta">전일과 비슷한 수준입니다</div>'
    else:
        delta = f'<div class="trend_delta">7일 최고 {fmt_rate(hi)}% · 최저 {fmt_rate(lo)}%</div>'
    return svg + axis + delta


def build_hero_stats(data):
    """실측 가능한 숫자만 사용하는 통계 타일 3개 (허수 금지 — 협회 신뢰 원칙).
    모든 수치는 지금 페이지에 실제 노출되는 데이터에서 계산한다 (설정 개수 하드코딩 금지)."""
    deals = data.get("deals", [])
    n_items = sum(len(g.get("items", [])) for g in deals)
    sellers = {it.get("seller") for g in deals for it in g.get("items", []) if it.get("seller")}
    return (f'<div class="stat"><b>{len(sellers)}곳</b><span>오늘 딜 노출 판매처 · 신뢰 필터 통과</span></div>'
            f'<div class="stat"><b>{len(deals)}종 · {n_items}건</b><span>오늘의 상품권 종류 · 등록 딜</span></div>'
            f'<div class="stat"><b>24회</b><span>매일 자동 갱신 · 매시간 집계</span></div>')


def iso_modified_date(value):
    """집계 시각을 KST ISO 8601로 바꾸고, 확인할 수 없는 시각은 생략한다."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    kst = timezone(timedelta(hours=9))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=kst)
    return dt.astimezone(kst).isoformat(timespec="seconds")


def build_prerender(data):
    """deals 데이터 → 마커 이름별 정적 HTML 조각 dict."""
    naver_sellers = set()
    for g in data.get("deals", []):
        for it in g.get("items", []):
            if NAVER_STORE_RE.search(it.get("url") or ""):
                naver_sellers.add(it.get("seller"))
    ns = naver_sellers

    def sized_seller_mark(name, *, eager=False):
        mark = seller_mark(name, ns)
        loading = "" if eager else ' loading="lazy"'
        return (mark.replace('class="mall_logo"', f'class="mall_logo" width="64" height="20"{loading}', 1)
                .replace('class="platform_logo"', f'class="platform_logo" width="42" height="12"{loading}', 1))

    # 본문 상품권 아이콘과 분류 탭은 브라우저 렌더러에서도 같은 이름을 쓴다.
    brand_icons = {
        # 여백을 잘라낸 mark-*.webp 를 쓴다(작은 칸에서도 로고가 읽히게).
        "컬쳐랜드": "mark-cultureland-icon", "도서문화상품권": "mark-booknlife",
        "롯데": "mark-lotte", "현대백화점": "mark-hyundai", "신세계": "mark-shinsegae",
        "구글플레이": "mark-googleplay", "에그머니": "mark-eggmoney",
        "AK플라자": "mark-ak", "갤러리아": "mark-galleria",
        "파스쿠찌": "mark-pascucci", "배스킨라빈스": "mark-baskinrobbins",
        "파리바게뜨": "mark-parisbaguette", "PSN": "mark-playstation",
        "틴캐시": "mark-teencash", "빕스·이디야": "mark-pays",
        "올리브영": "mark-oliveyoung",
        "배달의민족": "mark-baemin", "아이파킹": "mark-iparking", "로블록스": "mark-roblox", "게임온패스": "mark-gameonpass", "이마트": "mark-emart", "커피빈": "mark-coffeebean", "스카이샵": "mark-skyshop", "대한항공": "mark-koreanair-skyshop", "뚜레쥬르": "mark-touslesjours",
    }
    # 표에 없는 종류(올리브영·외식 금액권 등)는 "life" 탭으로 간다.
    category_tabs = {
        "컬쳐랜드": "culture", "도서문화상품권": "culture", "에그머니": "culture",
        "게임온패스": "culture", "틴캐시": "culture", "PSN": "culture", "로블록스": "culture",
        "롯데": "dept", "현대백화점": "dept", "신세계": "dept", "이마트": "dept",
        "AK플라자": "dept", "갤러리아": "dept",
    }

    def brand_mark(cat, css_class, size, *, eager=False, ticker=False, decorative=False):
        icon = brand_icons.get(cat)
        legacy = TICKER_LOGO.get(cat) if ticker else None
        chip = f'<i class="brand-letter" aria-hidden="true">{esc(cat[:1])}</i>'
        image = ""
        if icon or legacy:
            webp = f"img/seo/brands/{icon}.webp" if icon else legacy
            loading = "" if eager else ' loading="lazy"'
            alt = "" if decorative else esc(cat)
            image = (f'<img width="{size}" height="{size}"{loading} src="{legacy or webp}"'
                     f' alt="{alt}" onerror="this.closest(\'.brand-media\').remove()">')
            if legacy and webp != legacy:
                image = f'<picture><source srcset="{webp}">{image}</picture>'
            image = f'<span class="brand-media">{image}</span>'
        return f'<span class="{css_class}">{image}{chip}</span>'

    def seller_label(name, *, eager=False):
        logo_label = f'<span>{esc(name)}</span>' if name in MALL_LOGO else ""
        return (f'<span class="mall-badge{seller_class(name, ns)}">'
                f'{sized_seller_mark(name, eager=eager)}{logo_label}</span>')

    parts = {}
    updated_at = esc(data.get("updated_at") or "-")
    groups = data.get("deals", [])
    all_items = [it for g in groups for it in g.get("items", [])]
    parts["updatedAt"] = updated_at
    parts["dealNote"] = (
        f'<span id="ftcStats">상품권 {len(groups)}종 · 딜 {len(all_items)}건 · '
        f'한국상품권협회 집계 {updated_at}</span>'
        f'<span id="existingDealNote">{esc(data.get("note") or "")}</span>')

    # 카테고리별 대표(최고) 딜 중 할인율 상위 3건. 동률일 때는 앞선 항목을 유지한다.
    cat_best = []
    for g in groups:
        if g.get("items"):
            best_it = max(g["items"], key=lambda d: d["rate"])
            cat_best.append((g["category"].split(" ")[0], best_it))
    cat_best.sort(key=lambda t: t[1]["rate"], reverse=True)
    rows = []
    for i, (cat, it) in enumerate(cat_best[:3]):
        face = f'<span class="sc-face">{fmt_face(it["face"])}</span>' if it.get("face") else ""
        price = f'<small>{it["price"]:,}원</small>' if it.get("price") else ""
        rows.append(
            f'<a class="sc-row" href="{esc(it["url"])}" target="_blank"'
            f' rel="nofollow sponsored noopener" title="{esc(it["title"])}">'
            f'<span class="sc-medal m{i + 1}">{i + 1}</span>'
            f'{brand_mark(cat, "sc-brand-thumb", 30, eager=True)}'
            f'<div class="sc-info"><b>{esc(cat)}{face}</b>'
            f'<div class="sc-meta">{seller_label(it["seller"], eager=True)}<small>판매가 기준</small></div></div>'
            f'<div class="sc-val"><b>{fmt_rate(it["rate"])}%↓</b>{price}</div></a>')
    parts["bestStrip"] = "".join(rows)

    # 티커는 같은 행을 한 번 더 그려 끊김 없이 이어서 표시한다.
    cards = []
    for cat, it in cat_best:
        if it.get("price"):
            sub = f'{it["price"]:,}원'
        elif it.get("face"):
            sub = fmt_face(it["face"])
        else:
            sub = esc(it["seller"])
        cards.append(
            f'<div class="t-item">{brand_mark(cat, "t-logo", 22, eager=True, ticker=True)}'
            f'<span class="t-cat">{esc(cat)}</span><span class="t-rate">{fmt_rate(it["rate"])}%↓</span>'
            f'<span class="t-price">{sub}</span><span class="t-mall">({esc(it["seller"])})</span></div>')
    ticker_items = "".join(cards)
    parts["tickerCards"] = (f'<div class="ticker-row">{ticker_items}</div>'
                            f'<div class="ticker-row" aria-hidden="true">{ticker_items}</div>')

    # 시세 트렌드 · 통계 (프리렌더 전용 — JS 는 이 구간을 다시 그리지 않음)
    parts["trendChart"] = build_trend()
    parts["heroStats"] = build_hero_stats(data)

    # 카테고리 바로가기 칩 (sticky) — 딜 그룹 id 와 1:1 대응
    parts["catChips"] = "".join(
        f'<a class="chip" href="#dealcat-{i}">'
        f'{brand_mark(g["category"].split(" ")[0], "chip-logo", 22, eager=True, decorative=True)}'
        f'{esc(g["category"].split(" ")[0])}</a>'
        for i, g in enumerate(data.get("deals", [])))

    # 마켓별 최고 할인율 요약표
    cols = data.get("summary", {}).get("columns", [])
    rows = data.get("summary", {}).get("rows", [])
    parts["summaryHead"] = ("<tr><th>판매처</th>"
                            + "".join(f"<th>{esc(c)}</th>" for c in cols) + "</tr>")
    best_per_col = []
    for ci in range(len(cols)):
        vals = [r["rates"][ci] for r in rows if r["rates"][ci] is not None]
        best_per_col.append(max(vals) if vals else None)
    body_rows = []
    for row in rows:
        tds = []
        for ci, v in enumerate(row["rates"]):
            if v is None:
                tds.append('<td class="none">-</td>')
            else:
                best = " best" if v == best_per_col[ci] else ""
                tds.append(f'<td><span class="rate{best}">{fmt_rate(v)}%</span></td>')
        body_rows.append(
            f'<tr><th><span class="seller_cell{seller_class(row["seller"], ns)}">'
            f'{sized_seller_mark(row["seller"])}</span></th>{"".join(tds)}</tr>')
    parts["summaryBody"] = "".join(body_rows)

    # 카테고리별 딜 목록. 집계 시각은 개별 판매처 표시와 분리한다.
    groups_html = []
    for gi, group in enumerate(groups):
        category = group["category"]
        cat = category.split(" ")[0]
        sorted_items = sorted(group["items"], key=lambda d: d["rate"], reverse=True)
        items_html = []
        for idx, it in enumerate(sorted_items):
            is_top = idx == 0
            best_tag = '<span class="b-chip b-top">최고 할인</span>' if is_top else ""
            price = it.get("price")
            face = it.get("face")
            price_html = f'<div class="p-now">{price:,}원</div>' if price else ""
            savings_html = f'<div class="p-save">−{face - price:,}원 절약</div>' if face and price and face > price else ""
            face_html = f'<div>액면가 {face:,}원</div>' if face else ""
            items_html.append(
                f'<a class="d-card{" is-top" if is_top else ""}" href="{esc(it["url"])}"'
                f' target="_blank" rel="nofollow sponsored noopener">'
                f'<span class="d-rank">{idx + 1}</span>{brand_mark(cat, "d-brand-thumb", 34)}'
                f'<div class="d-info"><div class="d-name">{esc(it["title"])}</div>'
                f'<div class="d-badges">{seller_label(it["seller"])}{best_tag}'
                f'<span class="d-sub">판매가 기준 · 협회 집계 {updated_at}</span></div></div>'
                f'<span class="rate-pill">{fmt_rate(it["rate"])}%</span>'
                f'<div class="d-price-box">{price_html}{savings_html}{face_html}</div>'
                f'<span class="d-move-btn">딜 보러가기 {CHEVRON_SVG}</span></a>')
        intro = CATEGORY_INTRO.get(category)
        intro_html = f'<p class="cat-desc">{esc(intro)}</p>' if intro else ""
        groups_html.append(
            f'<div class="cat-block" id="dealcat-{gi}" data-category="{esc(category)}"'
            f' data-deal-tab="{category_tabs.get(cat, "life")}">'
            f'<div class="cat-title-row">{brand_mark(cat, "cat-brand-box", 42)}'
            f'<h3>{esc(cat_heading(category))}</h3></div>{intro_html}'
            f'<div class="deal-list">{"".join(items_html)}</div></div>')
    parts["dealGroups"] = "".join(groups_html)

    # meta description — 카테고리별 최고 할인율을 담아 검색 스니펫 품질을 높인다
    cat_best = []
    for g in data.get("deals", []):
        if g.get("items"):
            top = max(g["items"], key=lambda d: d["rate"])
            cat_best.append((g["category"].split(" ")[0], top["rate"]))
    cat_best.sort(key=lambda t: t[1], reverse=True)
    # 종류명은 연관검색어에 쓰이는 표기 그대로 나열한다(문화상품권·백화점 상품권 등).
    # title 이 40자 남짓에서 잘리므로, 거기서 빠지는 종류를 여기서 받아 준다.
    desc = ("컬쳐랜드 문화상품권·도서문화상품권·백화점 상품권 할인 딜을 "
            "신뢰할 수 있는 판매처에서만 골라 한국상품권협회가 매시간 집계합니다.")
    if cat_best:
        frag = "·".join(f"{name} {fmt_rate(rate)}%" for name, rate in cat_best[:3])
        desc = f"오늘의 상품권 핫딜 최고 할인율: {frag}. " + desc
    parts["metaDesc"] = f'<meta name="description" content="{esc(desc)}">'

    # ItemList 구조화 데이터 — 상위 딜 10개 (제휴 URL 은 넣지 않는다)
    top10 = sorted(all_items, key=lambda d: d["rate"], reverse=True)[:10]
    ld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": "오늘의 상품권 핫딜 TOP 10",
        "numberOfItems": len(top10),
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1,
             "name": f"{it['title']} — {it['seller']} {fmt_rate(it['rate'])}% 할인"}
            for i, it in enumerate(top10)
        ],
    }
    # '<' 전체를 JSON 이스케이프(<)로 치환 — 상품명을 통한 </script> 탈출·
    # 프리렌더 마커 주입·HTML 주석 상태 오염을 한 번에 차단 (외부 입력 방어)
    # 기존 CollectionPage를 자동 블록으로 옮겨 집계 시각도 매시간 갱신한다.
    collection = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "상품권 핫딜 — 실시간 상품권 할인율 비교",
        "description": "컬쳐랜드·도서문화·롯데·현대·신세계 상품권의 실시간 할인율을 한국상품권협회가 신뢰할 수 있는 판매처만 선별해 매시간 집계합니다.",
        "url": "https://koreagiftcard.co.kr/상품권딜",
        "inLanguage": "ko",
        "isPartOf": {
            "@type": "WebSite",
            "name": "한국상품권협회",
            "url": "https://koreagiftcard.co.kr"
        },
        "publisher": {
            "@type": "Organization",
            "name": "한국상품권협회",
            "url": "https://koreagiftcard.co.kr",
            "logo": "https://koreagiftcard.co.kr/img/logo/logo.png"
        },
        "about": [
            {
                "@type": "Thing",
                "name": "컬쳐랜드 문화상품권 할인"
            },
            {
                "@type": "Thing",
                "name": "도서문화상품권 할인"
            },
            {
                "@type": "Thing",
                "name": "백화점상품권 할인"
            }
        ]
    }
    modified = iso_modified_date(data.get("updated_at"))
    if modified:
        collection["dateModified"] = modified
    graph = {"@context": "https://schema.org", "@graph": [collection, ld]}
    ld_json = json.dumps(graph, ensure_ascii=False).replace("<", "\\u003c")
    parts["jsonld"] = f'<script type="application/ld+json">{ld_json}</script>'

    return parts


def apply_prerender(data):
    """상품권딜.html 의 <!--PR:이름--> ... <!--/PR:이름--> 구간을 실제 딜 HTML로 치환."""
    with open(DEAL_PAGE, encoding="utf-8", newline="") as f:
        html = f.read()
    parts = build_prerender(data)
    for name, content in parts.items():
        pattern = re.compile(
            r"(<!--PR:%s-->).*?(<!--/PR:%s-->)" % (re.escape(name), re.escape(name)), re.S)
        html, n = pattern.subn(lambda m, c=content: m.group(1) + c + m.group(2), html)
        if n != 1:
            # 마커가 지워지면 프리렌더가 화석화되므로 조용히 넘어가지 않고 실패시킨다
            print(f"[오류] 프리렌더 마커 'PR:{name}' 치환 실패(발견 {n}곳) — 상품권딜.html 의 마커를 확인하세요.")
            sys.exit(1)
    with open(DEAL_PAGE, "w", encoding="utf-8", newline="") as f:
        f.write(html)
    print(f"[완료] 상품권딜.html 프리렌더 갱신 ({len(parts)}개 구간)")


def deals_content_changed(prev_data, deals):
    """딜 목록(판매처·상품·가격·할인율·링크)이 직전 deals.json 과 다르면 True.
    구글은 sitemap lastmod 를 실제 내용이 바뀐 때만 갱신하라고 권고한다 — 수집 시각만
    바뀐 실행에서 날짜를 올리면 lastmod 신뢰도가 떨어진다."""
    return (prev_data or {}).get("deals") != json.loads(json.dumps(deals, ensure_ascii=False))


def update_sitemap_lastmod():
    """sitemap.xml 의 /상품권딜 lastmod 를 KST 오늘 날짜로. 날짜가 바뀐 첫 실행에서만
    실제로 변경되므로 하루 1회만 커밋 diff 가 생긴다. 변경 시 True 반환."""
    today = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")
    try:
        with open(SITEMAP_PATH, encoding="utf-8", newline="") as f:
            xml = f.read()
    except OSError as e:
        print(f"::warning::sitemap.xml 읽기 실패: {e}")
        return False
    pattern = re.compile(
        r"(<loc>https://koreagiftcard\.co\.kr/%EC%83%81%ED%92%88%EA%B6%8C%EB%94%9C</loc>\s*"
        r"<lastmod>)([^<]*)(</lastmod>)")
    m = pattern.search(xml)
    if not m:
        # ::warning:: — GitHub Actions 실행 요약에 노란 경고로 표시되어 묻히지 않게
        print("::warning::sitemap.xml 에서 상품권딜 항목을 찾지 못했습니다 — lastmod 갱신 생략")
        return False
    if m.group(2) == today:
        return False
    xml = pattern.sub(lambda mm: mm.group(1) + today + mm.group(3), xml, count=1)
    with open(SITEMAP_PATH, "w", encoding="utf-8", newline="") as f:
        f.write(xml)
    print(f"[완료] sitemap.xml 상품권딜 lastmod → {today}")
    return True


def ping_indexnow():
    """네이버·Bing 에 페이지 갱신을 통지 (IndexNow). GitHub Actions 에서만 실행되며
    실패해도 수집을 막지 않는다. 로컬 테스트에서는 아무것도 하지 않음."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    ping = ("https://api.indexnow.org/indexnow?url="
            + urllib.parse.quote(PAGE_URL, safe="") + "&key=" + INDEXNOW_KEY)
    try:
        with urllib.request.urlopen(ping, timeout=10) as r:
            print(f"[완료] IndexNow 핑 전송 (HTTP {r.status})")
    except Exception as e:
        print(f"[경고] IndexNow 핑 실패: {e}")


def update_deal_alerts(deals, prev_data):
    """카테고리 최고 할인율이 직전 수집보다 오르며 ALERT_MIN_RATE 이상이 되면
    html/deal_alerts.json 에 알림을 쌓고 deals_rss.xml 을 재생성한다.
    반환: 이번 실행에서 새로 생긴 알림 수 (collect_health.new_alerts 로 노출 →
    워크플로가 이 값을 보고 GitHub 이슈 알림을 만든다)."""
    prev_best = {}
    for g in (prev_data.get("deals") or []):
        items = g.get("items") or []
        if items:
            prev_best[g.get("category")] = max((i.get("rate") or 0) for i in items)

    kst = timezone(timedelta(hours=9))
    now = datetime.now(kst)
    try:
        with open(ALERTS_PATH, encoding="utf-8") as f:
            alerts = json.load(f).get("alerts") or []
    except Exception:
        alerts = []

    new = []
    for g in deals:
        items = g.get("items") or []
        if not items:
            continue
        best = max(items, key=lambda i: i.get("rate") or 0)
        rate = best.get("rate") or 0
        if rate < ALERT_MIN_RATE or rate <= prev_best.get(g["category"], 0):
            continue
        new.append({
            "ts": now.strftime("%Y-%m-%d %H:%M"),
            "category": g["category"],
            "seller": best.get("seller"),
            "title": best.get("title"),
            "rate": rate,
            "price": best.get("price"),
            "face": best.get("face"),
            "url": best.get("url"),
        })

    alerts = new + alerts
    cutoff = (now - timedelta(days=ALERT_KEEP_DAYS)).strftime("%Y-%m-%d")
    alerts = [a for a in alerts if (a.get("ts") or "")[:10] >= cutoff]
    with open(ALERTS_PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"alerts": alerts}, f, ensure_ascii=False, indent=1)

    build_deals_rss(alerts, now)
    for a in new:
        print(f"       [알림] {a['category']} 최고 {a['rate']}% ({a['seller']}) — 고할인 복귀")
    return len(new)


def _rfc822_kst(ts):
    """'YYYY-MM-DD HH:MM' → RFC822 (+0900). RSS pubDate 용 (locale 비의존)."""
    dt = datetime.strptime(ts, "%Y-%m-%d %H:%M")
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return (f"{days[dt.weekday()]}, {dt.day:02d} {months[dt.month - 1]} {dt.year} "
            f"{dt.hour:02d}:{dt.minute:02d}:00 +0900")


def build_deals_rss(alerts, now):
    """알림 이력으로 구독용 RSS 피드를 만든다 (최신 30건).
    guid 는 ts+카테고리 고정 — 매시간 재생성돼도 리더에 중복 아이템이 생기지 않는다."""
    items_xml = []
    for a in alerts[:30]:
        price = f" — {a['price']:,}원" if a.get("price") else ""
        title = esc(f"[핫딜] {a['category']} 최고 {a['rate']}% ({a['seller']}){price}")
        desc = esc(f"{a.get('title') or a['category']} / 할인율 {a['rate']}%로 복귀했습니다. "
                   "현재 가격과 전체 목록은 상품권 핫딜 페이지에서 확인하세요.")
        guid = esc(f"{PAGE_URL}#alert-{a['ts'].replace(' ', 'T')}-{a['category']}")
        items_xml.append(
            "    <item>\n"
            f"      <title>{title}</title>\n"
            f"      <link>{esc(PAGE_URL)}</link>\n"
            f"      <description>{desc}</description>\n"
            f"      <pubDate>{_rfc822_kst(a['ts'])}</pubDate>\n"
            f"      <guid isPermaLink=\"false\">{guid}</guid>\n"
            "    </item>\n")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        "    <title>한국상품권협회 상품권 핫딜 알림</title>\n"
        f"    <link>{esc(PAGE_URL)}</link>\n"
        "    <description>컬쳐랜드·도서문화·백화점상품권 고할인 딜이 복귀하면 알려드립니다 (매시간 자동 감지)</description>\n"
        "    <language>ko</language>\n"
        f"    <lastBuildDate>{_rfc822_kst(now.strftime('%Y-%m-%d %H:%M'))}</lastBuildDate>\n"
        '    <atom:link href="https://koreagiftcard.co.kr/deals_rss.xml" rel="self" type="application/rss+xml"/>\n'
        + "".join(items_xml) +
        "  </channel>\n"
        "</rss>\n")
    with open(DEALS_RSS_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml)


def main():
    # 네이버 쇼핑 검색이 폐지된 뒤로는 키가 없어도 11번가 실시간 조회 + 수동 딜로
    # 정상 동작한다. 검색을 다시 켤 때만 키를 필수로 요구한다.
    if NAVER_SHOP_SEARCH_ENABLED and (not CLIENT_ID or not CLIENT_SECRET):
        print("[오류] 환경변수 NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 가 설정되지 않았습니다.")
        print("       PowerShell에서:")
        print('       $env:NAVER_CLIENT_ID="..."; $env:NAVER_CLIENT_SECRET="..."')
        sys.exit(1)

    deals = []
    # (seller, category_key) -> 최고 할인율  (요약표용)
    matrix = {}
    sellers_seen = {}
    auto_items = 0  # 네이버 API 자동수집으로 필터를 통과한 딜 수 (현재 API 폐지로 항상 0)
    live_cache = load_live_cache()
    manual_by_cat, live_items, live_cached, manual_expiry = load_manual_deals(live_cache)

    for cat in CATEGORIES:
        # 수동 등록 딜 먼저 반영 (자동수집이 놓친 특가)
        collected = list(manual_by_cat.pop(cat["name"], []))
        for item in cat["items"] if NAVER_SHOP_SEARCH_ENABLED else []:
            try:
                found = best_deals_for(
                    item["q"], item["face"], cat.get("include", []),
                    cat.get("deny", []), cat.get("must", []))
                auto_items += len(found)
                collected.extend(found)
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    print("[오류] 인증 실패(401). Client ID/Secret 을 확인하세요.")
                    sys.exit(1)
                # 응답 본문에 네이버 errorCode 가 들어 있다 — 원인 판별에 필수이므로 함께 남긴다
                try:
                    detail = e.read().decode("utf-8", "replace")[:200].replace("\n", " ")
                except Exception:
                    detail = "(본문 읽기 실패)"
                print(f"[경고] '{item['q']}' 검색 실패: HTTP {e.code} {detail}")
            except Exception as e:
                print(f"[경고] '{item['q']}' 검색 중 오류: {e}")
            time.sleep(0.1)  # API 예의상 약간의 간격

        # 중복 제거(같은 판매처+상품명) 후 할인율 높은 순 정렬, 상위 6개만 노출
        seen = set()
        deduped = []
        for d in sorted(collected, key=lambda d: d["rate"], reverse=True):
            sig = (d["seller"], d["title"])
            if sig in seen:
                continue
            seen.add(sig)
            deduped.append(d)
        collected = deduped
        top = collected[:6]
        if top:
            # price·face 는 값이 있는 딜에만 포함 (실구매가·절약액 표시용)
            deals.append({"category": cat["name"], "items": [
                {k: v for k, v in {
                    "seller": d["seller"], "rate": d["rate"], "title": d["title"],
                    "url": d["url"], "price": d.get("price"), "face": d.get("face"),
                }.items() if v is not None}
                for d in top
            ]})

        # 요약표: 판매처×종류별 최고 할인율
        for d in collected:
            k = (d["seller"], cat["key"])
            if d["rate"] > matrix.get(k, -1):
                matrix[k] = d["rate"]
            sellers_seen[d["seller"]] = sellers_seen.get(d["seller"], 0) + 1

    # CATEGORIES 에 없는 수동 카테고리도 그대로 노출
    for cat_name, items in manual_by_cat.items():
        items.sort(key=lambda d: d["rate"], reverse=True)
        deals.append({"category": cat_name, "items": [
            {k: v for k, v in {
                "seller": d["seller"], "rate": d["rate"], "title": d["title"],
                "url": d["url"], "price": d.get("price"), "face": d.get("face"),
            }.items() if v is not None}
            for d in items
        ]})

    # 수집이 통째로 실패한 경우 빈 페이지를 배포하지 않도록 아무 파일도 쓰지 않고
    # exit 1 해 기존 deals.json·프리렌더를 보존한다 (조용한 실패 방지).
    # 워크플로는 이 스텝을 continue-on-error 로 두어 시세 수집·커밋은 계속 진행하고,
    # 마지막 "딜 수집 실패 처리" 스텝에서 실행을 실패로 표시한 뒤 이슈로 알린다.
    # 실제 사례(2026-11-02~11-16): 11번가가 러너 IP에 502/503 + 수동딜 일괄 만료.
    total_items = sum(len(g["items"]) for g in deals)
    if total_items < 3:
        print(f"::error::수집된 딜이 {total_items}건뿐입니다(11번가 실시간 {live_items}건) — "
              "11번가 조회 오류·manual_deals.json checked 만료 여부를 점검하세요. "
              "기존 deals.json·프리렌더를 보존하고 종료합니다.")
        sys.exit(1)

    columns = [c["key"] for c in CATEGORIES]
    # 매물이 많은 상위 6개 판매처만 요약표 행으로
    top_sellers = [s for s, _ in sorted(sellers_seen.items(), key=lambda x: x[1], reverse=True)[:6]]
    rows = []
    for s in top_sellers:
        rows.append({
            "seller": s,
            "rates": [matrix.get((s, col)) for col in columns],
        })

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "html", "deals.json")

    # 자동 갱신 전멸 감시 — 수동딜만으로 위 가드(3건)를 통과하면 자동 경로가 죽어도
    # 워크플로가 계속 성공해 장애가 묻힌다(2026-07-31~08-11 실제 사건).
    # 네이버 쇼핑 검색이 폐지된 지금은 11번가 실시간 조회가 유일한 자동 경로이므로,
    # 감시 대상을 "네이버 수집 0건"에서 "11번가 실시간 조회 0건"으로 옮긴다.
    # (네이버 기준으로 두면 복구 불가능한 원인으로 매일 알림이 울려 소음만 된다.)
    prev_data = {}
    try:
        with open(out_path, encoding="utf-8") as f:
            prev_data = json.load(f)
    except Exception:
        pass
    prev_streak = int(prev_data.get("collect_health", {}).get("live_zero_streak", 0) or 0)
    live_zero_streak = prev_streak + 1 if live_items == 0 else 0

    # 고할인 복귀 감지 — deals.json 을 덮어쓰기 전의 직전 상태와 비교한다
    new_alerts = update_deal_alerts(deals, prev_data)
    if live_items == 0:
        print(f"::warning::11번가 실시간 조회 0건 (연속 {live_zero_streak}회) — 자동으로 검증되는 딜이 "
              "하나도 없습니다. 11번가 페이지 구조 변경·등록 상품 전량 품절 여부를 점검하세요.")

    kst = timezone(timedelta(hours=9))
    result = {
        "updated_at": datetime.now(kst).strftime("%Y-%m-%d %H:%M"),
        "note": "본 페이지는 대형 오픈마켓·공식 스토어 등 신뢰할 수 있는 판매처의 가격만 선별해 자동 계산합니다. 일부 링크는 제휴마케팅이 포함된 광고로 커미션을 지급받을 수 있으며, 실제 구매 조건은 판매처에서 확인해 주세요.",
        "collect_health": {
            # live_* : 11번가 실시간 조회(현재 유일한 자동 갱신 경로) 감시 지표
            "live_items": live_items,
            "live_zero_streak": live_zero_streak,
            # 네이버 쇼핑 검색은 2026-07-31 폐지(SE05) — 되살아나기 전까지 항상 0
            "auto_items": auto_items,
            "naver_shop_api": "disabled" if not NAVER_SHOP_SEARCH_ENABLED else "enabled",
            # 이번 실행에서 새로 감지된 고할인 복귀 수 — 워크플로가 이슈 알림에 사용
            "new_alerts": new_alerts,
            # 11번가 조회 오류로 직전 성공값(LIVE_CACHE_TTL_HOURS 이내)을 대신 쓴 딜 수
            "live_cached": live_cached,
            # 수동딜(지마켓·옥션 등) 만료 현황 — 워크플로가 만료 예고 이슈를 열고 닫는 데 사용.
            # 실행 로그 경고만으로는 아무도 보지 않아 2026-11-02 일괄 만료를 놓쳤다.
            "manual_expiring": manual_expiry["expiring"][:20],
            "manual_expired": manual_expiry["expired"],
        },
        "summary": {"columns": columns, "rows": rows},
        "deals": deals,
    }

    # newline="\n" — 윈도우 로컬 실행과 리눅스 Actions 실행이 교차해도 개행 차이 diff 가 없게
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    # 11번가 직전 성공값 캐시 — 워크플로 커밋 대상(collect-deals.yml·add-deal.yml)에 포함돼 있다
    save_live_cache(live_cache)

    # 시세 이력 기록 + 프리렌더(SEO) + 사이트맵 갱신 + 색인 통지
    append_history(result)
    apply_prerender(result)
    # lastmod·IndexNow 는 딜 내용이 실제로 바뀐 실행에서만 (날짜만 올리는 갱신은 하지 않는다)
    if deals_content_changed(prev_data, deals):
        if update_sitemap_lastmod():
            ping_indexnow()
    else:
        print("[유지] 딜 내용 변동 없음 — sitemap lastmod 갱신 생략")

    # 콘솔 요약 출력
    print(f"[완료] {out_path} 생성")
    print(f"       업데이트: {result['updated_at']}")
    print(f"       카테고리 {len(deals)}개 / 요약표 판매처 {len(rows)}개 / "
          f"11번가 실시간 {live_items}건 / 네이버 자동수집 {auto_items}건"
          f"{' (API 폐지로 비활성)' if not NAVER_SHOP_SEARCH_ENABLED else ''}")
    for g in deals:
        if g["items"]:
            b = g["items"][0]
            print(f"       - {g['category']}: 최고 {b['rate']}% ({b['seller']})")
    if not deals:
        print("       ※ 조건에 맞는 매물이 없습니다. 검색어/액면가 범위를 조정해야 할 수 있어요.")


if __name__ == "__main__":
    if "--render-only" in sys.argv:
        # API 수집 없이 기존 html/deals.json 으로 프리렌더만 다시 실행 (로컬 점검용)
        with open(os.path.join(BASE_DIR, "html", "deals.json"), encoding="utf-8") as f:
            apply_prerender(json.load(f))
        # 딜 내용이 바뀌지 않으므로 sitemap lastmod 는 건드리지 않는다
    else:
        main()
