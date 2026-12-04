# -*- coding: utf-8 -*-
"""번들의 아키텍처 · 최소 macOS 읽기 — 애플 실리콘판(arm64)과 인텔판(x86_64 · macOS 13 Ventura)을 가른다.

    from lib import arch
    arch.edition(app)                         # "x86_64"(인텔판) · "arm64"(애플 실리콘판) · "universal" · ""(모름)
    r = arch.check(app, "x86_64", "13.0")     # 번들 안 모든 Mach-O 가 x86_64 를 담고 그 판의 minos ≤ 13.0 · 빌드 맥 경로 없음인가
    r["missing"], r["too_new"], r["bad_path"], r["plist_min"]

★ 왜 lipo · vtool 을 부르지 않고 직접 읽나
  · 번들에 Mach-O 가 수천 개(파이썬 확장 모듈 · Qt · Chrome)라 파일마다 두 번씩 도구를 띄우면 몇 분이 걸린다.
    머리(fat 머리 · mach 머리 · 적재 명령)만 읽으면 몇 초다.
  · 순수 파이썬이라 가짜 Mach-O 로 단위 시험(tests/unit_arch.py)을 할 수 있다 — 앱도 도구도 없이.
  · vtool -show-build 와 같은 값을 본다: LC_BUILD_VERSION(macOS)의 minos, 옛 파일은 LC_VERSION_MIN_MACOSX 의 version.
    둘 다 없는 아주 옛 파일은 '모름' — 넘는다고 보지 않는다(그런 파일은 10.x 시절 것이다).
★ 판(edition)은 실행 파일(Info.plist 의 CFBundleExecutable)의 아키텍처로 가른다. 인텔판은 x86_64 만 담고,
  애플 실리콘판은 arm64 만 담는다(build.sh 의 arm64 게이트). 둘 다 담으면 universal — 지금은 만들지 않는다.
★ 로제타 아래(arch -x86_64) 파이썬에서는 platform.machine() 이 x86_64 라고 거짓말한다 — 하드웨어는 sysctl hw.optional.arm64 로 본다.
"""
from __future__ import annotations

import os
import platform
import struct
import subprocess
from pathlib import Path

from . import paths

# mach/machine.h
CPU_ARCH_ABI64 = 0x01000000
CPU_TYPE_X86 = 7
CPU_TYPE_X86_64 = CPU_TYPE_X86 | CPU_ARCH_ABI64
CPU_TYPE_ARM = 12
CPU_TYPE_ARM64 = CPU_TYPE_ARM | CPU_ARCH_ABI64
CPU_TYPE_ARM64_32 = CPU_TYPE_ARM | 0x02000000
CPU_TYPE_POWERPC = 18
LC_VERSION_MIN_MACOSX = 0x24
LC_BUILD_VERSION = 0x32
PLATFORM_MACOS = 1
# ★ 의존 · rpath 명령 — 갈래 A 의 arch_gate.sh 가 otool -L · -l 로 보는 것과 같은 묶음(이름 글은 cmd+8 의 lc_str 자리)
LC_LOAD_DYLIB = 0xC
LC_LOAD_WEAK_DYLIB = 0x80000018
LC_REEXPORT_DYLIB = 0x8000001F
LC_LAZY_LOAD_DYLIB = 0x20
LC_LOAD_UPWARD_DYLIB = 0x80000023
LC_RPATH = 0x8000001C
LC_ID_DYLIB = 0xD
# ★ 제 이름(LC_ID_DYLIB)도 넣는다 — arch_gate.sh 의 otool -L 은 dylib 의 제 이름을 첫 줄에 찍어 빌드 맥 경로 검사에 넣는다
#   (홈 경로면 공개 DMG 에 사용자 이름이 남는다). 의존 확인(STRONG_DEP_CMDS · rpath)에는 들어가지 않는다(검토 2026-12).
REF_CMDS = (LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LAZY_LOAD_DYLIB, LC_LOAD_UPWARD_DYLIB, LC_RPATH, LC_ID_DYLIB)
# ★ 없으면 dyld 가 적재를 거부하는 의존(약한 의존 LC_LOAD_WEAK_DYLIB 은 없어도 뜬다) — 번들 안 의존 확인(dangling)이 본다
STRONG_DEP_CMDS = (LC_LOAD_DYLIB, LC_REEXPORT_DYLIB, LC_LAZY_LOAD_DYLIB, LC_LOAD_UPWARD_DYLIB)
# ★ 번들 안 의존을 확인할 자리 — macdeployqt 가 다루는 Qt 쪽. 파이썬 확장(Resources)은 제 이름이 @rpath/… 꼴이라 보지 않는다
QT_SIDE = ("Contents/MacOS/", "Contents/Frameworks/", "Contents/PlugIns/")
# ★ 빌드하는 맥의 자리 — 받는 맥(2014 MBP)에는 없고, 홈 경로는 공개 DMG 에 사용자 이름을 남긴다(arch_gate.sh 와 같은 앞머리)
BUILD_HOST_PREFIXES = ("/opt/homebrew", "/usr/local/")

FAT_MAGICS = (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")                     # 큰 끝(fat 머리는 늘 big-endian)
THIN_MAGICS = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe",                    # 작은 끝 64 · 32
               b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce")                    # 큰 끝(ppc — 옛 것)

# ★ 인텔 맥에서 도는 슬라이스. x86_64h 는 Haswell 이상 전용인데 2014 MacBook Pro 13"(Iris 5100)가 Haswell 이라 판 가르기에선 함께 친다.
#   다만 게이트(check)는 갈래 A 의 arch_gate.sh 처럼 맨 x86_64 슬라이스를 요구한다(x86_64h 만 담은 파일은 '없음').
X86_NAMES = ("x86_64", "x86_64h")
ARM_NAMES = ("arm64", "arm64e")


def _cpu_name(cputype: int, subtype: int) -> str:
    sub = subtype & 0x00FFFFFF
    if cputype == CPU_TYPE_X86_64:
        return "x86_64h" if sub == 8 else "x86_64"
    if cputype == CPU_TYPE_ARM64:
        # ★ 포인터 인증 ABI 깃발(0x80000000)이 서면 arm64e 계열이다 — macOS 27 의 perl 번들 셋째 조각(lipo 'arm64e.x1')이 이 꼴
        return "arm64e" if (sub == 2 or subtype & 0x80000000) else "arm64"
    if cputype == CPU_TYPE_X86:
        return "i386"
    if cputype == CPU_TYPE_ARM64_32:
        return "arm64_32"
    if cputype == CPU_TYPE_ARM:
        return "arm"
    if cputype == CPU_TYPE_POWERPC:
        return "ppc"
    return "cpu%d" % cputype


def ver_str(v: int) -> str:
    """xxxx.yy.zz 꾸러미(앞 16비트 · 8 · 8) → '13.0' · '10.15.4'"""
    s = "%d.%d" % (v >> 16, (v >> 8) & 0xFF)
    return s + (".%d" % (v & 0xFF) if v & 0xFF else "")


def ver_tuple(s) -> tuple:
    out = []
    for part in str(s or "").strip().split("."):
        try:
            out.append(int(part))
        except ValueError:
            break
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def _lc_str(cmds: bytes, p: int, size: int, end: str) -> str:
    """적재 명령 안의 lc_str(cmd+8 의 오프셋 → NUL 로 끝나는 글). 명령 밖을 가리키면 ''."""
    if p + 12 > len(cmds):
        return ""
    o = struct.unpack(end + "I", cmds[p + 8:p + 12])[0]
    if o < 12 or o >= size:
        return ""
    raw = cmds[p + o:p + size]
    return raw.split(b"\0", 1)[0].decode("utf-8", "replace")


def _thin(f, off: int):
    """off 자리의 mach 머리 하나 → (이름, minos 글 또는 None, 의존 · rpath 글 묶음, 강한 의존 묶음, rpath 묶음).
    읽지 못하면 None. (앞 셋은 예전 모양 그대로 — 뒤 둘은 번들 안 의존 확인용)"""
    f.seek(off)
    head = f.read(32)
    if len(head) < 28 or head[:4] not in THIN_MAGICS:
        return None
    end = "<" if head[:4] in THIN_MAGICS[:2] else ">"
    is64 = head[:4] in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf")
    cputype, subtype, _ftype, ncmds, sizeofcmds = struct.unpack(end + "iIIII", head[4:24])
    hsize = 32 if is64 else 28
    if ncmds > 0x10000 or sizeofcmds > 0x1000000:          # 깨진 머리 — 엉뚱하게 큰 값을 읽지 않는다
        return _cpu_name(cputype, subtype), None, (), (), ()
    f.seek(off + hsize)
    cmds = f.read(sizeofcmds)
    minos, old = None, None
    refs, deps, rpaths = [], [], []
    p = 0
    for _ in range(ncmds):
        if p + 8 > len(cmds):
            break
        cmd, size = struct.unpack(end + "II", cmds[p:p + 8])
        if size < 8:
            break
        if cmd == LC_BUILD_VERSION and p + 16 <= len(cmds):
            plat, mo = struct.unpack(end + "II", cmds[p + 8:p + 16])
            if plat == PLATFORM_MACOS:
                minos = ver_str(mo)
        elif cmd == LC_VERSION_MIN_MACOSX and p + 12 <= len(cmds):
            old = ver_str(struct.unpack(end + "I", cmds[p + 8:p + 12])[0])
        elif cmd in REF_CMDS:
            t = _lc_str(cmds, p, size, end)
            if t:
                refs.append(t)
                if cmd == LC_RPATH:
                    rpaths.append(t)
                elif cmd in STRONG_DEP_CMDS:
                    deps.append(t)
        p += size
    return _cpu_name(cputype, subtype), (minos or old), tuple(refs), tuple(deps), tuple(rpaths)


def slices(path) -> list:
    """Mach-O 파일의 슬라이스 [(이름, minos 또는 None)]. Mach-O 가 아니면 []."""
    return [s[:2] for s in slices_full(path)]


def slices_full(path) -> list:
    """slices 와 같되 슬라이스마다 의존 dylib · rpath 글도 [(이름, minos, (경로…), (강한 의존…), (rpath…))]."""
    try:
        with open(path, "rb") as f:
            magic = f.read(8)
            if magic[:4] in THIN_MAGICS:
                one = _thin(f, 0)
                return [one] if one else []
            if magic[:4] not in FAT_MAGICS or len(magic) < 8:
                return []
            n = struct.unpack(">I", magic[4:8])[0]
            # ★ 자바 class 파일도 머리가 cafebabe 다 — 그쪽은 이 자리가 판 번호(45 이상)라 슬라이스 수로 가린다(file(1) 과 같은 꾀).
            if n == 0 or n > 30:
                return []
            is64 = magic[:4] == b"\xca\xfe\xba\xbf"
            ent = 32 if is64 else 20
            table = f.read(n * ent)
            out = []
            for i in range(n):
                e = table[i * ent:(i + 1) * ent]
                if len(e) < ent:
                    break
                if is64:
                    _ct, _st, off = struct.unpack(">iIQ", e[:16])
                else:
                    _ct, _st, off = struct.unpack(">iII", e[:12])
                one = _thin(f, off)
                if one:
                    out.append(one)
            return out
    except OSError:
        return []


def is_macho(path) -> bool:
    try:
        with open(path, "rb") as f:
            m = f.read(8)
    except OSError:
        return False
    if m[:4] in THIN_MAGICS:
        return True
    # ★ fat 머리는 자바 class 와 같다 — 슬라이스 수(1~30)까지 봐야 class 파일을 'x86_64 없음' 으로 잡지 않는다
    return m[:4] in FAT_MAGICS and len(m) == 8 and 0 < struct.unpack(">I", m[4:8])[0] <= 30


def macho_files(app) -> list:
    """번들(Contents) 안 모든 Mach-O — 실행 권한 · 확장자가 아니라 파일 머리로 고른다(doctor 와 같은 규칙 · 링크는 뺀다)."""
    out = []
    for root, _dirs, files in os.walk(Path(app) / "Contents"):
        for fn in files:
            p = Path(root) / fn
            if not p.is_symlink() and p.is_file() and is_macho(p):
                out.append(p)
    return sorted(out)


def exe_archs(app) -> list:
    exe = Path(app) / "Contents" / "MacOS" / (paths.info_plist(app).get("CFBundleExecutable") or Path(app).stem)
    return [s[0] for s in slices(exe)]


def edition(app) -> str:
    a = set(exe_archs(app))
    x, m = bool(a & set(X86_NAMES)), bool(a & set(ARM_NAMES))
    return "universal" if x and m else "x86_64" if x else "arm64" if m else ""


def want_names(want: str) -> tuple:
    return X86_NAMES if want.startswith("x86_64") else ARM_NAMES if want.startswith("arm64") else (want,)


def build_host_prefixes() -> tuple:
    """빌드 맥의 자리 앞머리 — /opt/homebrew · /usr/local/ · 이 사용자의 홈(진짜 홈과 HOME 둘 다, 링크 풀어서)."""
    homes = []
    for h in (paths.real_home(), Path.home().resolve()):
        t = str(h).rstrip("/") + "/"
        if t != "/" and t not in homes:
            homes.append(t)
    return BUILD_HOST_PREFIXES + tuple(homes)


def _at_path(p: str, ldir: str, edir: str) -> str:
    if p.startswith("@loader_path"):
        return ldir + p[len("@loader_path"):]
    if p.startswith("@executable_path"):
        return edir + p[len("@executable_path"):]
    return p


def missing_deps(app, f, slice_, main_rpaths=()) -> list:
    """f 의 그 슬라이스가 가리키는 번들 안 의존(@rpath · @loader_path · @executable_path) 중 실제 파일이 없는 것.
    @rpath 는 그 파일의 rpath + 앱 실행 파일의 rpath 로 찾는다(dyld 가 플러그인 dlopen 때 쓰는 줄). 시스템 자리는 보지 않는다
    (공유 캐시라 파일이 없다). arch_gate.sh 의 missing_deps 와 같은 규칙."""
    app = str(Path(app))
    ldir = os.path.dirname(str(f))
    edir = app + "/Contents/MacOS"
    i = ldir.find("/Contents/MacOS", len(app))          # 번들 안 둘째 앱(QtWebEngineProcess.app)이면 그 앱의 MacOS
    if i >= 0 and (ldir[i:] == "/Contents/MacOS" or ldir[i:].startswith("/Contents/MacOS/")):
        edir = ldir[:i] + "/Contents/MacOS"
    rps = tuple(slice_[4]) + tuple(main_rpaths)
    gone = []
    for d in slice_[3]:
        if d.startswith("@rpath/"):
            rest = d[len("@rpath/"):]
            if not any(os.path.exists(os.path.join(_at_path(rp, ldir, edir), rest)) for rp in rps):
                gone.append(d)
        elif d.startswith(("@loader_path/", "@executable_path/")):
            if not os.path.exists(_at_path(d, ldir, edir)):
                gone.append(d)
    return gone


def check(app, want: str, max_minos=None, plist: bool = True) -> dict:
    """번들 정적 게이트(갈래 A 의 arch_gate.sh — build-x86_64.sh 가 부르는 게이트 — 와 같은 규칙).

    missing  — want 슬라이스가 없는 파일 [(상대 경로, '담은 판들')] · want 가 x86_64 면 맨 x86_64 슬라이스만 친다
    too_new  — want 슬라이스의 minos 가 max_minos 를 넘는 파일 [(상대 경로, minos)]
    bad_path — (x86_64 판만) want 슬라이스의 의존 · rpath 가 빌드 맥 자리를 가리키는 파일 [(상대 경로, '경로들')]
    dangling — (x86_64 판만) Qt 쪽(MacOS · Frameworks · PlugIns) 파일의 번들 안 강한 의존 중 실제로 없는 것 [(상대 경로, '의존들')]
               (2026-12 공식 Qt 에 QtSerialPort 가 없어 nmea 위치 플러그인이 없는 프레임워크를 가리킨 채 실린 일)
    plist_min — Info.plist 의 LSMinimumSystemVersion(없으면 '') · plist_bad: 그 값이 max_minos 를 넘는가
    top      — want 슬라이스 minos 의 최대값(넘지 않았을 때 '모두 ≤' 를 보일 때)"""
    app = Path(app)
    # ★ arch_gate.sh 는 lipo -archs 에 맨 'x86_64' 가 있어야 하고 minos · 의존도 그 슬라이스(-arch x86_64)만 본다 — 같게 맞춘다
    names = ("x86_64",) if want == "x86_64" else want_names(want)
    # ★ 빌드 맥 경로는 인텔판 규칙이다(arch_gate.sh). 애플 실리콘판은 build.sh 게이트처럼 아키텍처만 본다 — 늘던 실패를 만들지 않게
    bad_pre = build_host_prefixes() if want.startswith("x86_64") else ()
    lim = ver_tuple(max_minos) if max_minos else None
    files = macho_files(app)
    missing, too_new, bad_path, dangling = [], [], [], []
    top = None
    main_rp = ()
    if bad_pre:
        exe = app / "Contents" / "MacOS" / (paths.info_plist(app).get("CFBundleExecutable") or app.stem)
        main_rp = tuple(r for s in slices_full(exe) if s[0] in names for r in s[4])
    for p in files:
        ss = slices_full(p)
        rel = str(p.relative_to(app))
        hit = [s for s in ss if s[0] in names]
        if not hit:
            missing.append((rel, " ".join(s[0] for s in ss) or "?"))
            continue
        if bad_pre:
            bad = sorted({r for s in hit for r in s[2] if r.startswith(bad_pre)})
            if bad:
                bad_path.append((rel, " ".join(bad[:3])))
            if rel.startswith(QT_SIDE):
                gone = sorted({d for s in hit for d in missing_deps(app, p, s, main_rp)})
                if gone:
                    dangling.append((rel, " ".join(gone[:3])))
        mins = [s[1] for s in hit if s[1]]
        if not mins:
            continue
        # ★ 같은 계열 슬라이스가 둘(x86_64 + x86_64h)이면 낮은 쪽이 돈다고 보지 않는다 — 모두 넘지 않아야 한다
        worst = max(mins, key=ver_tuple)
        if top is None or ver_tuple(worst) > ver_tuple(top):
            top = worst
        if lim and ver_tuple(worst) > lim:
            too_new.append((rel, worst))
    pm = str(paths.info_plist(app).get("LSMinimumSystemVersion") or "") if plist else ""
    return {"files": len(files), "missing": missing, "too_new": too_new, "bad_path": bad_path, "dangling": dangling,
            "top": top or "",
            "plist_min": pm, "plist_bad": bool(plist and lim and pm and ver_tuple(pm) > lim)}


def host_is_arm64() -> bool:
    """이 맥의 하드웨어가 애플 실리콘인가 — 로제타 아래에서 돌아도 참."""
    try:
        r = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0 and r.stdout.strip() in ("0", "1"):
            return r.stdout.strip() == "1"
    except (OSError, subprocess.TimeoutExpired):
        pass
    return platform.machine() == "arm64"


ROSETTA_RUNTIME = ("/Library/Apple/usr/libexec/oah/libRosettaRuntime", "/usr/libexec/rosetta/runtime")


def rosetta_ok() -> bool:
    """x86_64 프로그램이 이 맥에서 돌 수 있는가 — 인텔 맥이면 늘 참, 애플 실리콘이면 로제타가 깔려 있어야.
    ★ 한 번 20초로 재던 때는 덮개를 닫은 DarkWake · 바쁜 맥에서 시간이 넘어 '로제타가 없습니다' 라 하고 인텔판 시험 17가지를
      건너뛰었다(2026-12-04 실측 — 로제타는 멀쩡했다). 깔려 있는지는 파일로 보고, 돌려 보기는 세 번까지 · 한 번에 60초.
      깔려 있는데 끝내 답이 없으면(잠든 맥) 참으로 본다 — 띄우는 쪽의 시간 제한이 진짜 고장을 잡는다. 돌려 봐서 '실패' 면 거짓."""
    if not host_is_arm64():
        return True
    installed = any(os.path.exists(p) for p in ROSETTA_RUNTIME)
    for _ in range(3 if installed else 1):
        try:
            return subprocess.run(["/usr/bin/arch", "-x86_64", "/usr/bin/true"], capture_output=True, timeout=60).returncode == 0
        except subprocess.TimeoutExpired:
            continue
        except OSError:
            return False
    return installed
