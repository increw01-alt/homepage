# -*- coding: utf-8 -*-
"""백화점 상품권 거래소 시세를 수집해 html/rates.json 과 프리렌더를 만든다.

핫딜 수집(collect_deals.py)과 완전히 분리돼 있다 — 한쪽이 깨져도
다른 쪽은 그대로 나가야 하기 때문이다.

사용법:
    python collect_rates.py               수집 → rates.json → 프리렌더
    python collect_rates.py --render-only  기존 rates.json 으로 프리렌더만

수집 원칙 (상품권시세-설계.md 10절):
  - 각 업체가 자기 홈페이지에 공시한 값만 직접 읽는다
  - 비교 사이트(시세고 등)는 절대 읽지 않는다 — 남의 DB 복제이므로
  - 업체당 1회 요청, 순차, 간격 1초, 재시도 없음
  - 검증을 통과하지 못한 값은 빈 칸으로 둔다 (추정값 금지)
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import rate_parsers as rp

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = os.path.join(BASE_DIR, "html", "rates.json")
RATE_PAGE = os.path.join(BASE_DIR, "html", "상품권시세.html")
SITEMAP_PATH = os.path.join(BASE_DIR, "html", "sitemap.xml")
FACE = rp.FACE

# HTTP 헤더는 latin-1 로만 인코딩되므로 한글을 넣으면 안 된다
# (넣으면 요청 단계에서 UnicodeEncodeError 로 전 업체 수집이 실패한다).
# 누가 수집하는지는 URL 로 밝힌다.
UA = ("Mozilla/5.0 (compatible; KoreaGiftcardBot/1.0; "
      "+https://koreagiftcard.co.kr)")

# 수집 대상. 미래상품권(meee.co.kr)은 SSL 인증서 만료로 제외 — 인증서 검증을
# 끄는 대신 빼 두었다. 갱신되면 {"key":"meee", ...} 로 다시 넣을 것.
SHOPS = [
    {"key": "worldticket", "name": "월드티켓상품권", "area": "명동",
     "url": "https://www.myeongdongworldticket.co.kr/", "encoding": "utf-8"},
    {"key": "xegift", "name": "엑스이상품권", "area": "명동",
     "url": "http://xegift.co.kr/html/sub0101.php", "encoding": "utf-8"},
    {"key": "choigo", "name": "최고상품권", "area": "명동",
     "url": "https://www.choigoticket.com/html/sub0101.php", "encoding": "utf-8"},
    # https 는 인증서가 만료돼 검증에 실패한다. 인증서 검증을 끄는 대신 http 로 읽는다
    # (읽는 값이 공개 시세뿐이고, 4중 검증을 통과해야 채택되므로 위험이 제한적이다).
    {"key": "meee", "name": "미래상품권", "area": "명동",
     "url": "http://meee.co.kr/", "encoding": "utf-8"},
    {"key": "centralgift", "name": "중앙상품권", "area": "명동",
     "url": "https://centralgift.imweb.me/", "encoding": "utf-8"},
    {"key": "citypay", "name": "시티페이", "area": "명동",
     "url": "https://city-pay.co.kr/", "encoding": "utf-8"},
    {"key": "sgbaekhwajeom", "name": "상품권백화점", "area": "명동",
     "url": "http://www.xn--zf0bt1zcnd5pj69p6qc.com/", "encoding": "utf-8"},
    {"key": "gogo", "name": "고고상품권", "area": "명동",
     "url": "https://xn--299aa03ct82dtjik1sz2c.com/", "encoding": "utf-8"},
]

# ── 제외된 업체 (파서는 rate_parsers.py 에 그대로 남아 있다) ──────────
# 아래 3곳은 로컬(국내 IP)에서는 정상 수집되지만 GitHub Actions 의 해외
# 데이터센터 IP 로는 차단된다. 2026-08-12 확인 — 정상 응답이 27~82KB 인데
# 765~1,600자짜리 본문에 title 도 브랜드 언급도 없는 페이지가 돌아온다.
#   mingren   명인상품권  https://www.mingren.co.kr/
#   wooticket 우천상품권  http://www.wooticket.com/            (EUC-KR)
#   woorist   우리에스티  https://woorist.co.kr/happyshop/show_pricelist_woori.php (EUC-KR)
# 프록시로 우회하지 않는다 — 상대가 막은 것을 뚫는 것은 수집 원칙에 어긋난다.
# 국내에서 도는 수집기를 따로 두게 되면 그때 다시 넣을 것.
#
# 미래상품권(meee.co.kr)은 SSL 인증서 만료로 제외. 갱신되면 다시 넣는다.
# 고고상품권은 간헐적으로 403 이 나지만 성공률이 높아 유지한다(실패해도 격리됨).

BRANDS = ["신세계", "롯데", "현대", "갤러리아", "AK"]

NOTE = ("한국상품권협회가 공시 가격을 모아 검증한 참고 정보이며, 실제 거래 가격은 "
        "수량·권종·상품권 상태에 따라 다를 수 있습니다. "
        "거래 전에 조건을 꼭 확인하시기 바랍니다.")


# ─────────────────────────────────────────────────────────────
# 수집
# ─────────────────────────────────────────────────────────────

def fetch(url, encoding="utf-8"):
    """페이지 1회 조회. 실패하면 예외를 그대로 올린다(재시도 없음)."""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "ko-KR,ko;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
    return raw.decode(encoding, "replace")


def collect():
    """업체별 수집. 실패한 업체는 건너뛰고 나머지는 그대로 반환한다."""
    shops, ok = [], 0
    for s in SHOPS:
        try:
            html = fetch(s["url"], s["encoding"])
            rows = [r for r in rp.PARSERS[s["key"]](html) if rp.validate_row(r, FACE)]
            if rows:
                shops.append({"name": s["name"], "url": s["url"],
                              "area": s["area"], "rows": rows})
                ok += 1
                print(f"[수집] {s['name']}: {len(rows)}건 "
                      f"({', '.join(r['brand'] for r in rows)})")
            else:
                # 0건일 때 "구조가 바뀐 것"과 "차단 페이지를 받은 것"을 구분해야
                # 대응이 갈린다. 응답의 지문을 함께 남긴다.
                # (로컬에서는 되는데 Actions 에서만 0건이면 IP·지역 기반 차단을 의심)
                title = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
                title = re.sub(r"\s+", " ", title.group(1)).strip()[:40] if title else "(없음)"
                hits = sum(html.count(b) for b in BRANDS)
                print(f"::warning::[시세] {s['name']}: 유효한 행 0건 — "
                      f"응답 {len(html):,}자 / title \"{title}\" / 브랜드 언급 {hits}회. "
                      "브랜드 언급이 0회면 차단·리다이렉트, 있으면 구조 변경이다.")
        except Exception as e:
            print(f"::warning::[시세] {s['name']} 수집 실패: {type(e).__name__}: {e}")
        time.sleep(1.0)  # 상대 서버 예의
    return shops, {"shops_ok": ok, "shops_total": len(SHOPS)}


HISTORY_PATH = os.path.join(BASE_DIR, "html", "rates_market_history.json")
HISTORY_DAYS = 14

# 일별 시세 이력 — 하루 1점(그날 마지막 수집값)씩 무기한 보관한다.
# 시간별 이력(위, 14일)과 달리 장기 추이 차트의 원천이 된다. 용량은 1년에 수십 KB 수준.
DAILY_HISTORY_PATH = os.path.join(BASE_DIR, "html", "rates_daily_history.json")
DAILY_CHART_DAYS = 30                       # 추이 차트에 보여줄 기간
DAILY_CHART_BRANDS = ["신세계", "롯데", "현대"]  # 선 3개까지가 읽기 한계
DAILY_CHART_COLORS = {"신세계": "#1f4fa3", "롯데": "#c0392b", "현대": "#2e8b57"}

# 일별 이력 CSV — 화면의 'CSV 내려받기' 링크와 Dataset JSON-LD distribution 이 가리킨다.
CSV_PATH = os.path.join(BASE_DIR, "html", "rates_daily_history.csv")
CSV_URL = "https://koreagiftcard.co.kr/rates_daily_history.csv"


def append_history(result):
    """브랜드별 최저 살때를 시각별로 기록한다(직전 대비 방향 계산용, 14일 보관).

    이력 기록이 실패해도 수집 자체를 막지 않는다.
    파일이 있는데 못 읽으면 덮어쓰지 않는다 — 조용한 이력 소실 방지.
    """
    try:
        point = {"t": result["updated_at"]}
        for s in result.get("summary", []):
            if s.get("bestBuy"):
                point[s["brand"]] = s["bestBuy"]["price"]
        if len(point) <= 1:
            return

        if os.path.exists(HISTORY_PATH):
            try:
                with open(HISTORY_PATH, encoding="utf-8") as f:
                    hist = json.load(f).get("points", [])
            except Exception as e:
                print(f"::warning::rates_market_history.json 파싱 실패({e}) — 이번 기록 생략")
                return
        else:
            hist = []

        if hist and hist[-1].get("t") == point["t"]:
            return
        hist.append(point)

        cutoff = (datetime.now(timezone(timedelta(hours=9)))
                  - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%d %H:%M")
        hist = [p for p in hist if isinstance(p, dict) and p.get("t", "") >= cutoff]

        with open(HISTORY_PATH, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"points": hist}, f, ensure_ascii=False, indent=1)
        print(f"[완료] 시세 이력 {len(hist)}점 기록")
    except Exception as e:
        print(f"::warning::시세 이력 기록 실패: {e}")


def update_daily_history(result):
    """브랜드별 살때 최저·팔때 최고를 하루 1점으로 기록한다 (무기한 보관).

    - 같은 날짜는 덮어쓴다 — 그날 마지막 수집값이 남는다.
    - 파일이 없으면 시간별 이력(rates_market_history.json)에서 날짜별 마지막
      살때값을 가져와 백필한다 (팔때는 시간별 이력에 없어 백필 불가).
    - 실패해도 수집을 막지 않고, 있는 파일을 못 읽으면 덮어쓰지 않는다.
    """
    try:
        today = result["updated_at"][:10]
        entry = {"d": today}
        for s in result.get("summary", []):
            v = {}
            if s.get("bestBuy"):
                v["buy"] = s["bestBuy"]["price"]
            if s.get("bestSell"):
                v["sell"] = s["bestSell"]["price"]
            if v:
                entry[s["brand"]] = v
        if len(entry) <= 1:
            return

        days = None
        if os.path.exists(DAILY_HISTORY_PATH):
            try:
                with open(DAILY_HISTORY_PATH, encoding="utf-8") as f:
                    days = json.load(f).get("days", [])
            except Exception as e:
                print(f"::warning::rates_daily_history.json 파싱 실패({e}) — 이번 기록 생략")
                return
        if days is None:
            # 첫 생성 — 시간별 이력에서 날짜별 마지막 살때값 백필
            days = []
            try:
                with open(HISTORY_PATH, encoding="utf-8") as f:
                    by_date = {}
                    for p in json.load(f).get("points", []):
                        d = (p.get("t") or "")[:10]
                        if d:
                            by_date[d] = p  # 뒤에 오는(늦은) 점이 남는다
                for d in sorted(by_date):
                    e = {"d": d}
                    for b, price in by_date[d].items():
                        if b != "t":
                            e[b] = {"buy": price}
                    days.append(e)
                print(f"[완료] 일별 시세 이력 백필 {len(days)}일 (시간별 이력 기반)")
            except Exception:
                pass

        days = [e for e in days if e.get("d") != today]
        days.append(entry)
        days.sort(key=lambda e: e.get("d", ""))
        with open(DAILY_HISTORY_PATH, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"days": days}, f, ensure_ascii=False, indent=1)
        print(f"[완료] 일별 시세 이력 {len(days)}일 기록")
    except Exception as e:
        print(f"::warning::일별 시세 이력 기록 실패: {e}")


def _smooth_path(pts):
    """점 목록을 단조 3차 곡선(Fritsch–Carlson) SVG 경로로 바꾼다.

    값이 실제보다 튀어 오르거나 내려가는 '오버슈트'가 없어 시세 그래프에 맞다.
    """
    n = len(pts)
    if n < 3:
        return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    dx = [xs[i + 1] - xs[i] or 1e-6 for i in range(n - 1)]
    m = [(ys[i + 1] - ys[i]) / dx[i] for i in range(n - 1)]
    t = [m[0]] + [0.0 if m[i - 1] * m[i] <= 0 else (m[i - 1] + m[i]) / 2
                  for i in range(1, n - 1)] + [m[-1]]
    for i in range(n - 1):
        if m[i] == 0:
            t[i] = t[i + 1] = 0.0
            continue
        a, b = t[i] / m[i], t[i + 1] / m[i]
        s = a * a + b * b
        if s > 9:
            k = 3 / s ** 0.5
            t[i], t[i + 1] = k * a * m[i], k * b * m[i]
    d = [f"M{xs[0]:.1f} {ys[0]:.1f}"]
    for i in range(n - 1):
        h = dx[i] / 3
        d.append(f"C{xs[i] + h:.1f} {ys[i] + t[i] * h:.1f} "
                 f"{xs[i + 1] - h:.1f} {ys[i + 1] - t[i + 1] * h:.1f} "
                 f"{xs[i + 1]:.1f} {ys[i + 1]:.1f}")
    return " ".join(d)


def build_history_chart():
    """일별 이력으로 최근 30일 살때 최저가 추이 SVG 를 만든다 (서버 렌더 전용 구간).

    JS 렌더러는 이 구간을 다시 그리지 않으므로 파리티 의무가 없다. 페이지의 작은
    스크립트가 svg 의 data-chart 값으로 마우스·터치 툴팁과 등장 애니메이션만 더한다
    (스크립트가 없어도 그래프는 그대로 보인다).
    데이터가 3일 미만이면 안내 문구를 반환한다.
    """
    try:
        with open(DAILY_HISTORY_PATH, encoding="utf-8") as f:
            days = json.load(f).get("days", [])
    except Exception:
        days = []
    days = days[-DAILY_CHART_DAYS:]
    usable = [e for e in days if any(b in e for b in DAILY_CHART_BRANDS)]
    if len(usable) < 3:
        return ('<p class="hist_empty">시세 이력을 쌓는 중입니다. 며칠 뒤부터 '
                '추이 그래프가 표시됩니다.</p>')

    from datetime import date as _date
    def ord_(s):
        y, m, d = s.split("-")
        return _date(int(y), int(m), int(d)).toordinal()

    def dlabel(s):
        return f"{int(s[5:7])}/{int(s[8:10])}"

    x0, x1 = ord_(usable[0]["d"]), ord_(usable[-1]["d"])
    span = max(x1 - x0, 1)
    PL, PR_, PT, PB = 66, 18, 18, 34          # 플롯 여백
    W, H = 720, 280
    px = lambda o: PL + (o - x0) * (W - PL - PR_) / span

    vals = [e[b]["buy"] for e in usable for b in DAILY_CHART_BRANDS
            if b in e and e[b].get("buy")]
    lo, hi = min(vals), max(vals)
    # 눈금이 100원 단위로 떨어지도록 위아래를 넓힌다
    step = max(100, ((hi - lo) // 3 // 100 + 1) * 100)
    lo = (lo - step // 2) // 100 * 100
    hi = lo + step * 4
    while hi < max(vals) + step // 4:
        hi += step
    py = lambda v: PT + (hi - v) * (H - PT - PB) / (hi - lo)
    base_y = H - PB

    # 가로 눈금선·세로 금액 라벨
    grid, axis = [], []
    v = lo
    while v <= hi:
        y = py(v)
        grid.append(f'<line class="hist_grid" x1="{PL}" y1="{y:.1f}" x2="{W - PR_}" y2="{y:.1f}"/>')
        axis.append(f'<text x="{PL - 10}" y="{y + 4:.1f}" text-anchor="end" class="hist_axis">{won(int(v))}</text>')
        v += step
    # 날짜 라벨 — 처음·끝과 그 사이 3곳
    idxs = sorted({0, len(usable) - 1} | {round((len(usable) - 1) * k / 4) for k in (1, 2, 3)})
    for i in idxs:
        x = px(ord_(usable[i]["d"]))
        anchor = "start" if i == 0 else "end" if i == len(usable) - 1 else "middle"
        axis.append(f'<text x="{x:.1f}" y="{H - 10}" text-anchor="{anchor}" class="hist_axis">{dlabel(usable[i]["d"])}</text>')

    # 수집이 끊긴 날(이틀 넘게 기록 없음)은 선을 잇지 않고 '데이터 없음' 구간으로 표시한다
    gaps = []
    for a, b2 in zip(usable, usable[1:]):
        if ord_(b2["d"]) - ord_(a["d"]) > 2:
            gaps.append((ord_(a["d"]), ord_(b2["d"])))
    gap_marks = []
    for g0, g1 in gaps:
        gx0, gx1 = px(g0), px(g1)
        gap_marks.append(
            f'<rect class="hist_gapband" x="{gx0:.1f}" y="{PT}" width="{gx1 - gx0:.1f}" height="{base_y - PT}"/>'
            f'<text class="hist_gaptext" x="{(gx0 + gx1) / 2:.1f}" y="{PT + 14}" text-anchor="middle">'
            f'데이터 없음 {dlabel(_date.fromordinal(g0 + 1).isoformat())}~{dlabel(_date.fromordinal(g1 - 1).isoformat())}</text>')

    defs, areas, lines, dots, legend, series = [], [], [], [], [], []
    for k, b in enumerate(DAILY_CHART_BRANDS):
        c = DAILY_CHART_COLORS[b]
        pts = [(px(ord_(e["d"])), py(e[b]["buy"]))
               for e in usable if b in e and e[b].get("buy")]
        row = [e[b]["buy"] if b in e and e[b].get("buy") else None for e in usable]
        series.append({"n": b, "c": c, "v": row})
        if len(pts) < 2:
            continue
        # 공백 구간에서 선을 끊어 여러 조각으로 그린다
        ords = [ord_(e["d"]) for e in usable if b in e and e[b].get("buy")]
        segs, cur = [], [pts[0]]
        for i in range(1, len(pts)):
            if ords[i] - ords[i - 1] > 2:
                segs.append(cur); cur = []
            cur.append(pts[i])
        segs.append(cur)
        path = " ".join(_smooth_path(sg) for sg in segs if len(sg) >= 1)
        area_d = " ".join(f"{_smooth_path(sg)} L{sg[-1][0]:.1f} {base_y} L{sg[0][0]:.1f} {base_y} Z"
                          for sg in segs if len(sg) >= 2)
        for sa, sb in zip(segs, segs[1:]):
            lines.append(f'<line class="hist_gapline" x1="{sa[-1][0]:.1f}" y1="{sa[-1][1]:.1f}" '
                         f'x2="{sb[0][0]:.1f}" y2="{sb[0][1]:.1f}" stroke="{c}"/>')
        defs.append(f'<linearGradient id="histFill{k}" x1="0" y1="0" x2="0" y2="1">'
                    f'<stop offset="0%" stop-color="{c}" stop-opacity="0.09"/>'
                    f'<stop offset="55%" stop-color="{c}" stop-opacity="0.02"/>'
                    f'<stop offset="100%" stop-color="{c}" stop-opacity="0"/></linearGradient>')
        areas.append(f'<path class="hist_area" style="--d:{k}" d="{area_d}" fill="url(#histFill{k})"/>')
        lines.append(f'<path class="hist_line" style="--d:{k}" pathLength="1" d="{path}" fill="none" '
                     f'stroke="{c}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>')
        x, y = pts[-1]
        dots.append(f'<circle class="hist_pulse" style="--d:{k}" cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{c}"/>'
                    f'<circle class="hist_end" cx="{x:.1f}" cy="{y:.1f}" r="4.2" fill="#fff" '
                    f'stroke="{c}" stroke-width="2.6"/>')
        first = next(p for p in row if p)
        last = next(p for p in reversed(row) if p)
        diff = last - first
        mark = (f'<em class="hist_up">▲{diff:,}</em>' if diff > 0 else
                f'<em class="hist_down">▼{-diff:,}</em>' if diff < 0 else
                '<em class="hist_flat">변동 없음</em>')
        legend.append(f'<span class="hist_key"><i style="background:{c}"></i>'
                      f'{brand_logo(b)}<b>{esc(b)}</b><span class="hist_val">{won(last)}</span>{mark}</span>')

    # 공백 구간이 있으면 차트 아래에 사유 한 줄을 붙인다 (추정값 미사용 원칙 고지)
    gap_note = ""
    if gaps:
        ranges = ", ".join(
            f'{dlabel(_date.fromordinal(g0 + 1).isoformat())}~{dlabel(_date.fromordinal(g1 - 1).isoformat())}'
            for g0, g1 in gaps)
        gap_note = (f'<p class="hist_gapnote">※ {ranges} 구간은 수집 시스템 점검 등으로 '
                    f'집계가 일시 중단됐던 기간입니다. 빈 구간은 추정값으로 채우지 않고 '
                    f'그대로 비워 둡니다.</p>')

    # 30일 요약 통계 — 차트와 같은 일별 이력에서 최저·최고·중앙값을 계산한다.
    # 날짜가 박힌 문장도 함께 넣는다 (검색·AI 가 인용하는 것은 그래프가 아니라 문장이다).
    stat_cards, stat_frags = [], []
    for b in DAILY_CHART_BRANDS:
        vs = [e[b]["buy"] for e in usable if b in e and e[b].get("buy")]
        if len(vs) < 3:
            continue
        sv = sorted(vs)
        n2 = len(sv)
        med = sv[n2 // 2] if n2 % 2 else round((sv[n2 // 2 - 1] + sv[n2 // 2]) / 2)
        stat_cards.append(
            f'<div class="hist_stat"><b style="color:{DAILY_CHART_COLORS[b]}">{esc(b)}</b>'
            f'<span><i>최저</i>{won(sv[0])}</span>'
            f'<span><i>최고</i>{won(sv[-1])}</span>'
            f'<span><i>중앙값</i>{won(med)}</span></div>')
        stat_frags.append(f'{esc(b)} {won(sv[0])}~{won(sv[-1])}(중앙값 {won(med)})')
    stats_html = ""
    if stat_cards:
        stats_html = (
            f'<div class="hist_stats">{"".join(stat_cards)}</div>'
            f'<p class="hist_stats_txt">{dlabel(usable[0]["d"])}~{dlabel(usable[-1]["d"])} '
            f'집계 {len(usable)}일 기준, 백화점 상품권 10만원권 최저 살때는 '
            f'{", ".join(stat_frags)} 범위에서 움직였습니다. '
            f'한국상품권협회가 매시간 수집한 공시 가격의 하루 마지막 값으로 계산합니다.</p>')

    period = f'{dlabel(usable[0]["d"])}~{dlabel(usable[-1]["d"])} · {len(usable)}일 · 기간 대비 변동'
    data = {"x": [round(px(ord_(e["d"])), 1) for e in usable],
            "d": [dlabel(e["d"]) for e in usable],
            "y0": PT, "y1": base_y, "lo": lo, "hi": hi, "w": W, "s": series}
    return (
        f'<div class="hist_legend">{"".join(legend)}<span class="hist_period">{esc(period)}</span></div>'
        f'<div class="hist_plot">'
        f'<svg class="hist_svg" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="최근 30일 백화점 상품권 살때 최저가 추이" '
        f'data-chart="{esc(json.dumps(data, ensure_ascii=False, separators=(",", ":")))}">'
        f'<defs>{"".join(defs)}</defs>{"".join(grid)}{"".join(gap_marks)}{"".join(areas)}{"".join(lines)}'
        f'{"".join(dots)}{"".join(axis)}</svg>'
        f'<div class="hist_tip" hidden></div></div>{gap_note}{stats_html}')



def write_rates_csv():
    """일별 시세 이력 전체를 CSV 로 내보낸다 (수집 시작일부터, 브랜드별 살때·팔때).

    - 화면의 'CSV 내려받기' 링크와 Dataset JSON-LD 의 distribution 이 이 파일을 가리킨다.
    - 엑셀이 한글 헤더를 깨뜨리지 않도록 UTF-8 BOM 으로 저장한다.
    - 이력을 못 읽으면 기존 CSV 를 덮어쓰지 않는다 (조용한 소실 방지).
    """
    try:
        with open(DAILY_HISTORY_PATH, encoding="utf-8") as f:
            days = json.load(f).get("days", [])
    except Exception as e:
        print(f"::warning::CSV 생성 생략 — 일별 이력 읽기 실패: {e}")
        return False
    if not days:
        return False
    lines = ["날짜," + ",".join(f"{b} 살때,{b} 팔때" for b in BRANDS)]
    for e in days:
        row = [e.get("d", "")]
        for b in BRANDS:
            v = e.get(b) or {}
            row.append("" if v.get("buy") is None else str(v["buy"]))
            row.append("" if v.get("sell") is None else str(v["sell"]))
        lines.append(",".join(row))
    with open(CSV_PATH, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f"[완료] 일별 시세 CSV {len(days)}일 → {os.path.basename(CSV_PATH)}")
    return True


def annotate_direction(result):
    """직전 기록 대비 최저 살때의 방향을 summary[].dir 에 넣는다.

    프리렌더와 JS 렌더러가 같은 값을 쓰게 하려고 데이터에 담는다
    (JS 는 이력 파일을 읽지 않으므로, 여기서 넣지 않으면 양쪽 화살표가 달라진다).
    이력이 없으면 dir 을 넣지 않는다 — 방향을 추측하지 않는다.
    """
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            pts = json.load(f).get("points", [])
    except Exception:
        return
    if len(pts) < 2:
        return
    prev = pts[-2]
    for s in result.get("summary", []):
        p = prev.get(s["brand"])
        buy = s.get("bestBuy")
        if not buy or not isinstance(p, (int, float)):
            continue
        s["dir"] = "down" if buy["price"] < p else ("up" if buy["price"] > p else "flat")


def build_summary(shops):
    """종류별 최저 살때 / 최고 팔때."""
    out = []
    for brand in BRANDS:
        best_buy = best_sell = None
        for s in shops:
            for r in s["rows"]:
                if r["brand"] != brand:
                    continue
                if r.get("buy") is not None:
                    if best_buy is None or r["buy"] < best_buy["price"]:
                        best_buy = {"price": r["buy"], "rate": r.get("buyRate"),
                                    "shop": s["name"]}
                if r.get("sell") is not None:
                    if best_sell is None or r["sell"] > best_sell["price"]:
                        best_sell = {"price": r["sell"], "rate": r.get("sellRate"),
                                     "shop": s["name"]}
        out.append({"brand": brand, "bestBuy": best_buy, "bestSell": best_sell})
    return out


# ─────────────────────────────────────────────────────────────
# 프리렌더 — html/상품권시세.html 의 마커 구간에 정적 HTML 을 굽는다.
#   네이버 크롤러(Yeti)는 JS 를 렌더링하지 않으므로 표가 원본 HTML 에 있어야 한다.
#   아래 마크업은 상품권시세.html 의 JS 렌더러와 1:1 로 같아야 한다.
# ─────────────────────────────────────────────────────────────

def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def won(n):
    return f"{n:,}원" if isinstance(n, int) else "—"


def rate_txt(v):
    if v is None:
        return ""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return f"{s}%"


# 백화점 로고 (여백을 잘라낸 html/img/seo/brands/mark-*.webp). 인라인 JS 의 BRAND_LOGO 와 같은 값을 쓴다.
BRAND_LOGO = {"신세계": "shinsegae", "롯데": "lotte", "현대": "hyundai",
              "갤러리아": "galleria", "AK": "ak"}


def brand_logo(brand):
    """브랜드명 앞에 붙는 작은 로고. 로고가 없는 브랜드는 빈 문자열."""
    key = BRAND_LOGO.get(brand)
    if not key:
        return ""
    return (f'<span class="brand-logo"><img src="img/seo/brands/mark-{key}.webp" alt=""'
            f' width="52" height="26"></span>')


BRAND_FULL = {"신세계": "신세계 상품권", "롯데": "롯데 상품권", "현대": "현대백화점 상품권",
              "갤러리아": "갤러리아백화점 상품권", "AK": "AK플라자 상품권"}


def shop_rows(data, brand):
    """거래소별 {name, buy, sell}. 해당 상품권을 공시하지 않은 거래소는 값이 None."""
    out = []
    for sh in data.get("shops", []):
        r = next((x for x in sh["rows"] if x["brand"] == brand), {})
        out.append({"name": sh["name"], "buy": r.get("buy"), "sell": r.get("sell")})
    return out


def best_price(data, brand, side):
    s = next((x for x in data.get("summary", []) if x["brand"] == brand), {})
    v = s.get("bestBuy" if side == "buy" else "bestSell")
    return v["price"] if v else None


def median(values):
    v = sorted(values)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) // 2


def build_brand_list(data, brand="신세계"):
    """왼쪽 상품권 목록. 살 때·팔 때 값을 모두 담고 화면은 고른 쪽만 보여준다."""
    out = []
    for b in data.get("brands", []):
        n = sum(r["buy"] is not None or r["sell"] is not None for r in shop_rows(data, b))
        out.append(
            f'<button type="button" class="brand" data-brand="{esc(b)}" '
            f'aria-pressed="{"true" if b == brand else "false"}">{brand_logo(b)}'
            f'<span>{esc(b)}{"<small>1곳만 공시</small>" if n == 1 else ""}</span>'
            f'<b class="p-buy"><i class="sr">살 때 최저 </i>{won(best_price(data, b, "buy"))}</b>'
            f'<b class="p-sell"><i class="sr">팔 때 최고 </i>{won(best_price(data, b, "sell"))}</b></button>')
    return "".join(out)


def load_days():
    try:
        with open(DAILY_HISTORY_PATH, encoding="utf-8") as f:
            return json.load(f).get("days", [])
    except Exception:
        return []


def rate_stats(days, brand, side, period):
    """최근 period 일(0이면 전체)의 최저·최고와 '오늘보다 유리했던 날' 수. 기록이 없으면 None."""
    if not days:
        return None
    start = ""
    if period:
        last = datetime.strptime(days[-1]["d"], "%Y-%m-%d")
        start = (last - timedelta(days=period - 1)).strftime("%Y-%m-%d")
    vals = [e[brand][side] for e in days
            if e["d"] >= start and e.get(brand) and e[brand].get(side)]
    if not vals:
        return None
    now = vals[-1]
    return {"n": len(vals), "lo": min(vals), "hi": max(vals),
            "better": sum(v < now if side == "buy" else v > now for v in vals)}


def _half_up(numerator, denominator):
    """JS Math.round 와 같은 반올림(0 이상 정수 나눗셈)."""
    return (2 * numerator + denominator) // (2 * denominator)


def build_rate_detail(data, days, brand="신세계", side="buy", period=30):
    """고른 상품권의 최저가·가격 위치·거래소별 표. 페이지 JS 의 rateDetail() 과 같은 마크업."""
    buy = side == "buy"
    act = "살 때" if buy else "팔 때"
    label = act + (" 최저가" if buy else " 최고가")
    rows, v = shop_rows(data, brand), best_price(data, brand, side)
    face = data.get("face") or FACE
    quoted = sum(r["buy"] is not None or r["sell"] is not None for r in rows)
    out = (f'<div class="row"><div class="identity">{brand_logo(brand)}'
           f'<h2>{esc(BRAND_FULL.get(brand, brand + " 상품권"))}</h2></div>'
           f'<small>{len(rows)}곳 중 {quoted}곳 공시</small></div>')
    if v is None:
        return out + (f'<p class="note">지금은 {act} 공시 가격이 없습니다. '
                      '추정값으로 채우지 않고 비워 둡니다.</p>')
    out += (f'<div class="summary"><div><strong class="accent">{label}</strong>'
            f'<div class="money">{v:,}<em>원</em></div>'
            f'<span class="saving">{won(face - v)} {"할인" if buy else "차감"} · '
            f'{rate_txt(_half_up((face - v) * 10000, face) / 100)}</span></div>')
    s = rate_stats(days, brand, side, period)
    if s:
        pct = 50 if s["hi"] == s["lo"] else _half_up(
            max(0, min(v, s["hi"]) - s["lo"]) * 100, s["hi"] - s["lo"])
        out += (f'<div class="range"><div class="row"><b>오늘 가격의 위치</b>'
                f'<small>{f"최근 {period}일" if period else "전체 기간"} 기준</small></div>'
                f'<div class="track" aria-hidden="true"><i style="width:{pct}%"></i>'
                f'<b style="left:{pct}%"></b></div>'
                f'<div class="row"><small>최저 {won(s["lo"])}</small><small>최고 {won(s["hi"])}</small></div>'
                f'<p>{"기간 내 가격이 같습니다. " if s["lo"] == s["hi"] else ""}기록된 {s["n"]}일 중 오늘보다 '
                f'<strong>{"더 싸게 산" if buy else "더 비싸게 판"} 날 {s["better"]}일</strong></p></div>')
    out += '</div>'
    prices = [r[side] for r in rows if r[side] is not None]
    other = "sell" if buy else "buy"
    trs = []
    for r in sorted(rows, key=lambda r: (r[side] is None, (r[side] or 0) * (1 if buy else -1))):
        p = r[side]
        rank = "—" if p is None else sum(x < p if buy else x > p for x in prices) + 1
        gap = "—" if r["buy"] is None or r["sell"] is None else won(r["buy"] - r["sell"])
        best = ' class="best"' if p == v else ""
        trs.append(f'<tr{best}><td><span class="rank">{rank}</span>{esc(r["name"])}</td>'
                   f'<td>{won(p)}</td><td>{won(r[other])}</td><td>{gap}</td></tr>')
    single = "<br><strong>1곳만 공시해 거래소 간 비교가 어렵습니다.</strong>" if quoted == 1 else ""
    return out + (
        f'<section class="block"><div class="row"><h3>거래소별 가격 비교</h3>'
        f'<small class="accent">{act}{" 낮은" if buy else " 높은"} 순</small></div>'
        f'<p class="note">거래소 중앙값 <b>{won(median(prices))}</b> · 범위 {won(min(prices))} ~ {won(max(prices))}'
        f'{single}</p>'
        f'<table><thead><tr><th scope="col">거래소</th><th scope="col" class="accent">{act}</th>'
        f'<th scope="col">{"팔 때" if buy else "살 때"}</th><th scope="col">가격 차이</th></tr></thead>'
        f'<tbody>{"".join(trs)}</tbody></table>'
        '<p class="note">가격 차이는 같은 거래소의 살 때 가격과 팔 때 가격의 차이입니다. '
        '— 표시는 공시 가격이 없는 경우입니다.</p></section>')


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
    parts = {}
    # "기준"까지 한 노드에 담는다 — 텍스트를 <time> 밖에 두면 inline-flex 가
    # 공백을 줄바꿈으로 렌더해 두 줄이 된다(JS 렌더러도 같은 형태로 넣는다).
    parts["ratesUpdatedAt"] = esc(data.get("updated_at", "-")) + " 기준"
    parts["heroBoard"] = build_brand_list(data)
    parts["rateDetail"] = build_rate_detail(data, load_days())
    parts["histChart"] = build_history_chart()  # 30일 추이 (서버 렌더 전용 — JS 파리티 불필요)
    # 2026-12-31 개편으로 화면에서 뺀 구간. 표식은 남겨 두고 내용만 비운다.
    parts["ratesSummary"] = parts["heroChart"] = parts["heroChartTime"] = ""

    brands = data.get("brands", BRANDS)
    head = "".join(f"<th>{esc(b)}</th>" for b in brands)
    body = []
    for sh in data.get("shops", []):
        by = {r["brand"]: r for r in sh["rows"]}
        tds = []
        for b in brands:
            r = by.get(b)
            if not r:
                tds.append('<td class="na">—</td>')
                continue
            tds.append(
                f'<td><span class="c_buy">{won(r.get("buy"))}</span>'
                f'<span class="c_sell">{won(r.get("sell"))}</span></td>')
        body.append(
            f'<tr><th scope="row"><a href="{esc(sh["url"])}" target="_blank" '
            f'rel="nofollow noopener">{esc(sh["name"])}</a>'
            f'<span class="area">{esc(sh.get("area", ""))}</span></th>'
            f'{"".join(tds)}</tr>')
    parts["ratesMatrix"] = (
        f'<table class="rate_table"><thead><tr><th>상품권 샵</th>{head}</tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table>')

    # 비교 기준(10만원권 최저 살때)을 스니펫에도 명시한다.
    by_brand = {s["brand"]: s for s in data.get("summary", [])}
    frag = [f'{brand} {by_brand[brand]["bestBuy"]["price"]:,}원'
            for brand in ("신세계", "롯데", "현대")
            if by_brand.get(brand, {}).get("bestBuy")]
    if frag:
        desc = ("오늘의 백화점 상품권 시세(10만원권 최저 살때): " + "·".join(frag) + ". "
                "신세계·롯데·현대·갤러리아·AK 상품권의 살때·팔때 시세를 "
                "한국상품권협회가 매시간 집계하고 검증합니다.")
    else:
        desc = ("신세계·롯데·현대·갤러리아·AK 백화점 상품권의 살때·팔때 시세를 "
                "한국상품권협회가 매시간 집계하고 검증합니다.")
    parts["ratesMetaDesc"] = f'<meta name="description" content="{esc(desc)}">'

    dataset = {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": "백화점 상품권 시세",
        "description": desc,
        "url": "https://koreagiftcard.co.kr/상품권시세",
        "creator": {"@type": "Organization", "name": "한국상품권협회"},
        "isAccessibleForFree": True,
        # Search Console 'license 누락' 경고 대응 (2026-11-21 감지).
        # 출처 표기·비영리·변경 금지 — 화면의 데이터 이용 안내 문구와 일치해야 한다.
        "license": "https://creativecommons.org/licenses/by-nc-nd/4.0/",
        "variableMeasured": [
            {"@type": "PropertyValue", "name": name, "unitText": "원",
             "description": "백화점 상품권 10만원권 기준"}
            for name in ("살때 가격", "팔때 가격")
        ],
        # 화면의 'CSV 내려받기' 링크와 같은 파일 — 규칙 9(JSON-LD = 화면) 준수.
        "distribution": [{
            "@type": "DataDownload",
            "encodingFormat": "text/csv",
            "contentUrl": CSV_URL,
            "name": "백화점 상품권 일별 시세 이력 (CSV)",
        }],
    }
    modified = iso_modified_date(data.get("updated_at"))
    if modified:
        dataset["dateModified"] = modified
    parts["ratesJsonld"] = (
        '<script type="application/ld+json">'
        + json.dumps(dataset, ensure_ascii=False).replace("<", "\\u003c")
        + "</script>")
    return parts


def apply_prerender(data):
    with open(RATE_PAGE, encoding="utf-8", newline="") as f:
        html = f.read()
    for name, content in build_prerender(data).items():
        pattern = re.compile(r"(<!--PR:%s-->).*?(<!--/PR:%s-->)"
                             % (re.escape(name), re.escape(name)), re.S)
        html, n = pattern.subn(lambda m, c=content: m.group(1) + c + m.group(2), html)
        if n != 1:
            # 마커가 지워지면 프리렌더가 화석화되므로 조용히 넘어가지 않고 실패시킨다
            print(f"[오류] 프리렌더 마커 'PR:{name}' 치환 실패(발견 {n}곳) — "
                  "상품권시세.html 의 마커를 확인하세요.")
            sys.exit(1)
    with open(RATE_PAGE, "w", encoding="utf-8", newline="") as f:
        f.write(html)
    print(f"[완료] 상품권시세.html 프리렌더 갱신")


def update_sitemap_lastmod():
    """sitemap.xml 의 /상품권시세 lastmod 를 KST 오늘 날짜로. 날짜가 바뀐 첫 실행에서만
    실제로 변경되므로 하루 1회만 커밋 diff 가 생긴다. 변경 시 True 반환."""
    today = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")
    try:
        with open(SITEMAP_PATH, encoding="utf-8", newline="") as f:
            xml = f.read()
    except OSError as e:
        print(f"::warning::sitemap.xml 읽기 실패: {e}")
        return False
    pattern = re.compile(
        r"(<loc>https://koreagiftcard\.co\.kr/%EC%83%81%ED%92%88%EA%B6%8C%EC%8B%9C%EC%84%B8</loc>\s*"
        r"<lastmod>)([^<]*)(</lastmod>)")
    m = pattern.search(xml)
    if not m:
        # ::warning:: — GitHub Actions 실행 요약에 노란 경고로 표시되어 묻히지 않게
        print("::warning::sitemap.xml 에서 상품권시세 항목을 찾지 못했습니다 — lastmod 갱신 생략")
        return False
    if m.group(2) == today:
        return False
    xml = pattern.sub(lambda mm: mm.group(1) + today + mm.group(3), xml, count=1)
    with open(SITEMAP_PATH, "w", encoding="utf-8", newline="") as f:
        f.write(xml)
    print(f"[완료] sitemap.xml 상품권시세 lastmod → {today}")
    return True


def main():
    if "--render-only" in sys.argv:
        with open(OUT_PATH, encoding="utf-8") as f:
            apply_prerender(json.load(f))
        update_sitemap_lastmod()
        write_rates_csv()
        return

    shops, health = collect()

    # 전멸 방지 — 너무 적게 모이면 기존 데이터를 보존하고 실패시킨다
    if health["shops_ok"] < 2:
        print(f"::error::시세 수집 업체가 {health['shops_ok']}곳뿐입니다 — "
              "기존 데이터를 보존하고 종료합니다.")
        sys.exit(1)

    prev_streak = 0
    try:
        with open(OUT_PATH, encoding="utf-8") as f:
            prev_streak = int(json.load(f).get("collect_health", {})
                              .get("shop_low_streak", 0) or 0)
    except Exception:
        pass
    low = health["shops_ok"] < health["shops_total"] / 2
    health["shop_low_streak"] = prev_streak + 1 if low else 0
    if low:
        print(f"::warning::시세 수집 업체가 절반 미만입니다 "
              f"({health['shops_ok']}/{health['shops_total']}, 연속 "
              f"{health['shop_low_streak']}회) — 파서 점검 필요")

    kst = timezone(timedelta(hours=9))
    result = {
        "updated_at": datetime.now(kst).strftime("%Y-%m-%d %H:%M"),
        "note": NOTE,
        "face": FACE,
        "collect_health": health,
        "brands": BRANDS,
        "summary": build_summary(shops),
        "shops": shops,
    }

    # 순서 주의: 이력 기록 → 방향 주입 → rates.json 저장 → 프리렌더.
    # 방향(dir)을 저장 뒤에 넣으면 rates.json 에 빠져 JS 렌더러만 화살표를 못 그린다.
    append_history(result)      # 직전 대비 방향 계산용 이력 (시간별, 14일)
    update_daily_history(result)  # 30일 추이 차트용 이력 (일별, 무기한)
    write_rates_csv()           # 일별 이력 → 내려받기용 CSV
    annotate_direction(result)  # 직전 대비 방향 — 프리렌더와 JS 가 같은 값을 쓰도록 데이터에 담는다

    # newline="\n" — 윈도우 로컬과 리눅스 Actions 가 교차 실행돼도 개행 diff 가 없게
    with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    if os.path.exists(RATE_PAGE):
        apply_prerender(result)
        update_sitemap_lastmod()

    print(f"[완료] {OUT_PATH}")
    print(f"       업체 {health['shops_ok']}/{health['shops_total']}곳 · "
          f"업데이트 {result['updated_at']}")
    for s in result["summary"]:
        if s["bestBuy"]:
            print(f"       - {s['brand']}: 최저 살때 {s['bestBuy']['price']:,}원 "
                  f"({s['bestBuy']['shop']})")


if __name__ == "__main__":
    main()
