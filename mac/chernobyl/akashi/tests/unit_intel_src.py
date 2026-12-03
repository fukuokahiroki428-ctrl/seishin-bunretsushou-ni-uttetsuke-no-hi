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
    """needle 이 나오는 자리마다 바로 바깥 #if 가 guard 를 담는가(간단한 전처리 깊이 추적)."""
    stack: list[str] = []
    for line in src.splitlines():
        s = line.strip()
        if s.startswith("#if"):
            stack.append(s)
        elif s.startswith("#endif") and stack:
            stack.pop()
        elif needle in line and not s.startswith("//"):
            if not any(guard in g for g in stack):
                return False
    return True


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
    mw = (CHERNOBYL / "src/core/MainWindow.cpp").read_text(encoding="utf-8")
    check("objc_msgSend_stret" in mw and guarded(mw, "objc_msgSend_stret)", "__x86_64__"), "MainWindow: objc_msgSend_stret 은 #if defined(__x86_64__) 안")
    cm = (CHERNOBYL / "src/core/Common.cpp").read_text(encoding="utf-8")
    check(guarded(cm, '"PIP_CONSTRAINT"', "__x86_64__"), "Common: PIP_CONSTRAINT 는 x86_64 에서만")
    check(guarded(cm, "static QString pipConstraintUrl()", "__x86_64__"), "Common: pipConstraintUrl 은 x86_64 에서만")

    print("통과" if not fails else "실패 %d" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
