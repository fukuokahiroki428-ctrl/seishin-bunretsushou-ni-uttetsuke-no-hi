#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""인텔판(x86_64 · macOS 13) 빌드 길 단위 시험 — 앱 · 네트워크 없이, 몇 초.

    python3 -B akashi/tests/unit_intel_build.py

보는 것:
  · requirements.txt 의 cryptography 표지 — 어느 환경(맥 arm64 · 맥 x86_64 · 윈도우 AMD64/ARM64 · 리눅스)에서든 정확히 한 줄만
    맞고, 인텔 맥만 48.0.1(49 부터 macOS x86_64 wheel 이 없다). 모든 줄이 pip 의 요구 문법으로 읽힌다.
  · arch_gate.sh — clang 으로 지은 작은 실행 파일로 가짜 번들을 만들어: x86_64 · minos 13.0 은 통과, arm64 전용 · minos 14.0 ·
    빌드 맥 홈을 가리키는 rpath 는 실패, universal(x86_64 13.0 + arm64 26.0)은 x86_64 슬라이스로 보아 통과.
  · bundle_python.sh 의 pip 심(shim) — 그대로 꺼내 pip debug 로 돌려 호환 태그의 첫 줄이 macosx_13_0_x86_64 인지.
  · sync_resources.sh — HANISHIKI_BIN_TOOLS_DIR · HANISHIKI_CHROMIUM_APP 를 넘기면 그 자리에서 가져오는지(인텔 부품을 arm64 로 덮지 않게).
  · release.py — 애플 실리콘판 DMG 고르기가 -intel.dmg 를 섞지 않는지 · 인텔 DMG 는 가장 새것 · 기본 안내에 DMG 이름.
★ 왜 — 인텔 맥이 없어 진짜로 돌려 볼 수 없다. 빌드 길의 갈림(어느 부품 · 어느 wheel · 어느 DMG)을 파일 수준에서 고정해 둔다.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _common as C  # noqa: E402

CHERNOBYL = HERE.parent.parent
REPO = CHERNOBYL.parent.parent
sys.path.insert(0, str(CHERNOBYL / "akashi"))


def markers_check(check):
    try:
        from pip._vendor.packaging.markers import Marker  # noqa: F401
        from pip._vendor.packaging.requirements import Requirement
    except ImportError:
        try:
            from packaging.requirements import Requirement
        except ImportError:
            check("requirements 표지 — packaging 이 없어 건너뜀", True)
            return
    lines = [l.strip() for l in (REPO / "requirements.txt").read_text("utf-8").splitlines()
             if l.strip() and not l.strip().startswith("#")]
    reqs, bad = [], []
    for l in lines:
        try:
            reqs.append(Requirement(l))
        except Exception as e:   # noqa: BLE001
            bad.append("%s (%s)" % (l, e))
    check("requirements.txt 의 모든 줄이 pip 요구 문법", not bad, bad)
    envs = {
        "맥 arm64": ({"sys_platform": "darwin", "platform_machine": "arm64"}, "50.0.1"),
        "맥 x86_64(인텔)": ({"sys_platform": "darwin", "platform_machine": "x86_64"}, "48.0.1"),
        "윈도우 AMD64": ({"sys_platform": "win32", "platform_machine": "AMD64"}, "50.0.1"),
        "윈도우 ARM64": ({"sys_platform": "win32", "platform_machine": "ARM64"}, "50.0.1"),
        "리눅스 x86_64": ({"sys_platform": "linux", "platform_machine": "x86_64"}, "50.0.1"),
    }
    for label, (env, want) in envs.items():
        hit = [str(r.specifier) for r in reqs if r.name.lower() == "cryptography"
               and (r.marker is None or r.marker.evaluate(env))]
        check("cryptography — %s 에서 한 줄만 · %s" % (label, want), hit == ["==" + want], hit)
    # 다른 꾸러미는 표지 없이 어디서나 한 줄(인텔판 때문에 갈라진 것은 cryptography 뿐)
    names = [r.name.lower() for r in reqs if r.name.lower() != "cryptography"]
    check("cryptography 말고는 이름이 겹치지 않음", len(names) == len(set(names)), names)


def cc(src: Path, out: Path, arch: str, minos: str, extra=()):
    r = subprocess.run(["clang", "-arch", arch, "-mmacosx-version-min=" + minos, *extra, str(src), "-o", str(out)],
                       capture_output=True, text=True)
    return r.returncode == 0 and out.exists()


def fake_app(root: Path, name: str) -> Path:
    app = root / (name + ".app")
    (app / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "Frameworks").mkdir(parents=True, exist_ok=True)
    return app


def gate(app: Path, floor_out: Path = None):
    env = dict(os.environ)
    if floor_out:
        env["ARCH_GATE_FLOOR_OUT"] = str(floor_out)
    r = subprocess.run(["bash", str(CHERNOBYL / "arch_gate.sh"), str(app), "x86_64", "13.0"],
                       capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def gate_check(check, work: Path):
    if not shutil.which("clang") or not shutil.which("vtool"):
        check("arch_gate.sh — clang · vtool 이 없어 건너뜀", True)
        return
    src = work / "m.c"
    src.write_text("int main(void){return 0;}\n")
    x13, x14, a26 = work / "x13", work / "x14", work / "a26"
    ok = cc(src, x13, "x86_64", "13.0") and cc(src, x14, "x86_64", "14.0") and cc(src, a26, "arm64", "26.0")
    if not check("작은 시험 실행 파일 짓기(clang)", ok):
        return

    good = fake_app(work, "good")
    shutil.copy2(x13, good / "Contents" / "MacOS" / "Hanishiki")
    floor = work / "floor.txt"
    code, out = gate(good, floor)
    check("x86_64 · minos 13.0 → 통과", code == 0, out.strip().splitlines()[-1:])
    check("가장 높은 minos 를 적어 준다(13.0)", floor.exists() and floor.read_text().strip() == "13.0",
          floor.read_text().strip() if floor.exists() else "없음")

    armonly = fake_app(work, "armonly")
    shutil.copy2(x13, armonly / "Contents" / "MacOS" / "Hanishiki")
    shutil.copy2(a26, armonly / "Contents" / "MacOS" / "helper")
    code, out = gate(armonly)
    check("arm64 전용 자식이 섞이면 → 실패(이름을 찍는다)", code == 1 and "MacOS/helper" in out, out.strip().splitlines()[-2:])

    over = fake_app(work, "over")
    shutil.copy2(x13, over / "Contents" / "MacOS" / "Hanishiki")
    shutil.copy2(x14, over / "Contents" / "MacOS" / "tool14")
    code, out = gate(over)
    check("minos 14.0 이 섞이면 → 실패", code == 1 and "minos 14.0 > 13.0" in out, out.strip().splitlines()[-2:])

    uni = fake_app(work, "uni")
    fat = uni / "Contents" / "MacOS" / "Hanishiki"
    r = subprocess.run(["lipo", "-create", str(x13), str(a26), "-output", str(fat)], capture_output=True, text=True)
    if check("universal 짓기(lipo)", r.returncode == 0, r.stderr.strip()):
        os.chmod(fat, 0o755)
        code, out = gate(uni)
        check("universal(x86_64 13.0 + arm64 26.0) → x86_64 슬라이스로 보아 통과", code == 0, out.strip().splitlines()[-1:])

    rp = fake_app(work, "rpath")
    home_rp = str(Path.home().resolve() / "Qt" / "6.11.3" / "macos" / "lib")
    if check("홈 rpath 를 품은 실행 파일 짓기", cc(src, rp / "Contents" / "MacOS" / "Hanishiki", "x86_64", "13.0",
                                              ("-Wl,-rpath," + home_rp,))):
        code, out = gate(rp)
        check("빌드 맥의 홈을 가리키는 rpath → 실패(공개 DMG 에 사용자 이름 · ~/Qt 착시)",
              code == 1 and "빌드 맥의 경로" in out, out.strip().splitlines()[-2:])

    code, out = gate(work / "없는.app")
    check("번들이 아니면 사용법(2)", code == 2, code)


def shim_check(check):
    text = (CHERNOBYL / "scripts" / "bundle_python.sh").read_text("utf-8")
    m = re.search(r"arch -x86_64 \"\$BUNDLED_PY\" -c '(.*?)' install", text, re.S)
    if not check("bundle_python.sh 에 x86_64 pip 심이 있다", bool(m)):
        return
    r = subprocess.run([sys.executable, "-I", "-B", "-c", m.group(1), "debug", "--verbose"],
                       capture_output=True, text=True, timeout=120)
    tags = [l.strip() for l in r.stdout.splitlines() if "-macosx_" in l]
    check("심 아래 pip 의 첫 macOS 태그가 macosx_13_0_x86_64", bool(tags) and tags[0].endswith("macosx_13_0_x86_64"),
          tags[:2] or (r.stderr or "")[-200:])
    check("심 아래에서는 macOS 14 이상 · arm64 태그가 없다",
          bool(tags) and not any(re.search(r"macosx_(1[4-9]|[2-9]\d)_", t) or t.endswith("_arm64") for t in tags))
    check("arm64 기본 길은 예전 그대로(심 없이 -m pip)",
          '    "$BUNDLED_PY" -m pip install --quiet --no-cache-dir -r "$REQ" 2>&1 | tail -5' in text)


def sync_check(check, work: Path):
    app = fake_app(work, "sync")
    tools = work / "x86tools"
    tools.mkdir()
    for t in ("ffmpeg", "ffprobe", "deno", "rclone"):
        (tools / t).write_text("#!/bin/sh\necho x86-%s\n" % t)
    chrome = work / "x86chrome" / "Chromium.app" / "Contents"
    chrome.mkdir(parents=True)
    (chrome / "marker").write_text("x64")
    env = dict(os.environ, HANISHIKI_BIN_TOOLS_DIR=str(tools), HANISHIKI_CHROMIUM_APP=str(chrome.parent))
    r = subprocess.run(["bash", str(CHERNOBYL / "sync_resources.sh"), str(app)], capture_output=True, text=True,
                       env=env, timeout=60)
    got = {t: (app / "Contents" / d / t).read_text() if (app / "Contents" / d / t).exists() else None
           for t, d in (("ffmpeg", "MacOS"), ("ffprobe", "MacOS"), ("deno", "MacOS"), ("rclone", "Resources/tools"))}
    check("sync_resources — 넘긴 도구 자리에서 가져온다", r.returncode == 0 and all(
        v and ("x86-" + k) in v for k, v in got.items()), (r.returncode, got, (r.stdout or "")[-200:]))
    m = app / "Contents" / "Resources" / "chromium" / "Chromium.app" / "Contents" / "marker"
    check("sync_resources — 넘긴 Chromium 을 넣는다", m.exists() and m.read_text() == "x64")


def release_check(check, work: Path):
    import release   # noqa: E402  (akashi/release.py — 불러오기만, 아무것도 하지 않는다)
    d = work / "dmgs"
    d.mkdir()
    now = time.time()
    for n, age in (("Hanishiki-4.0.0.dmg", 100), ("Hanishiki-4.0.0-intel.dmg", 90), ("old-intel.dmg", 150)):
        p = d / n
        p.write_bytes(b"x")
        os.utime(p, (now - age, now - age))
    arm = [Path(p).name for p in release.arm_dmgs(d)]
    check("애플 실리콘판 DMG 고르기에 -intel.dmg 가 섞이지 않음", arm == ["Hanishiki-4.0.0.dmg"], arm)
    check("인텔 DMG 는 가장 새것", Path(release.intel_dmg(d) or "").name == "Hanishiki-4.0.0-intel.dmg", release.intel_dmg(d))
    check("인텔 DMG 가 없으면 None", release.intel_dmg(work) is None)
    sec = release.intel_section({"LSMinimumSystemVersion": "13.0"}, "Hanishiki-4.0.0-intel.dmg")
    check("기본 인텔판 안내에 DMG 이름 · 최소 macOS", "Hanishiki-4.0.0-intel.dmg" in sec and "13.0" in sec, sec.strip()[:80])
    check("--intel-notes 글이 있으면 그것으로", release.intel_section({}, "x.dmg", "직접 쓴 안내").strip() == "직접 쓴 안내")
    check("판 비교 — 13.0 ≤ 13.0 · 12.0 < 13.0 · 14.0 > 13.0",
          release.ver_tuple("13.0") <= release.INTEL_MINOS_MAX and release.ver_tuple("12.0") <= release.INTEL_MINOS_MAX
          and release.ver_tuple("14.0") > release.INTEL_MINOS_MAX)


def main() -> int:
    check = C.Checks()
    work = Path(tempfile.mkdtemp(prefix="unit_intel_build_"))
    try:
        markers_check(check)
        gate_check(check, work)
        shim_check(check)
        sync_check(check, work)
        release_check(check, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return check.summary()


if __name__ == "__main__":
    sys.exit(main())
