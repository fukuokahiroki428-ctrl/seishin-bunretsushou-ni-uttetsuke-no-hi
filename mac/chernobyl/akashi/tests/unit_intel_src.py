#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""인텔판(x86_64 · Ventura) 소스 단위 시험 — 앱 · 네트워크 없음(약 10초).

    python3 akashi/tests/unit_intel_src.py

① requirements.txt 의 cryptography 표지가 환경마다 꼭 한 줄만 고르는가(인텔 맥은 49 미만 · 그 밖은 그대로).
   표지가 아직 없으면(갈래 A 를 합치기 전) 그 칸만 건너뛴다.
② Common.cpp 의 pip 제약(PIP_CONSTRAINT)이 실제 pip 에서 먹는가 — 빈칸 · 일본어가 든 경로를 file:// 주소로 넘겨
   cryptography 50 을 막고, 맞지 않는 표지 줄은 '무시' 로 지나간다. 날 경로는 pip 가 빈칸에서 쪼갠다(그래서 주소로 넘긴다).
   pip 는 이 기계의 파이썬으로 시험 폴더에 만든 venv 의 것(--no-index · --dry-run — 아무것도 받지도 깔지도 않는다).
③ 소스 모양 — objc_msgSend_stret 과 PIP_CONSTRAINT 는 x86_64 에서만 컴파일된다(애플 실리콘판 그대로).
④ 검토 2026-12 — codesign_app.sh 를 가짜 도구로 돌려 인증서 없는 맥에서 시험 서명(창)이 없는지 · SelfRepair 가 못 한 재서명을
   기억하는지 · make_dmg 가 lipo 없이 판을 가르고 못 읽으면 멈추는지 · release 가 올리기 전 DMG 안을 보는지.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _common as C  # noqa: E402

CHERNOBYL = HERE.parent.parent
REPO = CHERNOBYL.parent.parent
fails: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("  OK   " if ok else "  FAIL ") + what)
    if not ok:
        fails.append(what)


def constraint_body() -> str:
    """Common.cpp 의 제약 파일 내용(문자열 상수들을 이어 붙인 것)."""
    src = (CHERNOBYL / "src/core/Common.cpp").read_text(encoding="utf-8")
    m = re.search(r"static const QByteArray body =\s*((?:\"[^\"]*\"\s*)+);", src)
    if not m:
        return ""
    return "".join(re.findall(r"\"([^\"]*)\"", m.group(1))).replace("\\n", "\n")


def guarded(src: str, needle: str, guard: str) -> bool:
    """needle 이 나오는 자리마다 바깥 #if 갈래 중 하나가 guard 를 '참' 으로 담는가(간단한 전처리 깊이 추적).

    ★ #else 로 넘어가면 그 칸은 뒤집힌 조건이다(검토 L6) — 예전엔 #else 쪽(=애플 실리콘)으로 옮겨져도 통과했다.
      #elif 는 그 줄의 조건으로 바꾼다(#elif defined(__x86_64__) 는 인텔 갈래). !defined · #ifndef 는 참이 아니다.
    """
    def positive(frame: str) -> bool:
        if frame.startswith("!#ifndef"):          # #ifndef X … #else = X 일 때
            return guard in frame
        if frame.startswith("!"):
            return False
        if frame.startswith("#ifndef"):
            return False
        return guard in frame and not re.search(r"!\s*defined\s*\(?\s*" + re.escape(guard), frame)

    stack: list[str] = []
    for line in src.splitlines():
        s = line.strip()
        if s.startswith("#if"):
            stack.append(s)
        elif s.startswith("#elif") and stack:
            stack[-1] = s
        elif s.startswith("#else") and stack:
            stack[-1] = "!" + stack[-1]
        elif s.startswith("#endif") and stack:
            stack.pop()
        elif needle in line and not s.startswith("//"):
            if not any(positive(g) for g in stack):
                return False
    return True


def self_test_guarded() -> None:
    """guarded() 자체 — #else · #elif · !defined 를 가리는가."""
    g = "__x86_64__"
    check(guarded("#if defined(__x86_64__)\nX\n#endif\n", "X", g), "guarded: #if 안은 통과")
    check(not guarded("#if defined(__x86_64__)\n#else\nX\n#endif\n", "X", g), "guarded: #else 쪽은 실패")
    check(guarded("#if defined(__arm64__)\n#elif defined(__x86_64__)\nX\n#endif\n", "X", g), "guarded: #elif x86_64 는 통과")
    check(not guarded("#if !defined(__x86_64__)\nX\n#endif\n", "X", g), "guarded: !defined 는 실패")
    check(not guarded("#ifndef __x86_64__\nX\n#endif\n", "X", g), "guarded: #ifndef 는 실패")
    check(guarded("#if defined(Q_OS_MACOS) && defined(__x86_64__)\n#if 1\nX\n#endif\n#endif\n", "X", g), "guarded: 겹친 #if 바깥도 본다")
    check(not guarded("X\n", "X", g), "guarded: 가드 없음은 실패")
    check(guarded("#ifndef __x86_64__\n#else\nX\n#endif\n", "X", g), "guarded: #ifndef … #else 는 통과")


def reseal_behaviour() -> None:
    """codesign_app.sh 를 가짜 security · codesign · xcode-select · sw_vers 로 돌려 본다(진짜 서명은 하지 않는다).
    ★ 인텔 맥(Ventura · 개발자 도구 없음 · 인증서 없음)에서 켤 때마다 시험 서명이 codesign_allocate 껍데기를 불러
      '도구 설치' 창을 띄웠다(검토 2026-12) — 인증서가 없으면 codesign --force 를 한 번도 부르지 않아야 한다."""
    import tempfile
    script = CHERNOBYL / "codesign_app.sh"
    with tempfile.TemporaryDirectory(prefix="akashi-reseal-") as td:
        t = Path(td)
        app = t / "X.app" / "Contents" / "MacOS"
        app.mkdir(parents=True)
        (app / "x").write_text("#!/bin/sh\n")
        fake = t / "bin"
        fake.mkdir()
        calls = t / "calls.log"

        def tool(name: str, body: str) -> None:
            f = fake / name
            f.write_text("#!/bin/sh\necho \"%s $*\" >> '%s'\n%s\n" % (name, calls, body))
            f.chmod(0o755)

        def run(ids: bool, osver: str) -> tuple:
            calls.write_text("")
            tool("security", 'echo \'  1) %s\'' % ('ABCDEF0123456789ABCDEF0123456789ABCDEF01 "Apple Development: x (Y)"' if ids else '')
                 + "\necho '     %d valid identities found'" % (1 if ids else 0))
            tool("codesign", 'case "$*" in *-dvv*) echo "TeamIdentifier=TEAM123" >&2 ;; esac\nexit 1')
            tool("xcode-select", "exit 2")
            tool("sw_vers", "echo %s" % osver)
            r = subprocess.run(["/bin/bash", str(script), str(t / "X.app")], capture_output=True, text=True,
                               env=dict(os.environ, PATH="%s:/usr/bin:/bin:/usr/sbin:/sbin" % fake), timeout=60)
            return r.returncode, calls.read_text()

        rc, log = run(False, "13.7.8")
        check(rc == 3 and "codesign --force" not in log, "codesign_app: 인증서 없음 · 팀 서명 번들 → 3 · 시험 서명 없음 (%d)" % rc)
        rc, log = run(True, "13.7.8")
        check(rc == 4 and "codesign --force" not in log, "codesign_app: Ventura · 도구 없음 → 4 · 시험 서명 없음(창 없음) (%d)" % rc)
        rc, log = run(True, "27.2")
        check(rc == 4 and "codesign --force -s -" in log, "codesign_app: macOS 27 · 도구 없음 → 예전처럼 시험 서명해 본다 (%d)" % rc)


def main() -> int:
    from pip._vendor.packaging.markers import Marker  # pip 에 딸린 것 — 따로 깔 것 없음
    from pip._vendor.packaging.requirements import Requirement

    print("① requirements.txt 의 cryptography 표지")
    lines = [ln.split("#", 1)[0].strip() for ln in (REPO / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    reqs = [Requirement(ln) for ln in lines if ln]
    crypto = [r for r in reqs if r.name.lower() == "cryptography"]
    envs = {
        "mac-x86_64": {"sys_platform": "darwin", "platform_machine": "x86_64"},
        "mac-arm64": {"sys_platform": "darwin", "platform_machine": "arm64"},
        "windows": {"sys_platform": "win32", "platform_machine": "AMD64"},
    }
    if len(crypto) == 1 and crypto[0].marker is None:
        print("  건너뜀 — 표지가 아직 없다(갈래 A 를 합친 뒤에 본다)")
    else:
        for name, env in envs.items():
            hit = [r for r in crypto if r.marker is None or r.marker.evaluate(env)]
            check(len(hit) == 1, f"{name}: cryptography 한 줄만 고른다 ({len(hit)})")
            if len(hit) == 1:
                ver = next(iter(hit[0].specifier)).version
                major = int(ver.split(".")[0])
                if name == "mac-x86_64":
                    check(major < 49, f"{name}: {ver} < 49 (x86_64 휠이 있는 판)")
                else:
                    check(major >= 49, f"{name}: {ver} 그대로(49 이상)")

    print("② pip 제약(PIP_CONSTRAINT)")
    body = constraint_body()
    check("cryptography<49" in body.splitlines(), "Common.cpp 제약 파일에 cryptography<49")
    if len(crypto) == 2:
        x86 = [r for r in crypto if r.marker and r.marker.evaluate(envs["mac-x86_64"])]
        if x86:
            pin = next(iter(x86[0].specifier)).version
            from pip._vendor.packaging.specifiers import SpecifierSet
            check(pin in SpecifierSet("<49"), f"인텔 고정판 {pin} 이 제약을 지난다")
    work = C.work_dir("unit_intel_src")
    venv = work / "venv"
    py = venv / "bin" / "python"
    if not py.exists():
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, capture_output=True)
    cdir = work / "Application Support ハ"
    cdir.mkdir(exist_ok=True)
    cfile = cdir / "pip_constraints_x86_64.txt"
    cfile.write_text(body, encoding="utf-8")
    base_env = {k: v for k, v in os.environ.items() if not k.startswith("PIP_")}

    def pip(constraint: str, *req: str) -> subprocess.CompletedProcess:
        env = dict(base_env, PIP_CONSTRAINT=constraint, PIP_DISABLE_PIP_VERSION_CHECK="1")
        return subprocess.run([str(py), "-m", "pip", "install", "--no-index", "--dry-run", *req],
                              env=env, capture_output=True, text=True, timeout=120, cwd=str(work))

    url = cfile.as_uri()
    r = pip(url, "cryptography==50.0.1")
    check(r.returncode != 0 and "conflicting" in (r.stdout + r.stderr), "file:// 주소(빈칸 · 일본어 경로)로 cryptography 50 을 막는다")
    r = pip(str(cfile), "cryptography==50.0.1")
    check("Could not open" in (r.stdout + r.stderr), "날 경로는 빈칸에서 쪼개져 열리지 않는다(주소로 넘기는 까닭)")
    r = pip(url, 'cryptography==50.0.1; sys_platform != "darwin" or platform_machine != "%s"' % (os.uname().machine))
    check(r.returncode == 0 and "Ignoring" in (r.stdout + r.stderr), "맞지 않는 표지 줄은 무시로 지나간다(교체 · 복구의 고정본 설치)")

    print("③ 소스 모양(x86_64 에서만)")
    self_test_guarded()
    mw = (CHERNOBYL / "src/core/MainWindow.cpp").read_text(encoding="utf-8")
    check("objc_msgSend_stret" in mw and guarded(mw, "objc_msgSend_stret)", "__x86_64__"), "MainWindow: objc_msgSend_stret 은 #if defined(__x86_64__) 안")
    cm = (CHERNOBYL / "src/core/Common.cpp").read_text(encoding="utf-8")
    check(guarded(cm, '"PIP_CONSTRAINT"', "__x86_64__"), "Common: PIP_CONSTRAINT 는 x86_64 에서만")
    check(guarded(cm, "static QString pipConstraintUrl()", "__x86_64__"), "Common: pipConstraintUrl 은 x86_64 에서만")
    mn = (CHERNOBYL / "src/main.cpp").read_text(encoding="utf-8")
    check("--software-render" in mn and guarded(mn, "--software-render", "__x86_64__"),
          "main: GPU 없이 그리기 스위치는 x86_64 에서만(애플 실리콘판 그대로)")
    check('qputenv("HANISHIKI_SOFTWARE_RENDER"' not in mn, "main: 자식에게 표시 변수를 새로 걸지 않는다")
    check(guarded(cm, '"/pypkgs_x86_64"', "__x86_64__"), "Common: 인텔판 덧씌우기는 pypkgs_x86_64(x86_64 에서만 — 애플 실리콘판 그대로)")

    print("④ 검토 2026-12 — 서명 복구 · DMG")
    reseal_behaviour()
    sr = (CHERNOBYL / "src/utils/SelfRepair.h").read_text(encoding="utf-8")
    i_skip, i_check = sr.find("skipSeal = f.open"), sr.find("Common::checkAppSeal(&sealWhy)")
    check(0 <= i_skip < i_check and "if (!app.isEmpty() && !skipSeal)" in sr,
          "SelfRepair: 지난번 '이 맥에서는 못 함' 이 그대로면 --deep 검사 · 재서명을 건너뛴다")
    check("Common::resealAppBundle(&serr)" in sr and "reseal_skip.txt" in sr, "SelfRepair: 못 한 재서명을 기억한다")
    check("cs.exitCode() == 3" in cm, "Common: 인증서 없음(3)이면 두 번째 --deep 검사 없이 돌아온다")
    dmg = (CHERNOBYL / "make_dmg.sh").read_text(encoding="utf-8")
    code = "\n".join(l for l in dmg.splitlines() if not l.lstrip().startswith("#"))
    check("lipo" not in code and "/usr/bin/file -b" in code, "make_dmg: 판 가르기는 /usr/bin/file(CLT 껍데기 lipo 아님)")
    check("DMG 를 만들지 않습니다" in code and code.find('HAS_ARM" != "1"') < code.find('rm -f "$OUT"'),
          "make_dmg: 판을 못 읽으면 멈추고 · arm64 없는 앱은 build/ 에 쓰지 않는다(지우기 전에)")
    rel = (CHERNOBYL / "akashi/release.py").read_text(encoding="utf-8")
    check(rel.find("dmg_problems(assets[0]") < rel.find('cmd = ["gh", "release", "create"'),
          "release: 올리기 전에 DMG 안의 앱 판 · 판 번호를 본다")

    print("통과" if not fails else "실패 %d" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
