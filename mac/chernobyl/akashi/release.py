#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""판 내기(맥) — DMG 를 만들고, 태그를 달고, GitHub 에 판을 올린다. 바깥으로 나가는 단계마다 묻는다.

    python3 akashi/release.py --notes notes.md --dry-run   # 계획만
    python3 akashi/release.py --notes notes.md             # 한 단계씩 묻고
    python3 akashi/release.py --notes notes.md --skip-dmg  # 이미 만든 build/*.dmg 로
    python3 akashi/release.py --notes notes.md --resume    # 태그까지 나간 뒤 끊긴 판을 잇는다(태그가 HEAD 일 때만)
    python3 akashi/release.py --notes notes.md --intel     # 인텔판(build-x86_64/)도 같은 릴리스에 함께

★ 규칙(지금까지의 판과 같게)
  태그는 mac-<판>-r<번호> — 번호는 그 판의 가장 큰 r 번호 + 1 을 스스로 셈한다. 'v' 로 시작하는 태그는
  만들지 않는다(윈도우 판의 태그와 섞인다). 판 이름은 '<앱 이름> <판> (r<번호>)'. --latest 로 올린다.
★ 왜 이렇게 묻나
  푸시·태그·판은 공개다. 한 번 나가면 받아 간 사람이 있을 수 있다. 사용자의 허락 없이 나가지 않도록
  단계마다 묻고, --dry-run 으로 먼저 보게 한다. 알림 글(--notes)이 없으면 하지 않는다.
★ 확인하는 것
  mac/chernobyl 에 커밋 안 한 변경이 없는지 · 가지가 올라가 있는지(아니면 올릴지 묻는다) ·
  빌드본 서명 · 빌드본 화면(html)이 소스와 같은지(자원만 바꾼 빌드가 옛것을 남긴 일이 있었다).
★ 인텔판(x86_64 · macOS 13 — build-x86_64.sh)
  --intel 을 주면 build-x86_64/ 의 인텔판 빌드본으로 같은 릴리스에 Hanishiki-<판>-intel.dmg 를 함께 올린다(사용자 결정: 앱은 따로,
  판은 같이). 인텔판도 애플 실리콘판과 같은 확인(서명 · 판 번호 · 화면)을 받고, 실행 파일이 x86_64 · 최소 macOS ≤ 13.0 인지
  본다. 알림 글 끝에 인텔판 안내(--intel-notes 로 바꿀 수 있다)와 인텔판 '빌드에 쓴 것' 이 붙는다. --intel 이 없으면 예전과 똑같다
  (★ 검토 A6 — 기본으로 끼우면 지난 판에서 남은 인텔 빌드본의 옛 판 번호가 애플 실리콘판 릴리스를 막았다. 그래서 고르는 쪽으로).
"""
from __future__ import annotations

import argparse
import glob
import plistlib
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import arch, paths  # noqa: E402

CH = paths.CHERNOBYL
INTEL_DIR = CH / "build-x86_64"
INTEL_MINOS_MAX = (13, 0)


def run(cmd, cwd=None, check=False) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, cwd=str(cwd or paths.REPO), capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SystemExit("실패: %s\n%s" % (" ".join(cmd), (r.stderr or r.stdout).strip()[-600:]))
    return r


def git(*args) -> str:
    return run(["git"] + list(args)).stdout.strip()


def ask(q: str, yes: bool) -> bool:
    if yes:
        print("  " + q + " → 예(--yes)")
        return True
    try:
        return input("  " + q + " (y/N) ").strip().lower() in ("y", "yes", "ㅇ", "예", "네")
    except EOFError:
        return False


def next_tag(version: str) -> str:
    nums = [int(m.group(1)) for t in git("tag", "-l", "mac-%s-r*" % version).split()
            for m in [re.fullmatch(r"mac-%s-r(\d+)" % re.escape(version), t)] if m]
    return "mac-%s-r%d" % (version, (max(nums) if nums else 0) + 1)


def build_footer(app: Path, info: dict) -> str:
    """알림 글 끝에 붙이는 '빌드에 쓴 것' — 다른 맥에서 같은 것으로 다시 빌드할 때의 기준(장기 지원 점검)."""
    def out(cmd):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            return ((r.stdout or "") + (r.stderr or "")).strip()
        except Exception:
            return ""
    brew = {}
    for line in out(["brew", "list", "--versions", "qtbase", "qtwebengine", "cmake"]).splitlines():
        parts = line.split()
        if len(parts) >= 2:
            brew[parts[0]] = parts[-1]
    items = [
        "Qt %s" % brew.get("qtbase", "?"),
        "QtWebEngine %s" % brew.get("qtwebengine", "?"),
        "cmake %s" % brew.get("cmake", "?"),
        "최소 macOS %s" % (info.get("LSMinimumSystemVersion") or "?"),
    ] + bundle_items(app, out)
    return "\n\n---\n빌드에 쓴 것: " + " · ".join(items) + "\n"


def bundle_items(app: Path, out) -> list:
    """번들 안 도구의 판(파이썬 · ffmpeg · ffprobe · deno · rclone) — 애플 실리콘판 · 인텔판이 함께 쓴다."""
    macos = app / "Contents" / "MacOS"
    tools = app / "Contents" / "Resources" / "tools"
    def first(text, pat):
        m = re.search(pat, text)
        return m.group(1) if m else "?"
    py = app / "Contents" / "Resources" / "python_env" / "bin" / "python3"
    return [
        "파이썬 %s" % first(out([str(py), "-I", "-B", "--version"]), r"Python (\S+)"),
        "ffmpeg %s" % first(out([str(macos / "ffmpeg"), "-version"]), r"ffmpeg version (\S+)"),
        "ffprobe %s" % first(out([str(macos / "ffprobe"), "-version"]), r"ffprobe version (\S+)"),
        "deno %s" % first(out([str(macos / "deno"), "--version"]), r"deno (\S+)"),
        "rclone %s" % first(out([str(tools / "rclone"), "version"]), r"rclone (v\S+)"),
    ]


# ── 인텔판(x86_64) ─────────────────────────────────────────────────────────
def find_intel_app():
    """build-x86_64/ 의 인텔판 빌드본(우리 앱 · 없으면 None)."""
    for c in sorted(glob.glob(str(INTEL_DIR / "*.app"))):
        if paths.is_our_app(c):
            return Path(c)
    return None


def intel_dmg(folder: Path = INTEL_DIR):
    """가장 새 인텔판 DMG(이름이 -intel.dmg 로 끝나는 것)."""
    dmgs = sorted(glob.glob(str(folder / "*-intel.dmg")), key=lambda p: Path(p).stat().st_mtime)
    return dmgs[-1] if dmgs else None


def arm_dmgs(folder: Path) -> list:
    """애플 실리콘판 DMG 후보 — 오래된 것부터. 인텔판(-intel.dmg)은 섞지 않는다."""
    return sorted((p for p in glob.glob(str(folder / "*.dmg")) if not p.endswith("-intel.dmg")),
                  key=lambda p: Path(p).stat().st_mtime)


def ver_tuple(v) -> tuple:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (999,)


def sign_extra_problems(app: Path, who_text: str, label: str) -> list:
    """서명의 남은 두 가지 — 시간 도장 · 캡처용 Chrome(검토 r58).
    ★ 시간 도장이 없으면 인증서가 만료된 뒤(2027-01-17) 이미 내려받은 판의 codesign --verify 가 실패한다(codesign_app.sh 의
      STRICT_SIGN 설명). ★ --deep 은 Resources 안의 Chromium.app 을 자료로 봉인만 해서, 그 안이 서명되지 않았어도 통과했다 —
      r58 후보 인텔판의 Chrome 이 그랬다. 따로 본다."""
    p = []
    if "Signature=adhoc" not in who_text and "Timestamp=" not in who_text:
        p.append("%s 서명에 시간 도장이 없습니다 — 인증서가 만료되면(2027-01-17) 받은 판의 서명 검사가 실패합니다. "
                 "네트워크가 되는 곳에서 다시 빌드하십시오" % label)
    chrome = app / "Contents" / "Resources" / "chromium" / "Chromium.app"
    if chrome.exists() and run(["codesign", "--verify", "--strict", str(chrome)]).returncode != 0:
        p.append("%s 의 캡처용 Chrome(Chromium.app)이 서명 검증을 통과하지 못합니다 — 다시 빌드하십시오" % label)
    return p


def intel_problems(app: Path, info: dict, want_bv: str, check_bv: bool) -> list:
    """인텔판 빌드본 확인 — 애플 실리콘판과 같은 것 + 아키텍처 · 최소 macOS."""
    p = []
    if check_bv and str(info.get("CFBundleVersion") or "") != want_bv:
        p.append("인텔판 판 번호 %s 가 낼 판(%s)과 다릅니다 — ./build-x86_64.sh 로 다시 빌드하십시오(애플 실리콘판만 내려면 --intel 없이)"
                 % (info.get("CFBundleVersion") or "?", want_bv))
    if (INTEL_DIR / ".build.lock").exists():
        p.append("인텔판 빌드가 아직 도는 중입니다(build-x86_64/.build.lock)")
    if run(["codesign", "--verify", "--deep", "--strict", str(app)]).returncode != 0:
        p.append("인텔판 서명이 틀립니다")
    who = run(["codesign", "-dvv", str(app)])
    if "Signature=adhoc" in (who.stderr or "") + (who.stdout or ""):
        p.append("인텔판이 ad-hoc 서명입니다")
    p += sign_extra_problems(app, (who.stderr or "") + (who.stdout or ""), "인텔판")
    # ★ lipo 가 아니라 파일 머리로(lib/arch) — lipo 는 CLT 껍데기라 CLT 가 깨지면 빈 값이다(make_dmg.sh 와 같은 까닭)
    archs = [s[0] for s in arch.slices(paths.exe_of(app))]
    if "x86_64" not in archs:
        p.append("인텔판 실행 파일에 x86_64 가 없습니다(%s)" % (" ".join(archs) or "?"))
    if ver_tuple(info.get("LSMinimumSystemVersion") or "99") > INTEL_MINOS_MAX:
        p.append("인텔판 최소 macOS %s 가 13.0 을 넘습니다 — Ventura 에서 안 뜹니다" % info.get("LSMinimumSystemVersion"))
    src_html, app_html = CH / "resources" / "html" / "index.html", app / "Contents" / "Resources" / "html" / "index.html"
    if app_html.exists() and src_html.read_bytes() != app_html.read_bytes():
        p.append("인텔판 화면이 소스와 다릅니다 — 다시 빌드하십시오")
    return p


def dmg_problems(dmg: str, want_edition: str, want_bv: str, check_bv: bool) -> list:
    """올리기 직전 — DMG 를 읽기 전용으로 붙여 안에 든 앱이 그 자리의 판(arm64 · x86_64)과 낼 판 번호인지 본다.
    ★ 파일 이름 · 날짜로만 고르면, 깨진 CLT 로 make_dmg.sh 가 인텔 앱을 애플 실리콘 이름으로 담았거나(2026-12 검토) 지난 판의
      -intel.dmg 가 남아 있을 때 그대로 올라간다. 안을 직접 본다(hdiutil · 파일 머리 — CLT 없이)."""
    import tempfile
    p = []
    dmg = str(Path(dmg).resolve())          # run() 은 저장소 맨 위에서 돈다 — 상대 경로면 엉뚱한 자리를 본다
    mnt = tempfile.mkdtemp(prefix="hanishiki-dmgcheck-")
    r = run(["hdiutil", "attach", dmg, "-nobrowse", "-readonly", "-noverify", "-quiet", "-mountpoint", mnt])
    if r.returncode != 0:
        return ["%s 를 열지 못했습니다(%s)" % (Path(dmg).name, (r.stderr or "").strip()[-120:])]
    try:
        apps = [c for c in sorted(Path(mnt).glob("*.app")) if paths.is_our_app(c)]
        if not apps:
            p.append("%s 안에 앱이 없습니다" % Path(dmg).name)
        else:
            ed = arch.edition(apps[0])
            if ed != want_edition:
                p.append("%s 안의 앱이 %s 판입니다(%s 이어야 함) — make_dmg.sh 를 다시 하십시오" % (Path(dmg).name, ed or "?", want_edition))
            bv = str(paths.info_plist(apps[0]).get("CFBundleVersion") or "")
            if check_bv and bv != want_bv:
                p.append("%s 안의 앱 판 번호 %s 가 낼 판(%s)과 다릅니다 — 지난 DMG 입니다" % (Path(dmg).name, bv or "?", want_bv))
    finally:
        run(["hdiutil", "detach", mnt, "-quiet"])
        try:
            Path(mnt).rmdir()
        except OSError:
            pass
    return p


def intel_section(info: dict, dmg_name: str, extra: str = "") -> str:
    """알림 글에 붙이는 인텔판 안내 — --intel-notes 가 있으면 그 글로."""
    if extra.strip():
        return "\n\n" + extra.strip() + "\n"
    return ("\n\n### 인텔 맥(x86_64)\n"
            "인텔 맥(macOS %s 이상 — 2014년형 MacBook Pro 처럼 OpenCore Legacy Patcher 로 Ventura 를 올린 맥 포함)은 "
            "`%s` 를 받으십시오. 애플 실리콘 맥은 -intel 이 없는 DMG 입니다. 설정 · 수집물 폴더는 같습니다.\n"
            % (info.get("LSMinimumSystemVersion") or "13.0", dmg_name))


def intel_footer(app: Path, info: dict) -> str:
    """인텔판 '빌드에 쓴 것' — 공식 Qt(universal) 를 쓰므로 판은 번들 안 QtCore 에서 읽는다."""
    def out(cmd):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            return ((r.stdout or "") + (r.stderr or "")).strip()
        except Exception:
            return ""
    try:   # 프레임워크의 Info.plist 는 Contents/ 가 아니라 Resources/ 에 있다(paths.info_plist 로는 못 읽는다)
        with open(app / "Contents" / "Frameworks" / "QtCore.framework" / "Resources" / "Info.plist", "rb") as f:
            qt = plistlib.load(f).get("CFBundleVersion")
    except (OSError, ValueError, plistlib.InvalidFileException):
        qt = None
    chrome = paths.info_plist(app / "Contents" / "Resources" / "chromium" / "Chromium.app").get("CFBundleShortVersionString")
    items = [
        "Qt %s (공식)" % (qt or "?"),
        "최소 macOS %s" % (info.get("LSMinimumSystemVersion") or "?"),
        "캡처 Chrome %s" % (chrome or "?"),
    ] + bundle_items(app, out)
    return "인텔판(x86_64): " + " · ".join(items) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="판 내기(맥) — DMG · 태그 · GitHub 판. 단계마다 묻는다")
    ap.add_argument("--notes", required=True, help="판 알림 글(마크다운 파일)")
    ap.add_argument("--tag", help="태그를 직접 정한다(기본: 다음 r 번호를 셈)")
    ap.add_argument("--skip-dmg", action="store_true", help="make_dmg.sh 를 건너뛰고 build/*.dmg 를 쓴다")
    ap.add_argument("--dry-run", action="store_true", help="계획만 보이고 아무것도 하지 않는다")
    ap.add_argument("--yes", action="store_true", help="묻지 않는다 — 사용자가 이미 허락한 때만")
    ap.add_argument("--resume", action="store_true",
                    help="태그까지 나간 뒤 끊긴 판을 잇는다 — 태그가 지금 HEAD 를 가리킬 때만 · 이미 만든 DMG 를 쓴다")
    ap.add_argument("--intel", action="store_true", help="build-x86_64/ 의 인텔판도 같은 릴리스에 올린다(없으면 애플 실리콘판만)")
    ap.add_argument("--intel-notes", help="알림 글에 붙일 인텔판 안내(마크다운 파일 — 없으면 기본 안내 한 단락)")
    a = ap.parse_args()

    # ★ 절대 경로로 — 명령마다 작업 폴더가 달라(gh 는 저장소 뿌리에서) 상대 경로면 알림 글을 못 찾았다(r47 첫 시도)
    notes = Path(a.notes).resolve()
    if not notes.is_file() or not notes.read_text("utf-8").strip():
        print("알림 글이 없거나 비었습니다 — 판을 내지 않습니다")
        return 2
    app = paths.find_build_app()
    if not app:
        print("빌드본이 없습니다 — ./build.sh 부터")
        return 2
    info = paths.info_plist(app)
    # ★ 판 번호는 저장소의 VERSION 파일 — make_dmg.sh 와 같다. 앱의 CFBundleShortVersionString 에는
    #   판 번호가 아니라 암호명(上野 등)이 들어 있어, 그것으로 셈하면 'mac-上野-r1' 같은 태그가 나왔다.
    vf = paths.REPO / "VERSION"
    version = vf.read_text("utf-8").strip() if vf.is_file() else str(info.get("CFBundleVersion") or "")
    if not re.fullmatch(r"\d+(\.\d+){1,3}", version):
        print("판 번호를 읽지 못했습니다(VERSION: %r)" % version)
        return 2
    name = str(info.get("CFBundleName") or info.get("CFBundleExecutable") or "Hanishiki")
    tag = a.tag or next_tag(version)
    if tag.startswith("v"):
        print("'v' 로 시작하는 태그는 만들지 않습니다: " + tag)
        return 2
    tag_exists = bool(git("tag", "-l", tag))
    if tag_exists and not a.resume:
        print("태그가 이미 있습니다: " + tag + " (태그까지 나간 뒤 끊겼으면 --resume)")
        return 2
    if tag_exists and git("rev-list", "-n", "1", tag) != git("rev-parse", "HEAD"):
        print("태그 %s 가 지금 HEAD 를 가리키지 않습니다 — 잇지 않습니다" % tag)
        return 2
    tag_pushed = tag_exists and bool(git("ls-remote", "--tags", "origin", "refs/tags/" + tag))
    title = "%s %s (%s)" % (name, version, tag.rsplit("-", 1)[-1])
    # ★ 빌드본의 판 번호(CFBundleVersion)는 build.sh 가 '다음 릴리스 번호' 로 적는다 — 낼 태그와 맞아야 고침 꾸러미가 판을 가른다
    rnum = tag.rsplit("-r", 1)[-1]
    want_bv = "%s.%s" % (".".join(version.split(".")[:2]), rnum)
    have_bv = str(info.get("CFBundleVersion") or "")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    head = git("rev-parse", "--short", "HEAD")

    # ── 확인 ────────────────────────────────────────────────────────────
    problems = []
    if rnum.isdigit() and have_bv != want_bv:
        problems.append("빌드본 판 번호 %s 가 낼 판(%s)과 다릅니다 — 다시 빌드하십시오" % (have_bv or "?", want_bv))
    dirty = [l for l in git("status", "--porcelain", "--", str(CH)).splitlines()
             if not l.startswith("??") and "/build/" not in l]
    if dirty:
        # ★ git() 이 출력 앞뒤 공백을 걷어 첫 줄의 ' M' 이 'M' 이 된다 — l[3:] 로 자르면 첫 경로의 첫 글자가 잘렸다. 칸으로 가른다.
        problems.append("커밋 안 한 변경이 있습니다: " + ", ".join(l.split(None, 1)[-1] for l in dirty[:5]))
    if (CH / "build" / ".build.lock").exists():
        problems.append("빌드가 아직 도는 중입니다(build/.build.lock)")
    sig = run(["codesign", "--verify", "--deep", "--strict", str(app)])
    if sig.returncode != 0:
        problems.append("빌드본 서명이 틀립니다")
    who = run(["codesign", "-dvv", str(app)])
    if "Signature=adhoc" in (who.stderr or "") + (who.stdout or ""):
        problems.append("빌드본이 ad-hoc 서명입니다 — 받는 사람마다 앱의 신원이 바뀌어 권한이 초기화됩니다(인증서 만료 · 없음)")
    problems += sign_extra_problems(app, (who.stderr or "") + (who.stdout or ""), "빌드본")
    src_html, app_html = CH / "resources" / "html" / "index.html", app / "Contents" / "Resources" / "html" / "index.html"
    if app_html.exists() and src_html.read_bytes() != app_html.read_bytes():
        problems.append("빌드본 화면이 소스와 다릅니다 — 다시 빌드하십시오")
    # ★ 인텔판 — --intel 일 때만 함께 낸다(주지 않으면 build-x86_64/ 에 무엇이 남아 있든 예전처럼 애플 실리콘판만)
    intel = find_intel_app() if a.intel else None
    if a.intel_notes and not a.intel:
        problems.append("--intel-notes 는 --intel 과 함께만 씁니다")
    if a.intel and not intel:
        problems.append("--intel 인데 build-x86_64/ 에 인텔판 빌드본이 없습니다 — ./build-x86_64.sh 로 빌드하십시오")
    intel_info = paths.info_plist(intel) if intel else {}
    intel_extra = ""
    if intel:
        problems += intel_problems(intel, intel_info, want_bv, rnum.isdigit())
        if a.intel_notes:
            ip = Path(a.intel_notes).resolve()
            if not ip.is_file():
                problems.append("인텔판 안내 글이 없습니다: " + str(ip))
            else:
                intel_extra = ip.read_text("utf-8")
        if (a.skip_dmg or a.resume) and not intel_dmg():
            problems.append("인텔판 DMG(build-x86_64/*-intel.dmg)가 없습니다 — --skip-dmg 를 빼거나 --intel 을 빼십시오")
    run(["git", "fetch", "-q", "origin", branch])
    ahead = git("rev-list", "--count", "origin/%s..HEAD" % branch) or "?"

    print("판 내기 — %s" % title)
    print("  가지 %s @ %s · 올라가지 않은 커밋 %s개" % (branch, head, ahead))
    print("  태그 %s · 알림 글 %s (%d줄)" % (tag, paths.short(notes), len(notes.read_text("utf-8").splitlines())))
    if intel:
        print("  인텔판 %s (함께 올림 · --intel)" % paths.short(intel))
    for p in problems:
        print("  ✗ " + p)
    if problems:
        print("멈춤 — 위 문제를 먼저")
        return 1
    steps = []
    if ahead not in ("0", "?"):
        steps.append(("git push origin " + branch, ["git", "push", "origin", branch], True))
    if not a.skip_dmg and not a.resume:
        steps.append(("./make_dmg.sh", ["./make_dmg.sh"], False))
        if intel:
            steps.append(("./make_dmg.sh %s (인텔판)" % paths.short(intel), ["./make_dmg.sh", str(intel)], False))
    if not tag_exists:
        steps.append(("git tag -a %s -m '%s'" % (tag, title), ["git", "tag", "-a", tag, "-m", title], False))
    if not tag_pushed:
        steps.append(("git push origin " + tag, ["git", "push", "origin", tag], True))
    steps.append(("gh release create %s <dmg>%s --title '%s' --notes-file <알림> --latest"
                  % (tag, " <인텔 dmg>" if intel else "", title), None, True))
    print("  할 일:")
    for s, _, outward in steps:
        print("    %s %s" % ("↗" if outward else "·", s))
    if a.dry_run:
        print("--dry-run — 아무것도 하지 않았습니다 (↗ = 바깥으로 나감)")
        return 0

    for label, cmd, outward in steps:
        if outward and not ask("바깥으로 나갑니다 — %s ?" % label, a.yes):
            print("멈춤 — 여기까지 한 것: 위 단계들")
            return 1
        if cmd is None:   # gh release
            dmgs = arm_dmgs(CH / "build")
            if not dmgs:
                print("DMG 가 없습니다")
                return 1
            assets = [dmgs[-1]]
            body = notes.read_text("utf-8").rstrip()
            footer = build_footer(app, info)
            if intel:
                idmg = intel_dmg()
                if not idmg:
                    print("인텔판 DMG 가 없습니다(build-x86_64/*-intel.dmg) — 빼려면 --intel 없이")
                    return 1
                assets.append(idmg)
                body += intel_section(intel_info, Path(idmg).name, intel_extra).rstrip()
                footer += intel_footer(intel, intel_info)
            bad = dmg_problems(assets[0], "arm64", want_bv, rnum.isdigit())
            if intel:
                bad += dmg_problems(assets[1], "x86_64", want_bv, rnum.isdigit())
            if bad:
                for b in bad:
                    print("  ✗ " + b)
                print("멈춤 — 올리지 않았습니다")
                return 1
            full = Path(str(notes) + ".with_build.md")
            full.write_text(body + footer, "utf-8")
            cmd = ["gh", "release", "create", tag] + assets + ["--title", title, "--notes-file", str(full), "--latest"]
        cwd = CH if cmd[0].startswith("./") else paths.REPO
        print("  … " + label)
        r = run(cmd, cwd=cwd)
        out = (r.stdout or "").strip().splitlines()
        if r.returncode != 0:
            print("  실패(%d): %s" % (r.returncode, (r.stderr or r.stdout).strip()[-400:]))
            return 1
        if out:
            print("    " + out[-1][:200])
    print("통과 — %s 를 냈습니다" % title)
    return 0


if __name__ == "__main__":
    sys.exit(main())
