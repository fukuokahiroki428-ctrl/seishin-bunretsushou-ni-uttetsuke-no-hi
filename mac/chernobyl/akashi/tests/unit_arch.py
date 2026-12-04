#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""아키텍처 게이트 단위 시험 — lib/arch.py · arch_gate.py 를 가짜 Mach-O 로 짠 가짜 번들에 대 본다(앱 · 네트워크 · 도구 없음, 1초).

    python3 -B akashi/tests/unit_arch.py

★ 왜 — 인텔판(x86_64 · macOS 13 Ventura)은 이 맥에선 로제타 사본으로만 돌려 볼 수 있고, 로제타 아래에선 arm64 를 담은 자식도
  minos 가 높은 dylib 도 멀쩡히 돈다. 그래서 정적 게이트가 틀리면(슬라이스를 못 읽거나 · 옛 LC_VERSION_MIN_MACOSX 를 놓치거나 ·
  자바 class 를 Mach-O 로 보거나) 아무도 모른 채 2014 MacBook Pro 에서 멈춘다. 꼴마다 하나씩 만들어 본다:
  얇은 x86_64 · fat(x86_64+arm64) · fat64 · x86_64h · 옛 버전 명령 · minos 27 의 perl · arm64 전용 deno · 자바 class · 링크 ·
  빌드 맥 자리(홈의 rpath · /opt/homebrew 의존 — 갈래 A 의 arch_gate.sh 가 거르는 것)와 그렇지 않은 @rpath · /usr/lib.
"""
from __future__ import annotations

import os
import plistlib
import shutil
import struct
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _common as C  # noqa: E402
from lib import arch  # noqa: E402
import arch_gate  # noqa: E402

X86 = (arch.CPU_TYPE_X86_64, 3)
X86H = (arch.CPU_TYPE_X86_64, 8)
ARM = (arch.CPU_TYPE_ARM64, 0)
ARME = (arch.CPU_TYPE_ARM64, 2)


def ver(s: str) -> int:
    a, b, c = arch.ver_tuple(s)
    return (a << 16) | (b << 8) | c


def _strcmd(cmd: int, text: str) -> bytes:
    """의존(dylib_command — 이름은 24 자리) · rpath(rpath_command — 12 자리) 명령, 8바이트 맞춤"""
    off = 12 if cmd == arch.LC_RPATH else 24
    body = text.encode() + b"\0"
    size = (off + len(body) + 7) // 8 * 8
    if cmd == arch.LC_RPATH:
        head = struct.pack("<III", cmd, size, off)
    else:
        head = struct.pack("<IIIIII", cmd, size, off, 2, 0x10000, 0x10000)
    return head + body + b"\0" * (size - off - len(body))


def thin(cpu, minos=None, old=None, refs=()) -> bytes:
    """64비트 작은 끝 mach 머리 + (LC_BUILD_VERSION | LC_VERSION_MIN_MACOSX) + 쓸모없는 명령 하나(LC_UUID 꼴) + refs [(명령, 글)]"""
    cmds = b""
    n = 0
    cmds += struct.pack("<II16s", 0x1B, 24, b"\0" * 16)             # LC_UUID — 건너뛰기를 본다
    n += 1
    if minos:
        cmds += struct.pack("<IIIIII", arch.LC_BUILD_VERSION, 24, arch.PLATFORM_MACOS, ver(minos), ver("26.0"), 0)
        n += 1
    if old:
        cmds += struct.pack("<IIII", arch.LC_VERSION_MIN_MACOSX, 16, ver(old), ver(old))
        n += 1
    for cmd, text in refs:
        cmds += _strcmd(cmd, text)
        n += 1
    head = struct.pack("<IiIIIIII", 0xFEEDFACF, cpu[0], cpu[1], 6, n, len(cmds), 0, 0)
    return head + cmds + b"\0" * 64


def fat(parts, is64=False) -> bytes:
    """fat 머리(큰 끝) + 4096 맞춤 자리마다 얇은 몸통"""
    off, table, bodies = 4096, b"", b""
    for cpu, body in parts:
        if is64:
            table += struct.pack(">iIQQII", cpu[0], cpu[1], off, len(body), 12, 0)
        else:
            table += struct.pack(">iIIII", cpu[0], cpu[1], off, len(body), 12)
        body += b"\0" * ((4096 - len(body) % 4096) % 4096)
        bodies += body
        off += len(body)
    head = struct.pack(">II", 0xCAFEBABF if is64 else 0xCAFEBABE, len(parts)) + table
    return head + b"\0" * (4096 - len(head)) + bodies


def put(app: Path, rel: str, data: bytes, mode=0o755) -> Path:
    p = app / "Contents" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    os.chmod(p, mode)
    return p


def make_app(root: Path, exe: bytes, plist_min="13.0") -> Path:
    app = root / "ハンイシキ.app"
    shutil.rmtree(app, ignore_errors=True)
    (app / "Contents").mkdir(parents=True)
    info = {"CFBundleExecutable": "Hanishiki", "CFBundleIdentifier": "com.hanishiki.test"}
    if plist_min:
        info["LSMinimumSystemVersion"] = plist_min
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    put(app, "MacOS/Hanishiki", exe)
    return app


def main() -> int:
    ok = C.Checks()
    ok("버전 꾸러미 읽기", arch.ver_str(ver("13.0")) == "13.0" and arch.ver_str(ver("10.15.4")) == "10.15.4",
       "%s · %s" % (arch.ver_str(ver("13.0")), arch.ver_str(ver("10.15.4"))))
    ok("버전 견주기", arch.ver_tuple("13.0") == arch.ver_tuple("13") < arch.ver_tuple("13.0.1") < arch.ver_tuple("14.0"))

    with tempfile.TemporaryDirectory(prefix="akashi-unit-arch-") as td:
        root = Path(td)
        # 받는 맥에도 있는 자리(@rpath · @loader_path · /usr/lib · /System)는 걸리면 안 된다
        app = make_app(root, thin(X86, "13.0", refs=[(arch.LC_RPATH, "@executable_path/../Frameworks"),
                                                     (arch.LC_LOAD_DYLIB, "@rpath/QtCore.framework/Versions/A/QtCore"),
                                                     (arch.LC_LOAD_DYLIB, "/usr/lib/libSystem.B.dylib"),
                                                     (arch.LC_LOAD_WEAK_DYLIB, "/System/Library/Frameworks/AppKit.framework/AppKit")]))
        put(app, "Frameworks/QtCore.framework/Versions/A/QtCore", fat([(X86, thin(X86, "13.0")), (ARM, thin(ARM, "13.0"))]), 0o644)
        put(app, "Resources/tools/ffmpeg", thin(X86, "12.0"))
        put(app, "Resources/python_env/lib/_ssl.so", thin(X86, old="10.15"), 0o644)
        put(app, "Resources/python_env/lib/_old.so", thin(X86), 0o644)                      # 판 명령 없음 — 모름
        put(app, "Resources/tools/hx", thin(X86H, "13.0"))                # Haswell 전용만 — arch_gate.sh 처럼 'x86_64 없음'
        put(app, "Resources/tools/hx2", fat([(X86, thin(X86, "13.0")), (X86H, thin(X86H, "13.0"))]))   # 맨 x86_64 도 있음 — 통과
        put(app, "Resources/tools/fat64", fat([(X86, thin(X86, "11.0")), (ARME, thin(ARME, "11.0"))], is64=True))
        put(app, "Resources/tools/perl/bin/perl", fat([(X86, thin(X86, "27.2")), (ARME, thin(ARME, "27.2"))]))
        put(app, "Resources/tools/deno", thin(ARM, "11.0"))
        put(app, "Resources/java/A.class", b"\xca\xfe\xba\xbe\x00\x00\x00\x34" + b"\0" * 64, 0o644)   # 판 52 — Mach-O 아님
        put(app, "Resources/html/index.html", b"<html></html>", 0o644)
        os.symlink("../tools/ffmpeg", str(app / "Contents" / "Resources" / "python_env" / "ffmpeg_link"))

        ok("얇은 파일의 슬라이스", arch.slices(app / "Contents/Resources/tools/ffmpeg") == [("x86_64", "12.0")])
        ok("fat 의 슬라이스 둘", arch.slices(app / "Contents/Frameworks/QtCore.framework/Versions/A/QtCore")
           == [("x86_64", "13.0"), ("arm64", "13.0")])
        ok("fat64 · arm64e", arch.slices(app / "Contents/Resources/tools/fat64") == [("x86_64", "11.0"), ("arm64e", "11.0")],
           arch.slices(app / "Contents/Resources/tools/fat64"))
        ok("옛 LC_VERSION_MIN_MACOSX", arch.slices(app / "Contents/Resources/python_env/lib/_ssl.so") == [("x86_64", "10.15")])
        ok("자바 class 는 Mach-O 아님", arch.slices(app / "Contents/Resources/java/A.class") == [])
        ok("글 파일은 Mach-O 아님", arch.slices(app / "Contents/Resources/html/index.html") == [])
        ok("판 가르기 — 인텔판", arch.edition(app) == "x86_64", arch.edition(app))

        r = arch.check(app, "x86_64", "13.0")
        ok("Mach-O 수(링크 · class · 글 뺌)", r["files"] == 10, r["files"])
        ok("x86_64 없는 것 = arm64 전용 deno · x86_64h 만인 hx", r["missing"] == [("Contents/Resources/tools/deno", "arm64"),
           ("Contents/Resources/tools/hx", "x86_64h")], r["missing"])
        ok("판 가르기는 x86_64h 도 인텔로", arch.edition(make_app(root / "h", thin(X86H, "13.0"))) == "x86_64")
        ok("의존 · rpath 읽기", arch.slices_full(app / "Contents/MacOS/Hanishiki")[0][2][:2]
           == ("@executable_path/../Frameworks", "@rpath/QtCore.framework/Versions/A/QtCore"),
           arch.slices_full(app / "Contents/MacOS/Hanishiki"))
        ok("@rpath · /usr/lib · /System 은 빌드 맥 경로 아님", r["bad_path"] == [], r["bad_path"])
        ok("minos 넘는 것 = minos 27.2 perl 하나", r["too_new"] == [("Contents/Resources/tools/perl/bin/perl", "27.2")], r["too_new"])
        ok("Info.plist 13.0 은 통과", r["plist_min"] == "13.0" and not r["plist_bad"])

        lines = []
        code = arch_gate.gate(app, "x86_64", "13.0", out=lines.append)
        ok("게이트 — 걸림(종료 1) · 세 줄", code == 1 and sum(1 for ln in lines if ln.lstrip().startswith("✗ Contents/Resources")) == 3,
           " | ".join(lines))

        os.remove(app / "Contents/Resources/tools/deno")
        os.remove(app / "Contents/Resources/tools/hx")
        shutil.rmtree(app / "Contents/Resources/tools/perl")        # 인텔판은 perl 을 번들하지 않는다(시스템 perl)
        lines = []
        code = arch_gate.gate(app, "x86_64", "13.0", out=lines.append)
        ok("게이트 — 고친 뒤 통과", code == 0 and "minos 최대 13.0" in lines[-1] and "빌드 맥 경로 없음" in lines[-1], lines[-1:])

        # 빌드 맥 자리 — 공식 Qt 를 ~/Qt 에서 쓰면 CMake 가 박는 rpath · Homebrew 의 dylib (arch_gate.sh 와 같은 앞머리)
        home_rp = str(Path.home().resolve() / "Qt" / "6.11.3" / "macos" / "lib")
        put(app, "Resources/tools/qtrp", thin(X86, "13.0", refs=[(arch.LC_RPATH, home_rp)]))
        put(app, "Resources/tools/brew", thin(X86, "13.0", refs=[(arch.LC_LOAD_DYLIB, "/opt/homebrew/opt/libpng/lib/libpng16.16.dylib")]))
        put(app, "Resources/tools/usrlocal", fat([(X86, thin(X86, "13.0", refs=[(arch.LC_REEXPORT_DYLIB, "/usr/local/opt/x/lib/x.dylib")])),
                                                  (ARM, thin(ARM, "13.0"))]))
        # x86_64h 슬라이스의 경로는 보지 않는다(arch_gate.sh 는 -arch x86_64 만) — 맨 x86_64 는 깨끗
        put(app, "Resources/tools/hx3", fat([(X86, thin(X86, "13.0")),
                                             (X86H, thin(X86H, "13.0", refs=[(arch.LC_RPATH, "/opt/homebrew/lib")]))]))
        r = arch.check(app, "x86_64", "13.0")
        ok("빌드 맥 경로 = 홈 rpath · /opt/homebrew · /usr/local/ 셋", [b[0] for b in r["bad_path"]]
           == ["Contents/Resources/tools/brew", "Contents/Resources/tools/qtrp", "Contents/Resources/tools/usrlocal"]
           and r["bad_path"][1][1] == home_rp and not r["missing"] and not r["too_new"], r["bad_path"])
        lines = []
        code = arch_gate.gate(app, "x86_64", "13.0", out=lines.append)
        ok("게이트 — 빌드 맥 경로로 걸림(종료 1)", code == 1 and sum(1 for ln in lines if "빌드 맥의 경로를 가리킴" in ln) == 3,
           " | ".join(lines))
        for n in ("qtrp", "brew", "usrlocal", "hx3"):
            os.remove(app / "Contents/Resources/tools" / n)

        # 제 이름(LC_ID_DYLIB)이 빌드 맥 자리면 걸린다(arch_gate.sh 의 otool -L 과 같게) · @rpath 제 이름은 깨끗 · 없는 의존으로는 안 침
        put(app, "Frameworks/libhomeid.dylib", thin(X86, "13.0", refs=[(arch.LC_ID_DYLIB, "/usr/local/lib/libhomeid.1.dylib")]), 0o644)
        put(app, "Frameworks/librpid.dylib", thin(X86, "13.0", refs=[(arch.LC_ID_DYLIB, "@rpath/librpid.dylib")]), 0o644)
        r = arch.check(app, "x86_64", "13.0")
        ok("제 이름이 /usr/local 이면 빌드 맥 경로 · @rpath 제 이름은 아님 · 없는 의존 아님",
           r["bad_path"] == [("Contents/Frameworks/libhomeid.dylib", "/usr/local/lib/libhomeid.1.dylib")] and r["dangling"] == [],
           (r["bad_path"], r["dangling"]))
        os.remove(app / "Contents/Frameworks/libhomeid.dylib")
        os.remove(app / "Contents/Frameworks/librpid.dylib")

        # 번들 안 의존 — 2026-12 첫 인텔 빌드: 공식 Qt 에 QtSerialPort 가 없어 nmea 위치 플러그인이 없는 프레임워크를 가리킴
        put(app, "PlugIns/position/libqtposition_nmea.dylib", thin(X86, "13.0", refs=[
            (arch.LC_RPATH, "@loader_path/../../Frameworks"),
            (arch.LC_LOAD_DYLIB, "@rpath/QtCore.framework/Versions/A/QtCore"),                 # 있음 — 걸리면 안 됨
            (arch.LC_LOAD_DYLIB, "@rpath/QtSerialPort.framework/Versions/A/QtSerialPort")]), 0o644)
        put(app, "PlugIns/position/libqtposition_cl.dylib", thin(X86, "13.0", refs=[             # rpath 없이 앱의 rpath 로 찾음
            (arch.LC_LOAD_DYLIB, "@rpath/QtCore.framework/Versions/A/QtCore"),
            (arch.LC_LOAD_WEAK_DYLIB, "@rpath/QtNope.framework/Versions/A/QtNope"),             # 약한 의존 — 없어도 뜸
            (arch.LC_LOAD_DYLIB, "/System/Library/Frameworks/CoreLocation.framework/CoreLocation")]), 0o644)
        put(app, "Frameworks/libgone.dylib", thin(X86, "13.0", refs=[(arch.LC_LOAD_DYLIB, "@loader_path/libnothere.dylib")]), 0o644)
        put(app, "Resources/python_env/lib/_rust.abi3.so", thin(X86, "11.0", refs=[                 # Resources — 보지 않음
            (arch.LC_LOAD_DYLIB, "@rpath/libmissing.dylib")]), 0o644)
        r = arch.check(app, "x86_64", "13.0")
        ok("없는 의존 = nmea 의 QtSerialPort · @loader_path 하나(약한 의존 · 시스템 · Resources 는 아님)",
           r["dangling"] == [("Contents/Frameworks/libgone.dylib", "@loader_path/libnothere.dylib"),
                             ("Contents/PlugIns/position/libqtposition_nmea.dylib",
                              "@rpath/QtSerialPort.framework/Versions/A/QtSerialPort")], r["dangling"])
        lines = []
        code = arch_gate.gate(app, "x86_64", "13.0", out=lines.append)
        ok("게이트 — 없는 의존으로 걸림(종료 1)", code == 1 and sum(1 for ln in lines if "번들에 없는 의존" in ln) == 2,
           " | ".join(lines))
        put(app, "Frameworks/QtSerialPort.framework/Versions/A/QtSerialPort", thin(X86, "13.0"), 0o644)
        put(app, "Frameworks/libnothere.dylib", thin(X86, "13.0"), 0o644)
        ok("의존을 채우면 통과", arch.check(app, "x86_64", "13.0")["dangling"] == [])
        for n in ("PlugIns/position/libqtposition_nmea.dylib", "PlugIns/position/libqtposition_cl.dylib",
                  "Frameworks/libgone.dylib", "Frameworks/libnothere.dylib",
                  "Frameworks/QtSerialPort.framework/Versions/A/QtSerialPort", "Resources/python_env/lib/_rust.abi3.so"):
            os.remove(app / "Contents" / n)

        (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(
            {"CFBundleExecutable": "Hanishiki", "CFBundleIdentifier": "com.hanishiki.test", "LSMinimumSystemVersion": "14.0"}))
        r = arch.check(app, "x86_64", "13.0")
        ok("Info.plist 14.0 은 걸림", r["plist_bad"] and not r["missing"] and not r["too_new"])
        ok("--no-plist 면 Info.plist 는 안 봄", not arch.check(app, "x86_64", "13.0", plist=False)["plist_bad"])

        arm = make_app(root / "arm", thin(ARM, "26.0"), plist_min="26.0")
        put(arm, "Resources/tools/ffprobe", thin(X86, "12.0"))
        put(arm, "Resources/tools/brew", thin(ARM, "26.0", refs=[(arch.LC_RPATH, "/opt/homebrew/lib")]))   # 애플 실리콘판은 경로를 안 봄
        ok("판 가르기 — 애플 실리콘판", arch.edition(arm) == "arm64", arch.edition(arm))
        r = arch.check(arm, "arm64", None)
        ok("arm64 판은 minos 를 안 보고 x86_64 전용만 잡음", [m[0] for m in r["missing"]] == ["Contents/Resources/tools/ffprobe"]
           and not r["too_new"] and not r["plist_bad"] and not r["bad_path"], r)

        uni = make_app(root / "uni", fat([(X86, thin(X86, "13.0")), (ARM, thin(ARM, "13.0"))]))
        ok("판 가르기 — universal", arch.edition(uni) == "universal")
        empty = make_app(root / "empty", b"#!/bin/sh\n")
        ok("판 가르기 — 실행 파일이 Mach-O 아님", arch.edition(empty) == "")
        lines = []
        bare = root / "bare.app"
        (bare / "Contents").mkdir(parents=True)
        ok("빈 번들은 게이트 실패", arch_gate.gate(bare, "x86_64", "13.0", out=lines.append) == 1)

    # 진짜 파일 하나 — 시스템 실행 파일의 머리를 읽을 수 있는가(합성만으로는 놓치는 꼴: 진짜 fat 맞춤 · 명령 수)
    real = arch.slices("/bin/ls")
    ok("진짜 /bin/ls 슬라이스와 minos", bool(real) and all(s[1] for s in real), real)
    ok("하드웨어 판정(sysctl)", isinstance(arch.host_is_arm64(), bool))
    return ok.summary()


if __name__ == "__main__":
    sys.exit(main())
