#!/usr/bin/env python3
"""Generate X-Client-Transaction-Id for Twitter API requests using twikit."""
import sys
import json
import asyncio

def _load_init_args():
    """자격증명을 받는다.
    ★ 예전에는 JSON 을 argv 로 받았다. macOS 에서 명령줄은 ps 로 같은 기계의 아무
      프로세스나 읽을 수 있어서 auth_token·ct0 가 그대로 노출됐다.
      이제 stdin 으로 받는다. 이 스크립트는 한 번 돌고 끝나므로 전부 읽으면 된다.
      argv 경로는 손으로 시험할 때를 위해 남겨 두되, 그 쓰임은 노출된다."""
    if len(sys.argv) >= 2 and sys.argv[1] == "--stdin-args":
        return json.loads(sys.stdin.read())
    if len(sys.argv) >= 2:
        return json.loads(sys.argv[1])
    print(json.dumps({"error": "init args required (--stdin-args)"}))
    sys.exit(1)


async def main():
    args = _load_init_args()
    auth_token = args["auth_token"]
    ct0 = args["ct0"]
    paths = args["paths"]  # list of API URL paths

    # ★ 앱 내장 x_session 을 먼저 쓴다(r57) — 이건 데몬이 못 뜰 때의 폴백이다. twikit 의 서명기 초기화는 옛 판
    #   (ondemand.s)만 알아 2026-11 의 새 x-web 판·로그아웃 화면에서 터진다. x_session 은 /i/jf/ 로 물러서고
    #   x-web 서명 청크까지 찾는다(데몬과 같은 길). 그래야 데몬이 못 떠도 이 폴백이 x-web 에서 살아남는다.
    using_shim = False
    try:
        from x_session import Client
        using_shim = True
    except Exception:
        try:
            from twikit import Client
        except ImportError:
            print(json.dumps({"error": "x_session · twikit 모두 없습니다"}))
            sys.exit(1)

    client = Client(language="en-US")
    client.set_cookies({
        "auth_token": auth_token,
        "ct0": ct0,
    })

    # Initialize client transaction (fetches homepage + ondemand JS)
    try:
        ct_headers = {
            'Accept-Language': 'en-US,en;q=0.9',
            'Cache-Control': 'no-cache',
            'Referer': 'https://x.com',
            'User-Agent': client._user_agent
        }
        ok = await client.client_transaction.init(client.http, ct_headers)
        # x_session 의 init 은 성공/실패를 bool 로 준다(twikit 은 None) — 실패면 까닭을 싣고 끝낸다
        if using_shim and ok is False:
            raise RuntimeError(getattr(client.client_transaction, "reason", "init 실패"))
    except Exception as e:
        print(json.dumps({"error": f"init failed: {str(e)}"}))
        sys.exit(1)

    # Generate transaction IDs for each path
    results = {}
    for path in paths:
        try:
            tid = client.client_transaction.generate_transaction_id(
                method="GET", path=path
            )
            results[path] = tid
        except Exception as e:
            results[path] = ""

    print(json.dumps(results))

if __name__ == "__main__":
    asyncio.run(main())
