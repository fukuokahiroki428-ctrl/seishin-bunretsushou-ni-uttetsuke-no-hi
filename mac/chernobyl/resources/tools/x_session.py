#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
x_session.py — twikit 없이 X(트위터)에 붙는 얇은 세션 계층.

왜 만들었나
-----------
수집은 twikit 에 얹혀 있었다. 그런데 twikit 은 최신이 2.3.3 이고 2025-02 배포다.
1년 넘게 새 판이 없다. X 는 계속 바뀌는데 따라갈 사람이 없다는 뜻이다.
업데이트로 해결되는 문제가 아니라서, 대신할 것을 두는 수밖에 없다.

그런데 실제로 세어 보니 twitter_daemon.py 가 twikit 에서 쓰는 것은 일곱 개뿐이었다:
  Client / set_cookies / http / _base_headers / _user_agent / request /
  client_transaction (그중에서도 메서드 세 개)
쿼리 해시는 이미 앱이 X 의 JS 번들에서 직접 긁어 오고 있었고, TID 초기화도
데몬이 손으로 다 하고 있었다. twikit 은 사실상 httpx 껍데기 + 서명기였다.
게다가 데몬은 twikit 의 소스 파일을 실행 중에 고쳐 쓰고 있었다(‘code’ KeyError).
그 정도로 붙들고 있을 이유가 없다.

무엇으로 대신하나
-----------------
· HTTP·쿠키·헤더 — httpx 로 직접 한다(이미 의존성에 있다). 여기 있는 게 그것이다.
· X-Client-Transaction-Id 서명 — xclienttransaction(x_client_transaction).
  2026-06 배포로 살아 있고, 필요한 세 메서드를 그대로 갖고 있다.
  게다가 ondemand.s 청크 찾기까지 해 줘서 데몬이 손으로 하던 정규식이 필요 없다.
· 엔드포인트·기능 플래그 — 아래 상수. 이건 X 가 요구하는 값의 목록일 뿐이고,
  쿼리 해시는 어차피 앱이 런타임에 덮어쓴다.

정직한 한계
-----------
· 기능 플래그(FEATURES)는 X 가 가끔 늘린다. 빠지면 X 가 어떤 플래그가 없는지
  오류 메시지로 알려 주므로, 그때 여기에 한 줄 추가하면 된다.
· 이 파일은 twikit 을 '대신할 수 있게' 두는 것이지, twikit 을 지우는 것이 아니다.
  데몬은 이것을 먼저 쓰고, 안 되면 twikit 으로 물러선다.
"""

import asyncio
import json
import os
import re
import sys
from urllib.parse import urljoin, urlparse

import httpx

# X 웹 앱이 쓰는 공개 bearer 토큰. 사용자 비밀이 아니라 웹 클라이언트 상수다.
BEARER = ("Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D"
          "1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA")

# 기본 User-Agent — 앱이 실제 브라우저 판을 넘겨 주면 그것을 쓴다.
#   twikit 기본값은 macOS 사파리였다. 윈도우 크롬 쿠키를 쓰면서 맥 사파리라고
#   말하는 셈이라 그 자체가 자동화 신호였다. 기본값부터 윈도우 크롬으로 둔다.
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36")


def installed_chrome_major() -> str:
    """맥에 설치된 Chrome 의 큰 판 번호. 못 읽으면 빈 글."""
    if sys.platform != "darwin":
        return ""
    import plistlib
    for app in ("/Applications/Google Chrome.app", os.path.expanduser("~/Applications/Google Chrome.app")):
        try:
            with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
                major = str(plistlib.load(f).get("CFBundleShortVersionString", "")).split(".")[0]
            if major.isdigit():
                return major
        except Exception:
            continue
    return ""


def mac_chrome_identity(major: str):
    """앱의 Common::browserUserAgent · browserClientHints 와 같은 모양(맥 Chrome 은 판을 10_15_7 로 고정해 보낸다)."""
    ua = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/%s.0.0.0 Safari/537.36" % major)
    hints = {
        "sec-ch-ua": '"Chromium";v="%s", "Google Chrome";v="%s", "Not=A?Brand";v="24"' % (major, major),
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"macOS"',
    }
    return ua, hints


def default_identity():
    """앱이 UA 를 넘겨 주지 않을 때(옛 앱에 새 도우미가 고침 꾸러미로 온 때 등)의 바닥값.
    ★ 맥에서 '윈도우 Chrome 153' 이라 말하면 쿠키를 만든 맥 Chrome 과 어긋난다 — 그 자체가 자동화 신호다.
      맥이면 설치된 Chrome 의 판으로 만든다."""
    major = installed_chrome_major()
    if major:
        return mac_chrome_identity(major)
    return DEFAULT_UA, {}


class Endpoint:
    """앱이 쓰는 GraphQL 엔드포인트.

    ★ 이 값들은 손으로 적지 않았다. 지금 돌고 있는 twikit 에서 그대로 읽어 왔다.
      처음엔 기억으로 적었다가 13개 중 6개가 틀렸다 — 읽을 수 있는 값을 추측하면
      안 된다. 그런 종류의 오류는 빌드도 통과하고 수집만 조용히 깨진다.
    ★ 해시는 X 가 배포마다 바꾼다. 앱이 런타임에 JS 번들에서 긁어 덮어쓰므로
      여기 값은 그 갱신이 실패했을 때의 바닥값이다.
    """
    BASE = "https://x.com/i/api/graphql"
    # ★ 2026-11-27 X 번들에서 긁은 값으로 바닥값을 새로 맞췄다(r57). 2026-11-28 확인: 옛 바닥값 8개 중 7개가
    #   지금 번들과 달랐다 — 긁기가 실패했을 때 쓰는 값이라 틀린 채로 두면 '서명은 되는데 404' 가 조용히 이어진다.
    USER_BY_SCREEN_NAME = BASE + "/AMIBMjtxEEATh4z8V9GtRg/UserByScreenName"
    USER_TWEETS = BASE + "/D6z-FJI2pKuwEeYYxVIGbg/UserTweets"
    # ★ apply_hashes_to_endpoint 가 긁은 UserTweetsAndReplies · UserMedia 를 버리지 않게 바닥값 칸을 둔다(r57 P5).
    USER_TWEETS_AND_REPLIES = BASE + "/FmuxExUC21Xn_C2NwtX5sQ/UserTweetsAndReplies"
    USER_MEDIA = BASE + "/iTSlWbsmD00dAE7Sk9xvIw/UserMedia"
    SEARCH_TIMELINE = BASE + "/vLHjqbDv7TPFMBkIIO1nOA/SearchTimeline"   # 2026-11-27 X 번들에서 긁은 값(r56) — 지금도 맞음
    USER_LIKES = BASE + "/ZjyvI1V9gajq5eclHCObzA/Likes"
    BOOKMARKS = BASE + "/qToeLeMs43Q8cr7tRYXmaQ/Bookmarks"
    FOLLOWERS = BASE + "/Xe3y9_ndZ9-RtWz8zd_wpg/Followers"
    FOLLOWING = BASE + "/eDqlbOS46zda8jDT8dEQ_Q/Following"
    TWEET_DETAIL = BASE + "/dQDdKtt882nl-Km98FJGSQ/TweetDetail"
    RETWEETERS = BASE + "/X-XEqG5qHQSAwmvy00xfyQ/Retweeters"
    FAVORITERS = BASE + "/LLkw5EcVutJL6y-2gkz22A/Favoriters"
    USER_HIGHLIGHTS_TWEETS = BASE + "/vukXwNm6argozncYmHqZDQ/UserHighlightsTweets"
    LIST_LATEST_TWEETS_TIMELINE = BASE + "/HjsWc-nwwHKYwHenbHm-tw/ListLatestTweetsTimeline"
    COMMUNITY_TWEETS_TIMELINE = BASE + "/mhwSsmub4JZgHcs0dtsjrw/CommunityTweetsTimeline"


# X 가 요구하는 기능 플래그 — 이것도 twikit 에서 그대로 읽어 왔다.
#   빠지면 X 가 400 과 함께 어떤 플래그가 없는지 알려 준다. 그때 한 줄 추가하면 된다.
FEATURES = {
    "c9s_tweet_anatomy_moderator_badge_enabled": True,
    "creator_subscriptions_tweet_preview_api_enabled": True,
    "freedom_of_speech_not_reach_fetch_enabled": True,
    "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
    "longform_notetweets_consumption_enabled": True,
    # ★ X 웹 앱은 2026-11 에 False 로 보낸다(실측) — 웹 값을 따른다. 긴 글의 첨부 미디어는 legacy.extended_entities 로 그대로 온다
    "longform_notetweets_inline_media_enabled": False,
    "longform_notetweets_rich_text_read_enabled": True,
    "responsive_web_edit_tweet_api_enabled": True,
    "responsive_web_enhance_cards_enabled": False,
    "responsive_web_graphql_exclude_directive_enabled": True,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "responsive_web_graphql_timeline_navigation_enabled": True,
    "responsive_web_media_download_video_enabled": False,
    "responsive_web_twitter_article_tweet_consumption_enabled": True,
    "rweb_video_timestamps_enabled": True,
    "standardized_nudges_misinfo": True,
    "tweet_awards_web_tipping_enabled": False,
    "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
    "tweetypie_unmention_optimization_enabled": True,
    "verified_phone_label_enabled": False,
    "view_counts_everywhere_api_enabled": True,
    # ── 2026-11-27 X 웹 앱의 SearchTimeline 요청에서 그대로 옮긴 것(r56) — 웹 앱이 싣는 42개 가운데 위에 없던 것.
    #   위의 옛 키는 지우지 않는다(다른 작업이 아직 요구할 수 있다). 값이 웹과 다르던 것은 웹 값으로 바꿨다(위 inline_media).
    "rweb_video_screen_enabled": False,
    "rweb_cashtags_enabled": True,
    "profile_label_improvements_pcf_label_in_post_enabled": True,
    "responsive_web_profile_redirect_enabled": True,
    "rweb_tipjar_consumption_enabled": False,
    "premium_content_api_read_enabled": False,
    "communities_web_enable_tweet_community_results_fetch": True,
    "responsive_web_grok_analyze_button_fetch_trends_enabled": False,
    "responsive_web_grok_analyze_post_followups_enabled": True,
    "rweb_cashtags_composer_attachment_enabled": True,
    "responsive_web_jetfuel_frame": True,
    "rweb_sports_post_context_enabled": True,
    "x_elections_post_context_enabled": True,
    "responsive_web_grok_share_attachment_enabled": True,
    "responsive_web_grok_annotations_enabled": True,
    "articles_preview_enabled": True,
    "rweb_conversational_replies_downvote_enabled": False,
    "content_disclosure_indicator_enabled": True,
    "content_disclosure_ai_generated_indicator_enabled": True,
    "responsive_web_grok_show_grok_translated_post": True,
    "responsive_web_grok_analysis_button_from_backend": True,
    "post_ctas_fetch_enabled": False,
    "responsive_web_nested_quote_preview_enabled": True,
    "responsive_web_grok_image_annotation_enabled": True,
    "responsive_web_grok_imagine_annotation_enabled": True,
    "responsive_web_made_on_x_label_enabled": False,
    "responsive_web_grok_community_note_auto_translation_is_enabled": True,
}

USER_FEATURES = {
    "creator_subscriptions_tweet_preview_api_enabled": True,
    "hidden_profile_likes_enabled": True,
    "hidden_profile_subscriptions_enabled": True,
    "highlights_tweets_tab_ui_enabled": True,
    "responsive_web_graphql_exclude_directive_enabled": True,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "responsive_web_graphql_timeline_navigation_enabled": True,
    "responsive_web_twitter_article_notes_tab_enabled": False,
    "subscriptions_verification_info_is_identity_verified_enabled": True,
    "subscriptions_verification_info_verified_since_enabled": True,
    "verified_phone_label_enabled": False,
    # ── 2026-11-27 번들의 UserByScreenName featureSwitches 에 있는데 여기 빠져 있던 4개(r57 P5).
    #   없으면 X 가 400 으로 '어떤 플래그가 없다' 고 알려 준다. 값은 보수적으로 False(페이지 전환이 달리 요구하면 그때 바꾼다).
    "profile_label_improvements_pcf_label_in_post_enabled": False,
    "responsive_web_profile_redirect_enabled": False,
    "rweb_tipjar_consumption_enabled": False,
    "subscriptions_feature_can_gift_premium": False,
}


def flatten_params(params: dict) -> dict:
    """중첩된 값을 JSON 문자열로 눕힌다 — GraphQL 쿼리스트링이 그 꼴을 요구한다."""
    out = {}
    for key, value in params.items():
        if isinstance(value, (list, dict)):
            value = json.dumps(value, separators=(",", ":"))
        out[key] = value
    return out


# ── X 웹 화면 판별(r57) ───────────────────────────────────────────────
# ★ X 는 2026-11 에 로그아웃·정지 계정에게 새 'x-web' 껍데기를 준다. 그 HTML 은 ondemand.s 지도를 담지 않아
#   서명 부트스트랩이 깨진다. 아래 두 판별로 (1) x-web 이면 쿠키 없는 /i/jf/ 로 물러서고(P1·P4), (2) 로그아웃이면 표시한다(P1·P3).
def _is_xweb(html: str) -> bool:
    """X 의 새 웹 앱(x-web) HTML 인가 — abs.twimg.com/x-web/…entry-client 스크립트를 싣는다."""
    return bool(html) and "/x-web/" in html and "entry-client" in html


def _is_logged_out(html: str) -> bool:
    """쿠키 붙인 화면이 로그아웃 상태인가 — x-web 의 로그아웃 번들(entry-client-logged-out)을 싣는다."""
    return bool(html) and "entry-client-logged-out" in html


def _fixed_ct_class():
    """get_frames 를 'loading-x-anim-0..3' 정확한 id 로만 고르는 ClientTransaction 하위 클래스(r57 P2).
    ★ site-packages 는 고치지 않는다 — 여기서 감싼다.
    ★ 왜: x-web HTML 에는 style#loading-x-anim-css · div#loading-x-anim-svgs 도 있어 stock 의
      select('[id^=loading-x-anim]') 가 6개를 집는다. 그러면 frames[key_bytes[5]%4] 가 엉뚱한 프레임을 가리켜
      서명이 '조용히' 틀린다(404 로만 보여 해시 만료와 구별이 안 된다). 정확한 4개가 없으면 멈춘다 — 틀린 서명을 만들지 않는다."""
    from x_client_transaction import ClientTransaction

    class _CT(ClientTransaction):
        def get_frames(self, home_page_response):
            frames = [home_page_response.find(id="loading-x-anim-%d" % i) for i in range(4)]
            if all(f is not None for f in frames):
                return frames
            raise RuntimeError("loading-x-anim 0..3 프레임을 다 찾지 못함 — 틀린 서명 대신 멈춘다")

    return _CT


# ── x-web 판에서 서명 코드(지표가 든 JS) 찾기 — '곧 깨질 진리' 대비(r57 P12) ───────────────────────
#   오늘은 x.com/i/jf/ 가 옛(responsive-web) 화면을 줘서 ondemand.s 로 서명 지표를 얻는다. 하지만 X 는
#   로그인 계정도 한 명씩 새 x-web(Vite) 판으로 옮기는 중이고(2026-11~), /i/jf/ 마저 x-web 이 되면 그 화면엔
#   `,<번호>:"ondemand.s"` 표가 없다 — 청크 이름도 해시뿐이다(assets/Bo_7AybE.js). 서명 코드는 입구 스크립트가
#   정적으로 부르는 청크 안에서 `import("./<청크>.js").then(e=>e.default())` 로 늦게 불린다 — 수백 동적 import 중
#   `.default()` 가 붙는 것은 그것 하나다. 그 청크의 모양은 옛 ondemand.s 와 같다(`(x[19],16)` 꼴 지표 넷 이상).
#   그래서 찾기만 하면 계산은 xclienttransaction 이 그대로 한다. 찾는 길은 twscrape PR#380(2026-11-23, MIT)과 같다:
#   이름 있는 sign.o·ondemand.s 를 먼저, 없으면 정적 import 를 두 단계까지(추가 청크 32개 이하) 따라가며 .default()
#   로 불리는 청크 중 지표가 둘 이상 든 것을 고른다. 받는 것은 X 의 공개 정적 파일(abs.twimg.com)뿐이다.
#   (포크 세션이 2026-11-29 실측으로 twscrape 의 애니메이션 키 계산과 바이트까지 같음을 확인했다.)
_XWEB_SCRIPT_RE = re.compile(r"https://[\w.-]+/x-web/[\w./-]+\.js")
_SIGN_NAMED_RE = re.compile(r"(?:\.{0,2}/)?[\w./-]*?\b(?:ondemand\.s|sign\.o)[\w.-]*\.js")
_STATIC_IMPORT_RE = re.compile(r"""\b(?:from|import)\s*(["'`])([\w./-]+\.js)\1""")
_DEFAULT_IMPORT_RE = re.compile(
    r"""\bimport\(\s*(["'`])([\w./-]+\.js)\1\s*\)\.then\(\s*\(?(\w+)\)?\s*=>\s*\3\.default\(\)""")
_SIGN_INDICES_RE = re.compile(r"(\(\w{1}\[(\d{1,2})\],\s*16\))+")
_SIGN_MAX_DEPTH = 2      # 페이지 스크립트에서 따라가는 정적 import 단계
_SIGN_MAX_EXTRA = 32     # 페이지 스크립트 밖에서 더 받는 청크 수


def _is_signing_text(text):
    return bool(text) and len(_SIGN_INDICES_RE.findall(text)) >= 2


async def find_xweb_signing_script(http, page_html, headers=None):
    """x-web 판 페이지에서 서명 청크를 찾아 (주소, 본문) 을 돌려준다. 못 찾으면 RuntimeError.
    ★ 받는 것은 X 의 공개 정적 JS(abs.twimg.com)뿐 — 쿠키·자격증명을 넘기지 않는다(UA·언어·sec-ch-ua 만)."""
    js_headers = {k: v for k, v in (headers or {}).items()
                  if k.lower() in ("user-agent", "accept-language", "referer")
                  or k.lower().startswith("sec-ch-ua")}
    sem = asyncio.Semaphore(8)
    stats = {"loaded": 0, "failed": 0}

    async def fetch(url):
        async with sem:
            try:
                r = await http.get(url, headers=js_headers)
                if r.status_code != 200:
                    stats["failed"] += 1
                    return None
                stats["loaded"] += 1
                return r.text
            except Exception:
                stats["failed"] += 1
                return None

    async def fetch_all(urls):
        bodies = await asyncio.gather(*(fetch(u) for u in urls))
        return {u: b for u, b in zip(urls, bodies) if b is not None}

    def links(texts, pattern):
        return list(dict.fromkeys(urljoin(u, m.group(2))
                                  for u, s in texts.items() for m in pattern.finditer(s)))

    level = list(dict.fromkeys(_XWEB_SCRIPT_RE.findall(page_html or "")))
    if not level:
        raise RuntimeError("페이지에 x-web 스크립트가 없습니다")
    seen = set(level)
    limit = len(seen) + _SIGN_MAX_EXTRA
    for _ in range(_SIGN_MAX_DEPTH + 1):
        texts = await fetch_all(level)
        # ① 이름으로 걸린 서명 파일(sign.o-*.js · ondemand.s.*.js)
        for u, s in texts.items():
            m = _SIGN_NAMED_RE.search(s)
            if m:
                cand = urljoin(u, m.group(0))
                body = await fetch(cand)
                if _is_signing_text(body):
                    return cand, body
        # ② import(...).then(e=>e.default()) 로 불리는 청크
        cands = links(texts, _DEFAULT_IMPORT_RE)[:_SIGN_MAX_EXTRA]
        bodies = await fetch_all(cands)
        for u in cands:
            if _is_signing_text(bodies.get(u)):
                return u, bodies[u]
        # ③ 한 단계 아래로
        level = [x for x in links(texts, _STATIC_IMPORT_RE) if x not in seen][:max(0, limit - len(seen))]
        if not level:
            break
        seen.update(level)
    raise RuntimeError("x-web 서명 코드를 찾지 못했습니다 (받은 청크 %d · 실패 %d)"
                       % (stats["loaded"], stats["failed"]))


class _Transaction:
    """
    X-Client-Transaction-Id 서명기.

    실제 계산은 xclienttransaction 이 한다. 여기서는 '초기화가 실패해도 앱이
    멈추지 않게' 감싸는 일만 한다 — 서명이 없으면 X 가 막을 수는 있어도,
    앱이 예외로 죽어 버리는 것보다는 낫다.
    """

    def __init__(self):
        self._inner = None
        self.ready = False
        self.reason = "아직 초기화하지 않았습니다"
        # ★ 세션이 로그아웃인지(P1) — ready 줄과 메인 루프(P3)가 보고 '다시 로그인하세요' 로 가린다. 모르면 None.
        self.session_state = None

    async def _bootstrap_from_jf(self, http: httpx.AsyncClient, headers: dict):
        """쿠키 없는 별도 클라이언트로 https://x.com/i/jf/ 를 받아 '한 빌드'의 서명 재료를 모두 가져온다(r57 P1).
        ★ 세션 쿠키가 x.com/i/jf · abs.twimg.com 로 새면 안 된다 — 빈 쿠키통의 새 클라이언트라야 Cookie 헤더가 안 나간다.
          (본 client.http 에는 .x.com 쿠키가 담겨 httpx 가 저절로 붙인다.)
        ★ UA·Accept-Language 만 넘긴다. 전송기(연결 풀)는 본 클라이언트와 나눠 쓰되 close 하지 않는다
          — close 하면 본 클라이언트의 전송기까지 닫힌다.
        ★ meta·loading-x-anim·ondemand.s id/hash·지표를 모두 이 한 응답에서 뽑는다 — 빌드끼리 키와 지표를 섞지 않는다.
        근거: /i/jf/ 로 받은 main.js 는 로그인 home 의 것과 바이트 동일(md5 7620cc60…). gallery-dl·Lqm1 PR#24·twitter-cli PR#106 가 같은 방식."""
        import bs4
        from x_client_transaction.utils import get_ondemand_file_url
        jf_headers = {
            "User-Agent": headers.get("User-Agent", DEFAULT_UA),
            "Accept-Language": headers.get("Accept-Language", "en-US,en;q=0.9"),
        }
        transport = getattr(http, "_transport", None)
        jf = httpx.AsyncClient(transport=transport, follow_redirects=True) if transport is not None \
            else httpx.AsyncClient(follow_redirects=True)
        resp = await jf.get("https://x.com/i/jf/", headers=jf_headers)
        html = resp.text
        soup = bs4.BeautifulSoup(resp.content, "html.parser")
        # ★ 오늘의 길: /i/jf/ 가 아직 옛(responsive-web) 화면이면 ondemand.s 를 그대로 쓴다.
        if not _is_xweb(html):
            try:
                od_url = get_ondemand_file_url(response=soup)
            except Exception:
                od_url = None
            if od_url:
                od = await jf.get(od_url, headers=jf_headers)
                if od.status_code == 200:
                    return soup, od.text, od_url.rsplit("/", 1)[-1]
                raise RuntimeError(f"/i/jf/ 의 ondemand.s 를 못 받았습니다 (HTTP {od.status_code})")
            # x-web 도 아니고 ondemand.s 지도도 없다(404 · 빈 화면 · 막힘) — x-web 찾기로 넘기면 '스크립트 없음' 이라는
            #   엉뚱한 까닭이 남는다. 까닭은 데몬의 ready 줄(tid_reason)로 C++ 기록·자가 수리 판단까지 가므로 진짜 원인을 적는다.
            raise RuntimeError(f"/i/jf/ 에 서명 재료(ondemand.s 지도)가 없습니다 (HTTP {resp.status_code})")
        # ★ 곧 깨질 진리: /i/jf/ 마저 x-web 이 된 날 — 입구 스크립트의 정적 import 를 따라가 서명 청크를 찾는다(r57 P12).
        #   서명 틀(loading-x-anim svg)은 이 x-web 화면에 그대로 있어 _fixed_ct_class 가 쓴다.
        chunk_url, chunk_text = await find_xweb_signing_script(jf, html, jf_headers)
        return soup, chunk_text, chunk_url.rsplit("/", 1)[-1]

    async def init(self, http: httpx.AsyncClient, headers: dict) -> bool:
        try:
            from x_client_transaction.utils import get_ondemand_file_url
        except ImportError as e:
            self.reason = f"xclienttransaction 이 없습니다 ({e})"
            return False
        self.session_state = None
        try:
            import bs4
            from x_client_transaction.utils import get_migration_url, get_migration_form

            # ★ 그냥 https://x.com 을 받으면 안 된다. 실측: 앱 껍데기가 아니라
            #   이관(migration) 안내 페이지가 와서 ondemand.s 를 못 찾았다
            #   (AttributeError: 'NoneType' object has no attribute 'group').
            #   라이브러리의 동기용 handle_x_migration 과 같은 순서를 비동기로 따라간다:
            #     /home 을 받고 → meta refresh 가 있으면 따라가고 → 이관 폼이 있으면 제출한다.
            resp = await http.get("https://x.com/home", headers=headers, follow_redirects=True)
            soup = bs4.BeautifulSoup(resp.content, "html.parser")

            m = get_migration_url(response=soup)
            if m:
                resp = await http.get(m.group(0), headers=headers, follow_redirects=True)
                soup = bs4.BeautifulSoup(resp.content, "html.parser")

            form = get_migration_form(response=soup)
            if form:
                resp = await http.request(form["method"], form["url"],
                                          data=form["data"], headers=headers,
                                          follow_redirects=True)
                soup = bs4.BeautifulSoup(resp.content, "html.parser")

            home_html = resp.text

            # ★ P1: 쿠키 붙인 화면이 로그아웃이면 표시한다(긁기·재초기화를 낭비하지 않게 — P3 가 본다).
            if _is_logged_out(home_html):
                self.session_state = "logged_out"

            # ★ P1: ondemand.s 지도를 못 찾거나(=get_ondemand_file_url 이 터짐) HTML 이 x-web 이면
            #   쿠키 없는 /i/jf/ 로 물러선다. /i/jf/ 는 로그아웃 화면이지만 responsive-web main.js·ondemand.s 를 그대로 싣는다.
            need_jf = _is_xweb(home_html)
            od_url = None
            if not need_jf:
                try:
                    od_url = get_ondemand_file_url(response=soup)
                except Exception:
                    need_jf = True   # 지도 없음(NoneType.group) — x-web 이거나 바뀐 껍데기

            if need_jf or not od_url:
                soup, od_text, od_name = await self._bootstrap_from_jf(http, headers)
                src = "/i/jf/"
            else:
                od = await http.get(od_url, headers=headers)
                if od.status_code != 200:
                    raise RuntimeError(f"ondemand.s 를 못 받았습니다 (HTTP {od.status_code})")
                od_text, od_name, src = od.text, od_url.rsplit("/", 1)[-1], "x.com/home"

            # ★ P2: 하위 클래스로 서명기를 만든다(틀린 프레임을 조용히 고르지 않게).
            inner = _fixed_ct_class()(home_page_response=soup, ondemand_file_response=od_text)

            # ★ P2: 빌드 뒤 지표가 정확히 4개(row 1 + 3)인지 확인 — 아니면 ready=False(틀린 서명 대신 멈춘다).
            n_idx = 1 + len(inner.key_bytes_indices)
            if n_idx != 4:
                self.ready = False
                self.reason = f"unexpected ondemand layout ({n_idx} indices)"
                return False

            self._inner = inner
            self.ready = True
            _lo = " · 세션 로그아웃" if self.session_state == "logged_out" else ""
            self.reason = f"준비됨 ({od_name}, via {src}){_lo}"
            return True
        except Exception as e:
            self.reason = f"초기화 실패: {type(e).__name__}: {e}"
            return False

    def generate_transaction_id(self, method: str = "GET", path: str = "", **kw) -> str:
        if not self._inner:
            # 서명 없이 보낸다. 막히면 막히는 대로 오류가 보인다 — 조용히 죽지는 않는다.
            return ""
        try:
            return self._inner.generate_transaction_id(method=method, path=path)
        except Exception:
            return ""


class Client:
    """
    twitter_daemon.py 가 twikit.Client 에게 기대하는 것만 제공한다.

    일부러 좁게 만들었다. 넓게 만들면 '두 번째 twikit' 이 될 뿐이고,
    여기서 필요한 것은 일곱 개뿐이다.
    """

    def __init__(self, language: str = "en-US", user_agent: str | None = None,
                 proxy: str | None = None, timeout: float = 30.0,
                 client_hints: dict | None = None):
        # ★ UA 와 클라이언트 힌트(sec-ch-ua 계열)는 짝이 맞아야 한다. 진짜 Chrome 은 모든 요청에 둘 다 보낸다.
        if user_agent:
            self._user_agent, self._client_hints = user_agent, dict(client_hints or {})
        else:
            self._user_agent, self._client_hints = default_identity()
        self._language = language
        self._cookies = {}
        self.client_transaction = _Transaction()

        transport = httpx.AsyncHTTPTransport(retries=3, proxy=proxy) if proxy \
            else httpx.AsyncHTTPTransport(retries=3)
        self.http = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(timeout, connect=15.0, read=timeout, write=15.0, pool=10.0),
            follow_redirects=True,
        )

    # ── twikit 이 갖고 있던 이름들 ──────────────────────────────────
    @property
    def _base_headers(self) -> dict:
        h = {
            "authorization": BEARER,
            "content-type": "application/json",
            "X-Twitter-Auth-Type": "OAuth2Session",
            "X-Twitter-Active-User": "yes",
            "Referer": "https://x.com/",
            "User-Agent": self._user_agent,
            "Accept-Language": self._language,
            "X-Twitter-Client-Language": self._language,
        }
        if self._client_hints:
            # x.com 페이지가 x.com/i/api 를 부르는 XHR 과 같은 모양
            h.update(self._client_hints)
            h.update({"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"})
        if self._cookies.get("ct0"):
            h["x-csrf-token"] = self._cookies["ct0"]
        return h

    def set_cookies(self, cookies: dict, clear_cookies: bool = False):
        if clear_cookies:
            self._cookies = {}
            self.http.cookies.clear()
        self._cookies.update(cookies)
        for k, v in cookies.items():
            # 도메인을 명시한다. 안 하면 httpx 가 중복 쿠키를 만들어 CookieConflict 가 난다
            # — 데몬이 httpx.Cookies.get 을 원숭이 패치하던 바로 그 문제다.
            self.http.cookies.set(k, v, domain=".x.com")

    async def get(self, url: str, **kw):
        return await self.request("GET", url, **kw)

    async def post(self, url: str, **kw):
        return await self.request("POST", url, **kw)

    async def request(self, method: str, url: str, *, params=None, headers=None,
                      json=None, data=None, raise_exception: bool = True, **kw):
        """(파싱된 본문, 응답) 을 돌려준다 — twikit 의 반환 모양 그대로."""
        hdr = dict(headers) if headers else dict(self._base_headers)
        hdr.setdefault("x-csrf-token", self._cookies.get("ct0", ""))
        try:
            tid = self.client_transaction.generate_transaction_id(
                method=method, path=urlparse(url).path)
            if tid:
                hdr["x-client-transaction-id"] = tid
        except Exception:
            pass

        resp = await self.http.request(method, url, params=params, headers=hdr,
                                       json=json, data=data, **kw)
        try:
            body = resp.json()
        except Exception:
            body = resp.text

        if raise_exception and resp.status_code >= 400:
            msg = body
            if isinstance(body, dict) and body.get("errors"):
                first = body["errors"][0]
                msg = first.get("message") or first
            raise RuntimeError(f"X HTTP {resp.status_code}: {str(msg)[:300]}")
        return body, resp

    async def aclose(self):
        try:
            await self.http.aclose()
        except Exception:
            pass
