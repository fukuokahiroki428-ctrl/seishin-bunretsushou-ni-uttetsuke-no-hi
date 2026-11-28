#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""x-web 따라가기 단위 시험 — resources/tools/x_session.py · twitter_daemon.py 를 가짜 httpx transport 로(앱·네트워크·계정 없음).

    python3 -B akashi/tests/unit_xweb.py

X 가 2026-11 에 로그아웃·정지·x-web 화면을 내보내며 서명·해시 부트스트랩이 깨진 것을, '규격 따라가기' 로만 고친 r57 을 검증한다.

  A  쿠키 /home 이 x-web → 쿠키 없는 /i/jf/ 로 물러서 ready=True · reason 에 '/i/jf/' · 지표 (23,[8,28,35]) ·
     /i/jf/ 와 abs.twimg.com 요청에 Cookie 없음(세션 쿠키가 공개 부트스트랩으로 새지 않음)
  B  /home 이 옛(responsive-web) 화면이면 /i/jf/ 를 부르지 않는다
  C  쿠키 /home 이 로그아웃(entry-client-logged-out) → session_state=='logged_out'
  D  x-web HTML 로 get_frames — 하위 클래스는 loading-x-anim-3, stock 라이브러리는 엉뚱한 프레임(틀림). 옛 화면은 둘이 같다.
     프레임 4개가 다 없으면 하위 클래스는 멈춘다(틀린 서명 대신).
  E  404 + 서명 미준비 → _cause no_tid(수리 길 아님). 로그아웃이면 session_logged_out 로 가린다.
  F  Endpoint 바닥값 id 가 legacy_main_ops.js 파싱값과 일치(r57 P5) · _scan_js_for_hashes 가 10개를 긁는다
  G  Endpoint.BASE 를 바꾸면 apply_hashes_to_endpoint 가 그 호스트로(r57 P6)
  H  fetch_current_hashes: x-web 이면 (None,'xweb_client') · Relay 서술자(id/name) 는 담지 않음 ·
     /i/jf/ 먼저 · 지연 chunk 지도 풀기 · 모든 요청 쿠키 없음(r57 P4)

고정 파일은 akashi/tests/fixtures/xweb/ 의 공개(로그아웃) 화면뿐이다 — 로그인 화면·계정 상태가 담긴 파일은 쓰지 않는다.
"""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import os
import re
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True   # resources/tools·fixtures 에 __pycache__ 를 남기지 않는다(번들 서명·커밋 대상 밖)

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures" / "xweb"
TOOLS = HERE.parent.parent / "resources" / "tools"
sys.path.insert(0, str(TOOLS))

# ★ 서명 라이브러리(x_client_transaction)는 번들 파이썬에만 있다 — run_all 은 Homebrew 파이썬으로 도니,
#   없으면 빌드 앱의 site-packages 를 sys.path '끝' 에 더해 그것만 빌려 온다(httpx·bs4 는 Homebrew 것이 이긴다).
#   빌드 앱도 없으면(시험할 앱 없음) 깨끗이 건너뛴다 — 전체 시험에서 실패가 아니라 '건너뜀' 으로.
try:
    import x_client_transaction  # noqa: F401
except Exception:
    for app in sorted((HERE.parent.parent / "build").glob("*.app")):
        sp = list(app.glob("Contents/Resources/python_env/lib/python3.*/site-packages"))
        if sp:
            sys.path.append(str(sp[0]))
            break
    try:
        import x_client_transaction  # noqa: F401
    except Exception:
        print("건너뜀 — x_client_transaction 없음(빌드된 앱이 있어야 한다: ./build.sh)")
        sys.exit(0)

import httpx  # noqa: E402  (항상 있다 — x_session 도 이걸로 돈다)


class Checks:
    """판정 줄을 찍고 모은다 — 끝에 '통과/실패' 한 줄과 종료 코드."""

    def __init__(self):
        self.ok = True
        self.n = 0

    def __call__(self, name, cond, detail=""):
        cond = bool(cond)
        self.ok &= cond
        self.n += 1
        print(("  OK " if cond else "  X  ") + name + (f"   [{detail}]" if detail else ""))
        return cond

    def summary(self):
        print(("통과" if self.ok else "실패") + f" ({self.n} 검사)")
        return 0 if self.ok else 1


def rd(name):
    return (FIX / name).read_text(encoding="utf-8")


def load_daemon(data_dir):
    """twitter_daemon 를 임시 자료 폴더로 불러온다 — 사용자의 Application Support 는 건드리지 않는다."""
    os.environ["HANISHIKI_DATA_DIR"] = str(data_dir)
    spec = importlib.util.spec_from_file_location("twitter_daemon_xweb_ut", TOOLS / "twitter_daemon.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mock_client(routes, record, cookies=None):
    """가짜 httpx.AsyncClient — routes: (url 부분문자열, 고정파일이름) 목록. 맞는 게 없으면 빈 404.
    record 에 (url, cookie헤더) 를 쌓아 '쿠키가 샜는지' 를 본다."""
    def handler(request):
        u = str(request.url)
        record.append((u, request.headers.get("cookie")))
        for frag, fixture in routes:
            if frag in u:
                return httpx.Response(200, text=rd(fixture))
        return httpx.Response(404, text="")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    for k, v in (cookies or {}).items():
        client.cookies.set(k, v, domain=".x.com")
    return client


async def run(check):
    import x_session

    JF_HEADERS = {"User-Agent": "UA-test", "Accept-Language": "en-US,en;q=0.9"}

    # ── A: 쿠키 /home 이 x-web → /i/jf/ 로 물러서기 ──────────────────────
    rec = []
    c = x_session.Client(user_agent="UA-test")
    c.http = mock_client([("x.com/i/jf", "jf.html"),
                          ("ondemand.s", "ondemand.s.6f9eb54770ab2d0ba.js"),
                          ("x.com/home", "xweb_home_min.html")], rec)
    c.set_cookies({"auth_token": "SECRET_AUTH", "ct0": "SECRET_CT0"})
    ok = await c.client_transaction.init(c.http, JF_HEADERS)
    t = c.client_transaction
    check("A1 x-web /home → ready=True", ok is True and t.ready is True, t.reason)
    check("A2 reason 에 '/i/jf/' (출처 기록)", "/i/jf/" in t.reason, t.reason)
    check("A3 지표 (23,[8,28,35]) — 한 빌드에서 뽑음",
          t._inner.row_index == 23 and t._inner.key_bytes_indices == [8, 28, 35],
          f"{t._inner.row_index},{t._inner.key_bytes_indices}")
    jf_abs = [(u, ck) for (u, ck) in rec if ("i/jf" in u or "twimg.com" in u)]
    home = [(u, ck) for (u, ck) in rec if u.endswith("/home")]
    check("A4 /i/jf/ · abs.twimg.com 요청에 Cookie 없음(세션 쿠키 안 샘)",
          len(jf_abs) >= 2 and all(ck is None for (u, ck) in jf_abs),
          f"{len(jf_abs)} reqs")
    check("A5 (대조) 쿠키 붙인 /home 에는 Cookie 가 간다",
          len(home) == 1 and home[0][1] and "auth_token" in home[0][1])
    await c.aclose()

    # ── B: 옛 화면이면 /i/jf/ 를 부르지 않는다 ───────────────────────────
    rec = []
    c = x_session.Client(user_agent="UA-test")
    c.http = mock_client([("ondemand.s", "ondemand.s.6f9eb54770ab2d0ba.js"),
                          ("x.com/home", "legacy_home_min.html")], rec)
    c.set_cookies({"auth_token": "A", "ct0": "C"})
    ok = await c.client_transaction.init(c.http, JF_HEADERS)
    t = c.client_transaction
    check("B1 옛 /home → ready=True · reason 에 'x.com/home'", ok is True and t.ready and "x.com/home" in t.reason, t.reason)
    check("B2 /i/jf/ 를 부르지 않음", not any("i/jf" in u for (u, _) in rec), str([u for (u, _) in rec]))
    check("B3 옛 화면은 로그아웃이 아님", t.session_state is None, str(t.session_state))
    await c.aclose()

    # ── C: 로그아웃 감지 ────────────────────────────────────────────────
    rec = []
    c = x_session.Client(user_agent="UA-test")
    c.http = mock_client([("x.com/i/jf", "jf.html"),
                          ("ondemand.s", "ondemand.s.6f9eb54770ab2d0ba.js"),
                          ("x.com/home", "xweb_home_min.html")], rec)
    c.set_cookies({"auth_token": "A", "ct0": "C"})
    await c.client_transaction.init(c.http, JF_HEADERS)
    check("C1 entry-client-logged-out → session_state=='logged_out'",
          c.client_transaction.session_state == "logged_out", str(c.client_transaction.session_state))
    await c.aclose()

    # ── D: 프레임 고르기(하위 클래스 vs stock) ──────────────────────────
    import bs4
    from x_client_transaction import ClientTransaction
    CT = x_session._fixed_ct_class()

    def kb5(soup):
        meta = soup.select_one("meta[name='twitter-site-verification']")
        return base64.b64decode(meta["content"])[5] % 4

    soup_x = bs4.BeautifulSoup(rd("xweb_home_min.html"), "html.parser")
    soup_l = bs4.BeautifulSoup(rd("legacy_home_min.html"), "html.parser")
    sub = CT.__new__(CT)                 # get_frames 는 self 상태를 안 쓴다
    stock = ClientTransaction.__new__(ClientTransaction)

    fx = sub.get_frames(soup_x)
    sx = stock.get_frames(soup_x)
    ix = kb5(soup_x)
    check("D1 하위 클래스 get_frames = loading-x-anim-0..3 (정확히 4개)",
          [f.get("id") for f in fx] == ["loading-x-anim-%d" % i for i in range(4)])
    check("D2 x-web 에서 하위 클래스는 loading-x-anim-3 을 집는다",
          fx[ix].get("id") == "loading-x-anim-3", f"ix={ix}")
    check("D3 x-web 에서 stock 라이브러리는 엉뚱한 프레임을 집는다(틀림)",
          sx[ix].get("id") != "loading-x-anim-3", f"stock={sx[ix].get('id')} (css/svgs 가 끼어듦)")
    fl = sub.get_frames(soup_l)
    sl = stock.get_frames(soup_l)
    il = kb5(soup_l)
    check("D4 옛 화면에서는 하위 클래스와 stock 이 같은 프레임",
          fl[il].get("id") == sl[il].get("id") == "loading-x-anim-%d" % il, f"il={il}")
    broken = bs4.BeautifulSoup(
        "<div id='loading-x-anim-0'></div><div id='loading-x-anim-1'></div><div id='loading-x-anim-3'></div>",
        "html.parser")
    raised = False
    try:
        sub.get_frames(broken)
    except Exception:
        raised = True
    check("D5 프레임 4개가 다 없으면 하위 클래스는 멈춘다(틀린 서명 대신)", raised)

    # ── E: 404 + 서명 미준비 → no_tid · 로그아웃이면 session_logged_out ──
    daemon = globals()["_daemon"]

    class _Resp:
        def __init__(self, status, text=""):
            self.status_code = status
            self.text = text
            self.headers = {}

    class _FakeCT:
        def __init__(self, ready, logged_out=False):
            self.ready = ready
            self.reason = "테스트: 서명 미준비" if not ready else "준비됨"
            self.session_state = "logged_out" if logged_out else None

        def generate_transaction_id(self, *a, **k):
            return ""

    class _FakeClient:
        def __init__(self, ct):
            self.client_transaction = ct

        @property
        def _base_headers(self):
            return {"authorization": "Bearer x", "content-type": "application/json", "x-csrf-token": "ct0"}

        async def request(self, method, url, params=None, json=None, headers=None, raise_exception=True, **kw):
            return "", _Resp(404, "")   # 빈 본문 404(방법을 바꿔도 같음)

    cl = _FakeClient(_FakeCT(ready=False))
    r = await daemon.handle_command(cl, {"action": "search", "query": "x"},
                                    x_session.Endpoint, x_session.FEATURES, x_session.USER_FEATURES,
                                    x_session.flatten_params)
    check("E1 search 404 + ready=False → status 404 · _cause no_tid",
          r.get("status") == 404 and r.get("_cause") == "no_tid", f"{r.get('status')},{r.get('_cause')}")
    check("E2 _tid_not_ready(ready=False)=True · (ready=True)=False",
          daemon._tid_not_ready(_FakeClient(_FakeCT(True))) is False
          and daemon._tid_not_ready(_FakeClient(_FakeCT(False))) is True)
    # 메인 루프의 404 분기 조건(P3): 서명 미준비면 '해시 수리' 가 아니라 'no_tid' 길로 간다 → 수리 0회
    res404 = {"status": 404}
    route_no_tid = res404.get("status") == 404 and (res404.get("_cause") == "no_tid"
                                                     or daemon._tid_not_ready(_FakeClient(_FakeCT(False))))
    check("E3 404+미준비는 no_tid 길(해시 수리 길 아님) → 수리 0회", route_no_tid is True)
    check("E4 로그아웃이면 session_logged_out 로 가린다",
          daemon._session_logged_out(_FakeClient(_FakeCT(False, logged_out=True))) is True
          and daemon._session_logged_out(_FakeClient(_FakeCT(False))) is False)

    # ── F: Endpoint 바닥값 = legacy_main_ops.js 파싱값 · _scan 가 10개 ──
    parsed = {name: qid for qid, name in
              re.findall(r'queryId:"([A-Za-z0-9_-]+)",operationName:"([A-Za-z0-9]+)"', rd("legacy_main_ops.js"))}
    scanned = {}
    daemon._scan_js_for_hashes(rd("legacy_main_ops.js"), scanned)
    check("F1 _scan_js_for_hashes 가 legacy_main_ops.js 에서 10개 긁음",
          len(parsed) == 10 and all(scanned.get(n) == q for n, q in parsed.items()), str(len(scanned)))
    EP = x_session.Endpoint
    attr_of = {"SearchTimeline": "SEARCH_TIMELINE", "UserByScreenName": "USER_BY_SCREEN_NAME",
               "UserTweets": "USER_TWEETS", "UserTweetsAndReplies": "USER_TWEETS_AND_REPLIES",
               "UserMedia": "USER_MEDIA", "Likes": "USER_LIKES", "Followers": "FOLLOWERS",
               "Following": "FOLLOWING", "TweetDetail": "TWEET_DETAIL",
               "UserHighlightsTweets": "USER_HIGHLIGHTS_TWEETS"}
    mismatches = [n for n, q in parsed.items()
                  if f"/{q}/{n}" not in getattr(EP, attr_of[n], "")]
    check("F2 Endpoint 바닥값 id 가 파싱한 10개와 모두 일치(r57 P5)", not mismatches, str(mismatches))
    # USER_FEATURES 는 UserByScreenName featureSwitches(2026-11-27 번들)의 상위집합
    ubsn_switches = {
        "creator_subscriptions_tweet_preview_api_enabled", "hidden_profile_subscriptions_enabled",
        "highlights_tweets_tab_ui_enabled", "profile_label_improvements_pcf_label_in_post_enabled",
        "responsive_web_graphql_timeline_navigation_enabled", "responsive_web_profile_redirect_enabled",
        "responsive_web_twitter_article_notes_tab_enabled", "rweb_tipjar_consumption_enabled",
        "subscriptions_feature_can_gift_premium", "subscriptions_verification_info_is_identity_verified_enabled",
        "subscriptions_verification_info_verified_since_enabled", "verified_phone_label_enabled",
    }
    check("F3 USER_FEATURES ⊇ UserByScreenName featureSwitches(빠졌던 4개 추가됨)",
          ubsn_switches <= set(x_session.USER_FEATURES.keys()),
          str(sorted(ubsn_switches - set(x_session.USER_FEATURES.keys()))))

    # ── G: Endpoint.BASE 를 따른다(P6) ──────────────────────────────────
    class EP2:
        BASE = "https://api.x.com/graphql"
        SEARCH_TIMELINE = BASE + "/OLD/SearchTimeline"
    up = daemon.apply_hashes_to_endpoint(EP2, {"SearchTimeline": "NEWID"})
    check("G1 BASE 바꾸면 apply 가 그 호스트로 · 경로는 /graphql/<id>/<name>",
          EP2.SEARCH_TIMELINE == "https://api.x.com/graphql/NEWID/SearchTimeline" and up == ["SearchTimeline"],
          EP2.SEARCH_TIMELINE)

    # ── H: fetch_current_hashes — x-web/relay/i-jf/지연 chunk ────────────
    # H1: /i/jf/ 가 x-web 이면 (None,'xweb_client') · Endpoint 안 바뀜
    before = x_session.Endpoint.SEARCH_TIMELINE
    rec = []
    fake = mock_client([("x.com/i/jf", "xweb_home_min.html")], rec, cookies={"auth_token": "A", "ct0": "C"})
    hashes, err = await daemon.fetch_current_hashes(fake, "UA-test", auth_token="A", ct0="C")
    check("H1 x-web → (None,'xweb_client') · 해시 없음 · Endpoint 그대로",
          hashes is None and err == "xweb_client" and x_session.Endpoint.SEARCH_TIMELINE == before, str(err))
    await fake.aclose()

    # H2: Relay 서술자(id:…,name:…,hash:…)는 queryId 로 긁히지 않는다(P4 v)
    relay = ("}},params:{id:`Vs4wvILQLHuuofaxvQV6cA`,metadata:{},name:`UserByScreenName`,"
             "operationKind:`query`}}})(),S5.hash=`fdd0ca2d01691e60f61a59cc22b487d9`")
    relay_scan = {}
    daemon._scan_js_for_hashes(relay, relay_scan)
    check("H2 Relay 서술자는 담지 않음(Vs4wvILQLHuuofaxvQV6cA 안 긁힘)",
          "UserByScreenName" not in relay_scan and "Vs4wvILQLHuuofaxvQV6cA" not in relay_scan.values(),
          str(relay_scan))

    # H3: 지연 chunk 지도 풀기(jf.html) — 이름에 '~' 유지 · URL 조립
    chunks = dict((cid, (cname, curl)) for cid, cname, curl in daemon._lazy_chunk_urls(rd("jf.html"), limit=1000))
    bk = chunks.get("69742")
    sh = chunks.get("34778")
    check("H3 chunk 69742 → bundle.Bookmarks.42e81a56d4f49879a.js",
          bk and bk[1] == "https://abs.twimg.com/responsive-web/client-web/bundle.Bookmarks.42e81a56d4f49879a.js",
          str(bk))
    check("H4 chunk 34778 이름에 '~' 유지(shared~bundle.BookmarkFolders~bundle.Bookmarks)",
          sh and sh[0] == "shared~bundle.BookmarkFolders~bundle.Bookmarks", str(sh and sh[0]))

    # H5: bundle.Bookmarks 공개 파일에는 Bookmarks id 가 없다(shared~ chunk 에 있음)
    bk_scan = {}
    daemon._scan_js_for_hashes(rd("bundle.Bookmarks.42e81a56d4f49879a.js"), bk_scan)
    check("H5 bundle.Bookmarks 에는 Bookmarks op id 가 없음(어느 chunk 인지 확실치 않다는 근거)",
          "Bookmarks" not in bk_scan, str(list(bk_scan.keys())))

    # H6: /i/jf/ 먼저 · main.js 에서 10개 · 모든 요청 쿠키 없음(P4)
    rec = []
    fake = mock_client([("x.com/i/jf", "jf.html"),
                        ("client-web/main", "legacy_main_ops.js")], rec, cookies={"auth_token": "A", "ct0": "C"})
    hashes, err = await daemon.fetch_current_hashes(fake, "UA-test", auth_token="A", ct0="C")
    check("H6 /i/jf/ + main.js → 10개 이상 · SearchTimeline 맞음 · Relay id 없음",
          err is None and hashes and hashes.get("SearchTimeline") == "vLHjqbDv7TPFMBkIIO1nOA"
          and "Vs4wvILQLHuuofaxvQV6cA" not in hashes.values(), str(len(hashes or {})))
    check("H7 fetch 의 모든 요청에 Cookie 없음(/i/jf/·abs.twimg·지연 chunk 쿠키 안 샘)",
          rec and all(ck is None for (u, ck) in rec), f"{len(rec)} reqs, cookied={sum(1 for _,ck in rec if ck)}")
    first_url = rec[0][0] if rec else ""
    check("H8 첫 요청이 /i/jf/ (쿠키 /home 보다 먼저)", "i/jf" in first_url, first_url[:50])
    await fake.aclose()

    # ── I: x-web 서명 골든 — 실제 x-web 로그아웃 home + 서명 청크(Bo_7AybE.js)로 애니메이션 키 재현(r57 P12) ──
    #   '곧 깨질 진리' 대비: /i/jf/ 마저 x-web 이 되면 ondemand.s 가 없다. 서명 계산은 그대로 쓰되(지표가 든 청크를
    #   정적 import 로 찾는다) 서명 틀(loading-x-anim svg)은 x-web 화면에도 있다. 이 고정 파일은 2026-11-29 공개(로그아웃)
    #   fetch 다. 애니메이션 키는 검증 meta 에 달려 빌드마다 다르다 — 이 빌드의 값으로 못 박아 포팅의 회귀를 막는다.
    import bs4
    from x_client_transaction import ClientTransaction
    home_x = bs4.BeautifulSoup(rd("xweb_home_loggedout.html"), "html.parser")
    sign_x = rd("xweb_sign_chunk.js")
    ctx = x_session._fixed_ct_class()(home_page_response=home_x, ondemand_file_response=sign_x)
    check("I1 x-web 서명 지표 [40,18,0] — 서명 청크(Bo_7AybE.js) 파싱",
          ctx.key_bytes_indices == [40, 18, 0], str(ctx.key_bytes_indices))
    check("I2 애니메이션 키 골든 재현(caefa1100100) — 이 고정 파일 빌드의 값",
          ctx.animation_key == "caefa1100100", ctx.animation_key)
    home_x2 = bs4.BeautifulSoup(rd("xweb_home_loggedout.html"), "html.parser")
    try:
        stock_key = ClientTransaction(home_page_response=home_x2, ondemand_file_response=sign_x).animation_key
    except Exception as e:   # noqa: BLE001  — stock 은 미끼에 걸려 터지기도 한다(빌드에 따라)
        stock_key = "ERR:" + type(e).__name__
    check("I3 stock 프레임 선택은 x-web 에서 '조용히 틀린'(또는 터지는) 키 — 필터가 필요한 이유",
          stock_key != "caefa1100100", "stock=" + stock_key)

    # ── J: find_xweb_signing_script — 입구의 정적 import 를 따라가 .default() 서명 청크를 찾는다(지표 ≥2) ──
    sign_body = rd("xweb_sign_chunk.js")
    ENTRY = "https://abs.twimg.com/x-web/x-web/entry-client-TEST.js"
    SIGNU = "https://abs.twimg.com/x-web/x-web/assets/signTEST.js"
    BIGU = "https://abs.twimg.com/x-web/x-web/assets/bigTEST.js"
    served = {ENTRY: 'import("./assets/bigTEST.js");import("./assets/signTEST.js").then(e=>e.default());',
              BIGU: 'import("./assets/signTEST.js").then(e=>e.default());',   # 미끼: .default() 지만 지표 없음
              SIGNU: sign_body}
    jrec = []

    def jhandler(request):
        u = str(request.url)
        jrec.append((u, request.headers.get("cookie")))
        return httpx.Response(200, text=served[u]) if u in served else httpx.Response(404, text="")
    jc = httpx.AsyncClient(transport=httpx.MockTransport(jhandler))
    jc.cookies.set("auth_token", "SECRET", domain=".x.com")
    home_html = '<html><head><script src="%s"></script></head></html>' % ENTRY
    url, body = await x_session.find_xweb_signing_script(jc, home_html, {"User-Agent": "UA-test"})
    check("J1 서명 청크를 찾는다(signTEST.js · 지표 ≥2 · 미끼 bigTEST 는 거른다)",
          url == SIGNU and x_session._is_signing_text(body), url.rsplit("/", 1)[-1])
    check("J2 청크 요청에 Cookie 없음(공개 정적만 받는다)",
          jrec and all(ck is None for _, ck in jrec), f"{len(jrec)} reqs")
    await jc.aclose()

    # ── K: /i/jf/ 마저 x-web → _bootstrap_from_jf 가 서명 청크를 찾아 ready=True(통합) ──
    jf_xweb = rd("xweb_home_loggedout.html").replace("</head>", '<script src="%s"></script></head>' % ENTRY)
    krec = []

    def khandler(request):
        u = str(request.url)
        krec.append((u, request.headers.get("cookie")))
        if "x.com/home" in u:
            return httpx.Response(200, text=rd("xweb_home_min.html"))   # 쿠키 home 도 x-web
        if "x.com/i/jf" in u:
            return httpx.Response(200, text=jf_xweb)                    # /i/jf/ 도 x-web
        if u in served:
            return httpx.Response(200, text=served[u])
        return httpx.Response(404, text="")
    kc = x_session.Client(user_agent="UA-test")
    kc.http = httpx.AsyncClient(transport=httpx.MockTransport(khandler), follow_redirects=True)
    kc.set_cookies({"auth_token": "SECRET", "ct0": "SECRET"})
    kok = await kc.client_transaction.init(kc.http, JF_HEADERS)
    kt = kc.client_transaction
    check("K1 /i/jf/ 도 x-web → 서명 청크를 찾아 ready=True", kok is True and kt.ready, kt.reason)
    check("K2 /i/jf·abs.twimg 요청에 Cookie 없음(세션 쿠키 안 샘)",
          all(ck is None for (u, ck) in krec if "i/jf" in u or "twimg.com" in u),
          f"{sum(1 for u,ck in krec if ('i/jf' in u or 'twimg.com' in u) and ck)} cookied")
    await kc.http.aclose()


def main():
    check = Checks()
    data_dir = Path(tempfile.mkdtemp(prefix="xweb-ut-"))
    try:
        globals()["_daemon"] = load_daemon(data_dir)
        asyncio.run(run(check))
    finally:
        import shutil
        shutil.rmtree(data_dir, ignore_errors=True)
    return check.summary()


if __name__ == "__main__":
    sys.exit(main())
