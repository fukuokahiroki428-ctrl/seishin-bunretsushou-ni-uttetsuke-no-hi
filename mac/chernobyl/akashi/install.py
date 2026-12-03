#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""빌드를 설치본에 올리기 — build/ 의 앱을 사용자가 쓰는 자리의 앱 위에 덮는다. 묻고 한다.

    python3 akashi/install.py --dry-run     # 무엇을 할지만
    python3 akashi/install.py               # 한 단계씩 묻고
    python3 akashi/install.py --to /경로/앱.app --open
    python3 akashi/install.py --to ~/Applications/ハンイシキ.app   # 아직 없는 자리면 새로 놓는다(ditto)
    python3 akashi/install.py --when-closed --open   # 수집 중이면 닫지 않고, 사람이 닫는 대로 덮고 연다(기본 180분까지)

★ 순서와 까닭
  1. 빌드본 서명 확인(codesign --verify --deep --strict) — 깨진 번들을 올리면 macOS 가 소리 없이 죽인다.
     빌드가 아직 도는 중(build/.build.lock)이면 멈춘다 — 반쯤 된 번들을 올리게 된다.
  2. 설치본이 켜져 있으면 '닫아도 됩니까?' 묻고, osascript 로 곱게 닫는다(경로로 지목 — 이름이 아니다).
     켠 채로 덮으면 실행 중인 파일이 바뀌어 SIGBUS(KERN_MEMORY_ERROR)로 죽는다 — 충돌 보고서
     (crash_report.py)에 실제로 세 번 남아 있다. 30초 안에 안 닫히면 멈추고 알린다. 죽이지 않는다.
  3. rsync -a --delete 로 덮는다. 대상이 .app 이고 우리 번들(번들 식별자)일 때만 — 엉뚱한 폴더를
     '--delete' 로 비우는 일을 막는다.
  4. 설치본 서명 확인, 원하면 연다.
★ 판이 이 맥과 맞지 않으면 아예 하지 않는다 — 인텔판(실행 파일이 x86_64 만 담은 번들 · build-x86_64/)을 애플 실리콘 맥에 올리면
  번들 ID 가 같아 사용자가 쓰는 애플 실리콘 앱을 덮는다(로제타로 느리게 돌고, macOS 27 뒤엔 아예 안 돈다). 인텔판 시험은
  iso.py start --intel(격리 사본), 인텔 맥에는 DMG 로. 거꾸로 애플 실리콘판을 인텔 맥에 올리는 것도 막는다('Bad CPU type').
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import arch, paths, proc  # noqa: E402
from lib.seal import seal_state, describe  # noqa: E402


def ask(q: str, yes: bool) -> bool:
    if yes:
        print(q + " → 예(--yes)")
        return True
    try:
        return input(q + " (y/N) ").strip().lower() in ("y", "yes", "ㅇ", "예", "네")
    except EOFError:
        return False


def codesign_ok(app: Path) -> tuple:
    r = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], capture_output=True, text=True)
    if r.returncode:
        return False, (r.stderr or r.stdout).strip().splitlines()[-1:]
    # ★ ad-hoc 빌드를 올리면 앱의 신원이 바뀌어 macOS 가 권한(TCC)을 초기화한다(인증서 만료 · 없음)
    d = subprocess.run(["codesign", "-dvv", str(app)], capture_output=True, text=True)
    if "Signature=adhoc" in (d.stderr or "") + (d.stdout or ""):
        return False, ["ad-hoc 서명 — 인증서를 갱신하고 다시 빌드하십시오"]
    return True, []


def running_pids(app: Path) -> list:
    return proc.pids_for_exe(paths.exe_of(app))


def quit_gracefully(app: Path, wait: float = 30.0) -> bool:
    # 경로로 지목한다 — 같은 번들 식별자를 가진 빌드본·격리 사본이 떠 있어도 이 설치본만 닫힌다.
    script = 'tell application (POSIX file "%s" as text) to quit' % str(app).replace('"', '\\"')
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=40)
    except subprocess.TimeoutExpired:
        # ★ 수집 중이면 앱이 '수집이 진행 중입니다. 종료하시겠습니까?'(기본 '아니오')를 묻고, 답이 날 때까지 Apple 이벤트가
        #   돌아오지 않는다(2026-11-27 — 예전엔 여기서 TimeoutExpired 로 죽었다). 창은 그대로 남는다 — 사람이 답한다.
        print("앱이 40초 안에 답하지 않았습니다 — 앱에 '수집이 진행 중입니다. 종료하시겠습니까?' 창이 떠 있을 수 있습니다(앱에서 답하십시오)")
    end = time.time() + wait
    while time.time() < end:
        if not running_pids(app):
            return True
        time.sleep(0.5)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="빌드를 설치본에 올리기 — 단계마다 묻는다")
    ap.add_argument("--to", help="설치본 .app (기본: 찾은 설치본이 하나일 때 그것)")
    ap.add_argument("--build", help="올릴 빌드 .app (기본: mac/chernobyl/build 의 앱 · 인텔 맥이면 build-x86_64 의 앱)")
    ap.add_argument("--dry-run", action="store_true", help="무엇을 할지만 보인다")
    ap.add_argument("--yes", action="store_true", help="묻지 않고 한다(켜 둔 앱 닫기 포함 — 조심)")
    ap.add_argument("--open", action="store_true", help="다 되면 연다")
    ap.add_argument("--when-closed", type=float, nargs="?", const=180.0, metavar="분",
                    help="켜 둔 설치본을 닫지 않고, 사람이 닫을 때까지(기본 180분) 기다렸다가 덮는다 — 수집 중일 때")
    a = ap.parse_args()

    # ★ 기본 빌드는 이 맥의 하드웨어에 맞는 판 — 애플 실리콘이면 예전처럼 build/, 인텔 맥이면 build-x86_64/.
    #   판이 어긋난 번들(--build 로 준 것)은 바로 아래 판 확인이 거절한다.
    host_arm = arch.host_is_arm64()
    src = Path(a.build).resolve() if a.build else paths.find_build_app("arm64" if host_arm else "x86_64")
    if not src or not paths.is_our_app(src):
        print("올릴 빌드가 없습니다 — mac/chernobyl 에서 %s 부터" % ("./build.sh" if host_arm else "./build-x86_64.sh"))
        return 2
    # ★ 판 확인은 다른 무엇보다 먼저(--dry-run 이어도) — 하드웨어는 sysctl 로 본다(로제타 아래 파이썬이어도 애플 실리콘을 안다)
    ed = arch.edition(src)
    if ed == "x86_64" and host_arm:
        print("인텔판(x86_64 전용) 빌드입니다 — 이 맥(애플 실리콘)에는 설치하지 않습니다: 번들 ID 가 같아 쓰는 앱을 덮습니다.\n"
              "  시험은 python3 akashi/iso.py start --intel (격리 사본) · 인텔 맥에는 DMG 로")
        return 2
    if ed == "arm64" and not host_arm:
        print("애플 실리콘판(arm64 전용) 빌드입니다 — 이 인텔 맥에서는 돌지 않아 설치하지 않습니다(인텔판은 build-x86_64.sh)")
        return 2
    # ★ 잠금은 그 번들의 빌드 폴더에 — build.sh 는 build/.build.lock, build-x86_64.sh 는 build-x86_64/.build.lock (doctor 와 같은 규칙).
    #   예전처럼 build/.build.lock 도 늘 본다(--build 로 다른 자리를 줘도 애플 실리콘판 동작은 그대로).
    for lock in dict.fromkeys((paths.CHERNOBYL / "build" / ".build.lock", src.parent / ".build.lock")):
        if lock.exists():
            print("빌드가 아직 도는 중입니다(%s/.build.lock) — 끝난 뒤에 다시" % lock.parent.name)
            return 2
    if a.to:
        dst = Path(a.to).resolve()
    else:
        found = paths.find_installed_apps()
        # 예비본(예: 이름_0907.app)을 곁에 두는 일이 많다 — 여럿이면 빌드본과 이름이 같은 것 하나를 고른다
        live = paths.running_apps()
        same = [f for f in found if f.name == src.name]
        if len(found) > 1 and len(live) == 1:
            # 켜져 있는 것이 사용자가 쓰는 설치본이다 — 이름이 같은 예비본보다 먼저
            print("설치본이 %d개 — 지금 켜져 있는 %s 을(를) 고릅니다(다른 것은 --to)" % (len(found), paths.short(live[0])))
            found = live
        elif len(found) > 1 and len(same) == 1:
            print("설치본이 %d개 — 빌드본과 이름이 같은 %s 을(를) 고릅니다(다른 것은 --to)" % (len(found), same[0].name))
            found = same
        if len(found) != 1:
            print("설치본을 %s — --to 로 정해 주십시오%s" % ("찾지 못했습니다" if not found else "여럿 찾았습니다",
                  "".join("\n  " + paths.short(f) for f in found)))
            return 2
        dst = found[0].resolve()
    # 새 자리에 처음 놓기 — 대상이 아예 없고(파일 · 폴더 · 깨진 링크 모두 없음) 부모 폴더가 있을 때만.
    #   이미 무엇이 있으면 지금처럼 '우리 번들' 일 때만 덮는다(엉뚱한 폴더를 --delete 로 비우지 않게).
    fresh = dst.suffix == ".app" and not dst.exists() and not dst.is_symlink() and dst.parent.is_dir()
    if not fresh and (dst.suffix != ".app" or not paths.is_our_app(dst)):
        print("대상이 한이시키 번들이 아닙니다 — 덮지 않습니다: " + paths.short(dst)
              + ("" if dst.parent.is_dir() else " (부모 폴더가 없습니다)"))
        return 2
    if dst == src.resolve():
        print("빌드본과 설치본이 같은 자리입니다")
        return 2

    ok, why = codesign_ok(src)
    pids = [] if fresh else running_pids(dst)
    print("빌드본  %s  %s  서명 %s" % (paths.short(src), paths.version_of(src), "맞음" if ok else "틀림 " + " ".join(why)))
    if fresh:
        print("설치본  %s  (새로 놓음 — 아직 없음)" % paths.short(dst))
    else:
        print("설치본  %s  %s  %s" % (paths.short(dst), paths.version_of(dst), "켜져 있음(PID %s)" % pids if pids else "꺼져 있음"))
    if not ok:
        print("빌드본 서명이 틀려 올리지 않습니다 — ./build.sh 를 다시(또는 verify_or_resign.sh)")
        return 1
    plan = (["닫히기를 기다리기(%g분 · 닫지 않음)" % a.when_closed if a.when_closed else "켜 둔 설치본을 묻고 곱게 닫기(osascript)"]
            if pids else []) + \
           ["ditto 빌드본 설치본(새로 놓기)" if fresh else "rsync -a --delete 빌드본/ 설치본/", "설치본 서명 확인"] + \
           (["열기"] if a.open else [])
    print("할 일: " + " → ".join(plan))
    if a.dry_run:
        print("--dry-run — 아무것도 하지 않았습니다")
        return 0

    if pids and a.when_closed:
        # ★ 닫지 않는다 — 수집이 끝나 사람이 닫을 때까지 기다린다(r52~r54 는 앱이 도는 중이라 설치하지 못했다).
        #   프로세스가 사라지면 앱의 마무리(aboutToQuit — 자식 정리 · 엑셀)도 끝난 것이다. 그 사이 다시 켜졌으면 덮지 않는다
        #   (켠 채로 덮으면 SIGBUS 로 죽는다).
        print("설치본이 켜져 있습니다 — 닫히기를 기다립니다(최대 %g분 · 닫지 않습니다)" % a.when_closed, flush=True)
        end = time.time() + a.when_closed * 60
        while running_pids(dst):
            if time.time() > end:
                print("%g분 안에 닫히지 않았습니다 — 설치하지 않았습니다" % a.when_closed)
                return 1
            time.sleep(5)
        time.sleep(5)
        if running_pids(dst):
            print("닫힌 뒤 곧 다시 켜졌습니다 — 덮지 않았습니다(다시 하십시오)")
            return 1
        print("닫혔습니다", flush=True)
        pids = []
        print("%s 빌드본으로 덮습니다(--when-closed)" % paths.short(dst), flush=True)
    elif pids:
        if not ask("켜 둔 한이시키(설치본)를 닫아도 됩니까? 하던 수집이 있으면 멈춥니다", a.yes):
            print("닫지 않았습니다 — 설치를 멈춥니다")
            return 1
        if not quit_gracefully(dst):
            print("30초 안에 닫히지 않았습니다 — 강제로 끄지 않습니다. 앱에서 직접 닫은 뒤 다시(--when-closed 면 닫히는 대로 덮습니다)")
            return 1
        print("닫았습니다")
    elif not ask("%s 빌드본으로 %s?" % (paths.short(dst), "새로 놓을까요" if fresh else "덮을까요"), a.yes):
        return 1

    if fresh:
        # ditto — 확장 속성 · 리소스 포크 · 링크를 그대로 옮겨 서명 봉인이 그대로 간다(Finder 복사와 같다)
        r = subprocess.run(["ditto", str(src), str(dst)], capture_output=True, text=True)
        if r.returncode != 0:
            print("ditto 실패(%d): %s" % (r.returncode, (r.stderr or "").strip()[-300:]))
            return 1
    else:
        r = subprocess.run(["rsync", "-a", "--delete", str(src) + "/", str(dst) + "/"], capture_output=True, text=True)
        if r.returncode != 0:
            print("rsync 실패(%d): %s" % (r.returncode, (r.stderr or "").strip()[-300:]))
            return 1
    # ★ rsync 는 내용이 같은 파일과 폴더를 건너뛰어 예전 설치본의 'Finder 정보' 표시가 남는다
    #   (Finder 로 복사한 앱이면 프레임워크 폴더마다 붙어 있다). 그것만으로 엄격 검사가 실패한다.
    #   지울 수 있는 것은 지우고, iCloud 폴더라 지울 수 없는 앱 폴더의 표시만 남으면 '맞음' 으로 본다(lib/seal.py).
    state, why = seal_state(dst, strip=True)
    print("%s — 설치본 %s · 서명 %s%s" % ("새로 놓음" if fresh else "덮음", paths.version_of(dst), describe(state),
                                       (" " + why) if state == "broken" else ""))
    if state == "broken":
        return 1
    if a.open:
        subprocess.run(["open", str(dst)])
        print("열었습니다")
    print("통과 — 설치 끝")
    return 0


if __name__ == "__main__":
    sys.exit(main())
