#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""정적 아키텍처 게이트 — 번들 안 모든 실행 파일(Mach-O)이 그 판의 아키텍처를 담고, 최소 macOS 를 넘지 않는가. 읽기만 한다.

    python3 akashi/arch_gate.py build-x86_64/ハンイシキ.app --arch x86_64 --minos 13.0   # 인텔판(Ventura)
    python3 akashi/arch_gate.py build/ハンイシキ.app                                     # 판을 실행 파일로 알아서(arm64 면 minos 는 안 봄)
    python3 akashi/arch_gate.py --intel                                                  # build-x86_64/ 의 앱을 인텔판 규칙으로

★ 왜 정적으로 보나
  인텔판은 이 맥(애플 실리콘)에선 로제타로만 시험한다. 그런데 로제타 아래에서도 arm64 를 담은 자식 프로세스(도구 · Chrome ·
  파이썬)는 네이티브로 뜨고, minos 가 높은 dylib 도 macOS 27 에선 멀쩡히 적재된다 — 사본이 잘 돌아도 2014 MacBook Pro 의
  Ventura 에서는 'Bad CPU type' · 'dyld: Symbol not found' 로 멈출 수 있다. 그래서 파일 머리를 직접 읽어 본다.
★ 규칙은 build-x86_64.sh 가 부르는 갈래 A 의 arch_gate.sh 와 같다: 모든 Mach-O 에 맨 x86_64 슬라이스(x86_64h 만이면 없음) ·
  그 슬라이스의 minos ≤ 13.0 · 그 슬라이스의 의존 · rpath 가 빌드 맥 자리(/opt/homebrew · /usr/local/ · 이 사용자의 홈)를
  가리키지 않음. 여기에 Info.plist 의 LSMinimumSystemVersion ≤ 13.0(넘으면 Finder 가 '이 Mac 에서 열 수 없음')을 더 본다.
  arm64 판은 build.sh 처럼 arm64 만 본다(경로 검사 없음).
  인텔판은 perl 을 번들하지 않는다 — 이 맥의 /usr/bin/perl 은 minos 27 이라, 들어 있으면 여기서 걸린다.
★ 빌드의 게이트는 arch_gate.sh 그대로다 — 이 파일은 akashi(doctor · 손 점검)에서 같은 판정을 보는 거울이다. 빌드 스크립트가
  이것을 부르게 바꾸지 않는다(규칙 원본은 하나 — 한쪽을 고치면 다른 쪽과 tests/unit_arch.py 도 함께).

종료 코드: 0 통과 · 1 걸림 · 2 돌릴 수 없음(번들이 아님 등)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import arch, paths  # noqa: E402

INTEL_MINOS = "13.0"      # ★ macOS 13 Ventura — 인텔판을 돌릴 2014 MacBook Pro(OpenCore Legacy Patcher)에 깔린 판


def gate(app: Path, want: str, minos, plist: bool = True, limit: int = 40, out=print) -> int:
    r = arch.check(app, want, minos, plist=plist)
    label = "%s%s" % (want, (" · minos ≤ %s" % minos) if minos else "")
    out("=== 번들 안 모든 실행 파일이 %s 인지 — %s ===" % (label, paths.short(app)))
    for rel, got in r["missing"][:limit]:
        out("  ✗ %s: %s — %s 판으로 바꾸십시오" % (rel, got, want))
    if len(r["missing"]) > limit:
        out("  … %s 없는 것 %d개 더" % (want, len(r["missing"]) - limit))
    for rel, mo in r["too_new"][:limit]:
        out("  ✗ %s: minos %s > %s" % (rel, mo, minos))
    if len(r["too_new"]) > limit:
        out("  … minos 넘는 것 %d개 더" % (len(r["too_new"]) - limit))
    for rel, bp in r["bad_path"][:limit]:
        out("  ✗ %s: 빌드 맥의 경로를 가리킴 — %s" % (rel, bp))
    if len(r["bad_path"]) > limit:
        out("  … 빌드 맥 경로 %d개 더" % (len(r["bad_path"]) - limit))
    for rel, dg in r["dangling"][:limit]:
        out("  ✗ %s: 번들에 없는 의존 — %s" % (rel, dg))
    if len(r["dangling"]) > limit:
        out("  … 없는 의존 %d개 더" % (len(r["dangling"]) - limit))
    if r["plist_bad"]:
        out("  ✗ Info.plist LSMinimumSystemVersion %s > %s — 그 macOS 에서 열리지 않습니다" % (r["plist_min"], minos))
    bad = len(r["missing"]) + len(r["too_new"]) + len(r["bad_path"]) + len(r["dangling"]) + (1 if r["plist_bad"] else 0)
    if not r["files"]:
        out("✗ 실행 파일을 하나도 찾지 못했습니다 — 번들이 비었습니다")
        return 1
    if bad:
        out("✗ 걸린 것 %d개 — %s 없음 %d · minos 넘음 %d · 빌드 맥 경로 %d · 없는 의존 %d%s"
            % (bad, want, len(r["missing"]), len(r["too_new"]), len(r["bad_path"]), len(r["dangling"]),
               " · Info.plist" if r["plist_bad"] else ""))
        return 1
    out("  실행 파일 %d 개 모두 %s%s%s%s" % (r["files"], want,
        (" · minos 최대 %s" % r["top"]) if (minos and r["top"]) else "",
        (" · Info.plist 최소 %s" % r["plist_min"]) if (minos and r["plist_min"]) else "",
        " · 빌드 맥 경로 없음 · 번들 안 의존 모두 있음" if want.startswith("x86_64") else ""))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="정적 아키텍처 게이트 — 모든 Mach-O 의 아키텍처 · 최소 macOS")
    ap.add_argument("app", nargs="?", help=".app 번들 (--intel 이면 생략 — build-x86_64/ 의 앱)")
    ap.add_argument("--intel", action="store_true", help="build-x86_64/ 의 앱을 인텔판 규칙(x86_64 · minos ≤ %s)으로" % INTEL_MINOS)
    ap.add_argument("--arch", choices=("auto", "x86_64", "arm64"), default="auto",
                    help="담아야 할 아키텍처(기본 auto — 실행 파일로 판을 가린다)")
    ap.add_argument("--minos", help="넘으면 안 되는 최소 macOS (기본: x86_64 면 %s · arm64 면 보지 않음)" % INTEL_MINOS)
    ap.add_argument("--no-plist", action="store_true", help="Info.plist 의 LSMinimumSystemVersion 은 보지 않는다")
    ap.add_argument("--limit", type=int, default=40, help="걸린 것을 몇 줄까지 찍나")
    a = ap.parse_args()

    if a.app:
        app = Path(a.app).resolve()
    elif a.intel:
        app = paths.find_build_app("x86_64")
        if app is None:
            print("인텔판 빌드가 없습니다 — mac/chernobyl 에서 ./build-x86_64.sh 부터")
            return 2
    else:
        ap.error("번들(.app)을 주거나 --intel")
    if not app.is_dir() or not (app / "Contents").is_dir():
        print("번들이 아닙니다: " + paths.short(app))
        return 2
    want = a.arch
    if want == "auto":
        want = "x86_64" if (a.intel or arch.edition(app) == "x86_64") else "arm64"
    minos = a.minos or (INTEL_MINOS if want == "x86_64" else None)
    code = gate(app, want, minos, plist=not a.no_plist, limit=max(1, a.limit))
    print("통과" if code == 0 else "문제")
    return code


if __name__ == "__main__":
    sys.exit(main())
