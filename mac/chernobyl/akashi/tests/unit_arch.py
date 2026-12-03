#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""아키텍처 게이트 단위 시험 — lib/arch.py · arch_gate.py 를 가짜 Mach-O 로 짠 가짜 번들에 대 본다(앱 · 네트워크 · 도구 없음, 1초).

    python3 -B akashi/tests/unit_arch.py

★ 왜 — 인텔판(x86_64 · macOS 13 Ventura)은 이 맥에선 로제타 사본으로만 돌려 볼 수 있고, 로제타 아래에선 arm64 를 담은 자식도
  minos 가 높은 dylib 도 멀쩡히 돈다. 그래서 정적 게이트가 틀리면(슬라이스를 못 읽거나 · 옛 LC_VERSION_MIN_MACOSX 를 놓치거나 ·
  자바 class 를 Mach-O 로 보거나) 아무도 모른 채 2014 MacBook Pro 에서 멈춘다. 꼴마다 하나씩 만들어 본다:
  얇은 x86_64 · fat(x86_64+arm64) · fat64 · x86_64h · 옛 버전 명령 · minos 27 의 perl · arm64 전용 deno · 자바 class · 링크.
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


def thin(cpu, minos=None, old=None) -> bytes:
    """64비트 작은 끝 mach 머리 + (LC_BUILD_VERSION | LC_VERSION_MIN_MACOSX) + 쓸모없는 명령 하나(LC_UUID 꼴)"""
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
        app = make_app(root, thin(X86, "13.0"))
        put(app, "Frameworks/QtCore.framework/Versions/A/QtCore", fat([(X86, thin(X86, "13.0")), (ARM, thin(ARM, "13.0"))]), 0o644)
        put(app, "Resources/tools/ffmpeg", thin(X86, "12.0"))
        put(app, "Resources/python_env/lib/_ssl.so", thin(X86, old="10.15"), 0o644)
        put(app, "Resources/python_env/lib/_old.so", thin(X86), 0o644)                      # 판 명령 없음 — 모름
        put(app, "Resources/tools/hx", thin(X86H, "13.0"))                                   # Haswell 전용 — 2014 MBP 는 돈다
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
        ok("Mach-O 수(링크 · class · 글 뺌)", r["files"] == 9, r["files"])
        ok("x86_64 없는 것 = arm64 전용 deno 하나", [m[0] for m in r["missing"]] == ["Contents/Resources/tools/deno"], r["missing"])
        ok("minos 넘는 것 = minos 27.2 perl 하나", r["too_new"] == [("Contents/Resources/tools/perl/bin/perl", "27.2")], r["too_new"])
        ok("Info.plist 13.0 은 통과", r["plist_min"] == "13.0" and not r["plist_bad"])

        lines = []
        code = arch_gate.gate(app, "x86_64", "13.0", out=lines.append)
        ok("게이트 — 걸림(종료 1) · 두 줄", code == 1 and sum(1 for ln in lines if ln.lstrip().startswith("✗ Contents/Resources")) == 2,
           " | ".join(lines))

        os.remove(app / "Contents/Resources/tools/deno")
        shutil.rmtree(app / "Contents/Resources/tools/perl")        # 인텔판은 perl 을 번들하지 않는다(시스템 perl)
        lines = []
        code = arch_gate.gate(app, "x86_64", "13.0", out=lines.append)
        ok("게이트 — 고친 뒤 통과", code == 0 and "minos 최대 13.0" in lines[-1], lines[-1:])

        (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(
            {"CFBundleExecutable": "Hanishiki", "CFBundleIdentifier": "com.hanishiki.test", "LSMinimumSystemVersion": "14.0"}))
        r = arch.check(app, "x86_64", "13.0")
        ok("Info.plist 14.0 은 걸림", r["plist_bad"] and not r["missing"] and not r["too_new"])
        ok("--no-plist 면 Info.plist 는 안 봄", not arch.check(app, "x86_64", "13.0", plist=False)["plist_bad"])

        arm = make_app(root / "arm", thin(ARM, "26.0"), plist_min="26.0")
        put(arm, "Resources/tools/ffprobe", thin(X86, "12.0"))
        ok("판 가르기 — 애플 실리콘판", arch.edition(arm) == "arm64", arch.edition(arm))
        r = arch.check(arm, "arm64", None)
        ok("arm64 판은 minos 를 안 보고 x86_64 전용만 잡음", [m[0] for m in r["missing"]] == ["Contents/Resources/tools/ffprobe"]
           and not r["too_new"] and not r["plist_bad"], r)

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
