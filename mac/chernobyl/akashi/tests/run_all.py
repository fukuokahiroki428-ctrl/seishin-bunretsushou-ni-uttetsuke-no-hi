#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""기능 시험 — 격리 사본으로 기능을 실제로 돌려 보는 시험들을 차례로 돌리고 표로 알린다(약 8분).

    python3 akashi/tests/run_all.py                         # 일곱 가지 모두
    python3 akashi/tests/run_all.py --only crawl,viewer     # 고른 것만
    python3 akashi/tests/run_all.py --app <다른 판.app>     # build/ 대신 그 앱으로(옛 판과 견줄 때)
    python3 akashi/tests/run_all.py -v                      # 시험마다 전체 출력
    python3 akashi/tests/run_all.py --intel                 # 인텔판(build-x86_64/)을 로제타 사본으로 — 포트 9354 · 재료 akashi-tests-x86_64

시험(차례대로):
  capture_cleanup  캡처 Chrome 정리가 이 앱 데이터 폴더의 것만 끄는가(앱 시작 · 좀비 정리 단추 · 진단 수)
  quit_during_hotfix  고침 꾸러미 확인이 도는 사이 꺼도 깨끗이 끝나는가(정상 종료 줄 · 충돌 보고서 없음 · TLS 미리 준비)
  viewer           '옛 트위터로 보기' — 계정 목록 · 계정별 화면 · 다시 누르면 바뀐 것만 · 번들에 .pyc 없음
  resume           이어받기 — 유튜브 오디오/동영상 장부 · 받는 도중 죽어도 잘린 파일 없음
  youtube_layout   유튜브 · 니코동 '저장 방식' — 채널별 폴더 / 폴더 없이 바로(파일 이름 · _complete · 엑셀)
  youtube_complete 유튜브 · 니코동 '끝나면 _complete 만 남기기' — 받은 폴더 비우기 · 자막/댓글 옮기기 · 장부 · 엑셀 줄 잇기
  crawl            크롤러 — 끝까지 · 중간에 멈춤 · 그림 받는 도중 멈춤 세 번
  unit_xweb        X 웹규격 — 서명 부트스트랩이 /i/jf/ 로 물러섬 · x-web 감지 · 로그아웃 · 낡은 해시 교체(앱 없이 · 가짜 httpx)
  unit_daemon      데몬 단위 — GraphQL GET→POST 되묻기와 기억 · ReplaceEntry 커서 · 정지 계정 · 레이트 리밋 머리 · 해시 캐시(앱 없이)
  unit_intel_build 인텔 빌드 — 인텔판 요구사항 사본(cryptography 48.0.1) · 판 게이트 · pip 표지 맞춤 · DMG 고르기(앱 없이)
  unit_intel_src   인텔 소스 — objc_msgSend_stret 가드 · 런타임 내려받기 arch · pip 제약(앱 없이)
  unit_arch        판 게이트 — 번들의 모든 Mach-O 가 고른 arch 를 담고 minos 가 바닥 아래인지(앱 없이)
  unit_organize    정리 단위 — 수집기마다 저장 모양(트위터 · 블루스카이 · 디스코드 · 픽시브 · 팬박스 · 인스타)을 찾는가 · 까닭(why)(앱 없이)
  early_stop       일찍 멈춤 · 엑셀 칸 — 트위터 수집기를 가짜 X 에 대고(표시 · top · 두 줄 · 대화 묶음 · 최대 수 · 좋아요 · 북마크)
  period_walk      기간 수집 — 한 달을 빠짐없이(바쁜 날 · 기간 안의 공백 · 리포스트) · 새 글만 · 정지 계정(가짜 X)
  media_coverage   글 갈래 — 대체 글 · 카드 · 아티클 · 인용 안 그림 · HLS 영상 · 실패한 그림 다시 받기 · 팔로워 목록 보존(가짜 X)
  naikakukai       内閣会 '받을 때 옵션' — 화면에서 고른 옵션 · 대상별 옵션대로 받는가 · 설정에 남는가(가짜 X)
  singlefile       SingleFile 캡처 — 오류 화면 저장 안 함 · 지연 그림 · 다른 출처 · CSP

종료 코드: 0 모두 통과 · 1 실패한 시험이 있음 · 2 돌릴 수 없음(빌드 없음 · 사본이 안 뜸 · 옛 판인데 사용자 앱이 수집 중)

★ inspect_all.py 와 무엇이 다른가
  inspect_all 은 화면을 대 보는 정기 점검(약 3분)이고, 이쪽은 기능을 실제로 돌린다 — 시험 사이트를 크롤하고, 실제 Chrome 으로
  캡처하고, 받는 도중 앱을 죽인다. 시험마다 사본을 새로 띄우고(--wipe) 끝나면 지운다. 그래서 이미 떠 있는 사본(같은 포트)은
  꺼진다 — 다른 일에 쓰던 사본이 있으면 끝낸 뒤에 돌리거나 AKASHI_PORT 로 포트를 달리한다.
★ 재료는 어디에
  시험 사이트 · 가짜 보관 폴더 · 실패했을 때 볼 사본 기록(*_app.log)은 $TMPDIR/akashi-tests(AKASHI_TEST_DIR)에 매번 새로 만든다.
  저장소에는 시험 코드만 둔다.
★ --intel — 인텔판은 사용자 앱과 번들 ID 가 같아 이 맥에 설치하지 않고 격리 사본으로만(로제타) 돌린다. 애플 실리콘판 시험과
  같이 돌아도 부딪히지 않게 포트(AKASHI_PORT 9354 · 캡처 Chrome 19623~)와 재료 폴더(AKASHI_TEST_DIR)를 따로 쓴다.
  로제타 아래에서도 arm64 를 담은 자식은 네이티브로 뜨니, 이 시험이 통과해도 Ventura 에서 도는지는 arch_gate.py 가 본다.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _common as C  # noqa: E402
from lib import arch, paths  # noqa: E402

TESTS = ["unit_common", "unit_daemon", "unit_xweb", "unit_organize", "unit_intel_build", "unit_intel_src", "unit_arch", "cookie_refresh", "capture_cleanup", "quit_during_hotfix", "viewer", "resume", "youtube_layout", "youtube_complete", "crawl", "crawl_record", "organize", "targets", "early_stop", "deep_walk", "period_walk", "media_coverage", "naikakukai", "proxy_exit", "jst_time", "python_swap", "singlefile"]
LABEL = {"unit_common": "공통 단위", "unit_daemon": "데몬 단위", "unit_xweb": "X 웹규격", "unit_organize": "정리 단위", "unit_intel_build": "인텔 빌드", "unit_intel_src": "인텔 소스", "unit_arch": "판 게이트", "cookie_refresh": "쿠키 갱신", "capture_cleanup": "캡처 정리", "quit_during_hotfix": "끄기", "viewer": "옛 트위터", "resume": "이어받기", "youtube_layout": "저장 방식", "youtube_complete": "_complete 만", "crawl": "크롤러", "crawl_record": "끝까지 기록", "organize": "정리하기", "targets": "대상 목록", "early_stop": "일찍 멈춤", "deep_walk": "창립일까지", "period_walk": "기간 수집", "media_coverage": "글 갈래", "naikakukai": "内閣会 옵션", "proxy_exit": "프록시 출구", "jst_time": "일본 시간", "python_swap": "파이썬 교체", "singlefile": "SingleFile"}


def run(name: str, verbose: bool, env: dict, timeout: int = 1200):
    t0 = time.time()
    log = C.work_dir() / (name + ".log")
    try:
        r = subprocess.run([sys.executable, str(HERE / (name + ".py"))], capture_output=True, text=True, timeout=timeout, env=env)
        out, code = (r.stdout or "") + (r.stderr or ""), r.returncode
    except subprocess.TimeoutExpired as e:
        out, code = ((e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")) \
            + "\n시간 초과(%ds)" % timeout, 1
        subprocess.run([sys.executable, str(C.AKASHI / "iso.py"), "--port", env.get("AKASHI_PORT") or str(C.PORT), "stop", "--wipe"],
                       capture_output=True)
    log.write_text(out, encoding="utf-8")
    lines = [ln for ln in out.splitlines() if ln.strip()]
    passed = sum(1 for ln in lines if ln.lstrip().startswith("✔"))
    failed = [ln.strip() for ln in lines if ln.lstrip().startswith("✘")]
    drops = [ln.strip() for ln in lines if ln.lstrip().startswith("⚠ CDP")]   # 통과했어도 — 다시 붙어 이어 간 일(_common.page)
    if verbose:
        print("\n".join("    │ " + ln for ln in lines))
    elif failed or code not in (0, 1):
        print("\n".join("    │ " + ln for ln in (failed or lines[-6:]) + drops))
    elif drops:
        print("\n".join("    │ " + ln for ln in drops))
    verdict = next((ln.strip() for ln in reversed(lines) if ln.strip() in ("통과", "실패")), "")
    last = failed[0] if failed else (verdict or (lines[-1].strip() if lines else ""))
    return code, passed, len(failed), last, time.time() - t0


def main() -> int:
    ap = argparse.ArgumentParser(description="기능 시험 — 격리 사본으로 기능을 실제로 돌려 본다")
    ap.add_argument("--only", help="고른 시험만(쉼표로) — " + ",".join(TESTS))
    ap.add_argument("--app", help="build/ 대신 이 앱으로(.app)")
    ap.add_argument("--intel", action="store_true", help="인텔판(build-x86_64/ 의 앱)을 로제타 사본으로 · 포트 9354 · 재료 폴더 따로")
    ap.add_argument("-v", "--verbose", action="store_true", help="시험마다 전체 출력")
    a = ap.parse_args()

    names = TESTS
    if a.only:
        names = [n.strip() for n in a.only.replace(" ", ",").split(",") if n.strip()]
        bad = [n for n in names if n not in TESTS]
        if bad:
            print("모르는 시험: %s (있는 것: %s)" % (", ".join(bad), ", ".join(TESTS)))
            return 2
    port = C.PORT
    if a.intel:
        # ★ 포트 · 재료 폴더를 애플 실리콘판 시험과 따로 — 사람이 AKASHI_PORT · AKASHI_TEST_DIR 을 주었으면 그것
        if not os.environ.get("AKASHI_PORT"):
            port = 9354                                              # iso.INTEL_PORT
        if not os.environ.get("AKASHI_TEST_DIR"):
            os.environ["AKASHI_TEST_DIR"] = str(Path(tempfile.gettempdir()) / "akashi-tests-x86_64")
    env = dict(os.environ, AKASHI_PORT=str(port))
    if a.app or a.intel:
        app = Path(a.app).resolve() if a.app else paths.find_build_app("x86_64")
        if app is None:
            print("인텔판 빌드가 없습니다 — mac/chernobyl 에서 ./build-x86_64.sh 부터")
            return 2
        if not paths.is_our_app(app):
            print("한이시키 번들이 아닙니다: " + paths.short(app))
            return 2
        env["AKASHI_TEST_APP"] = str(app)
        env["AKASHI_ISO_APP"] = str(app)      # ★ 시험이 iso.py start 를 바로 부를 때도(--app 없이) 같은 번들로
        if arch.edition(app) == "x86_64" and not arch.rosetta_ok():
            print("인텔판인데 이 맥에 로제타가 없습니다 — 돌릴 수 없음")
            return 2
    app = Path(env["AKASHI_TEST_APP"]) if (a.app or a.intel) else paths.find_build_app()
    if app is None:
        print("빌드가 없습니다 — mac/chernobyl 에서 ./build.sh 부터")
        return 2
    print("시험할 앱: %s  %s · 재료: %s%s" % (paths.short(app), paths.version_of(app), paths.short(C.work_dir()),
          (" · 인텔판 · 포트 %d" % port) if arch.edition(app) == "x86_64" else ""), flush=True)
    warn = C.env_warning()                 # 덮개 닫힘 · DarkWake — 시험마다 다시 찍히지만 맨 위에 한 번 더(_common 의 ★ 왜 덮개를 보나)
    if warn:
        print(warn, flush=True)

    rows = []
    try:
        for n in names:
            print("… %s (%s.py)" % (LABEL[n], n), flush=True)
            rows.append((n,) + run(n, a.verbose, env))
    except KeyboardInterrupt:
        subprocess.run([sys.executable, str(C.AKASHI / "iso.py"), "--port", str(port), "stop", "--wipe"], capture_output=True)
        rows.append(("(멈춤)", 2, 0, 0, "사용자가 멈춤(Ctrl-C)", 0))

    print("\n  %-11s %-6s %5s %5s  %s" % ("시험", "결과", "판정", "초", "마지막 줄 / 첫 실패"))
    for n, code, passed, failed, last, secs in rows:
        mark = {0: "통과", 1: "실패", 2: "못 돎"}.get(code, "실패(%d)" % code)
        print("  %-11s %-6s %5s %5.0f  %s" % (LABEL.get(n, n), mark, "%d/%d" % (passed, passed + failed), secs, last[:100]))
    bad = [r for r in rows if r[1] != 0]
    print(("\n통과 — 기능 시험 %d가지 모두" % len(rows)) if not bad else
          "\n문제 %d건 — %s (기록: %s/<이름>.log)" % (len(bad), ", ".join(LABEL.get(r[0], r[0]) for r in bad), paths.short(C.work_dir())))
    return 0 if not bad else (2 if all(r[1] == 2 for r in bad) else 1)


if __name__ == "__main__":
    sys.exit(main())
