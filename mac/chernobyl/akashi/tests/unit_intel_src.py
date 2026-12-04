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


def restore_behaviour() -> None:
    """데이터 백업·복원.command 의 복원을 가짜 홈에서 돌린다(검토 r58).
    ★ /Volumes 를 훑지 않게 그 자리를 시험 폴더로 바꾼 사본을 돌린다(바깥 디스크를 건드리지 않는다)."""
    import shutil
    import tempfile
    src = (CHERNOBYL / "resources/dmg/데이터 백업·복원.command").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="akashi-restore-") as td:
        t = Path(td)
        body = src.replace("/Volumes/*", str(t / "vols") + "/*").replace('"/Applications"/*.app', str(t / "noapps") + "/*.app")
        check("/Volumes" not in body, "복원 시험: 사본은 /Volumes 를 보지 않는다")
        (t / "r.sh").write_text(body, encoding="utf-8")
        home = t / "home"
        sup = home / "Library" / "Application Support"

        def setup() -> None:
            shutil.rmtree(home, ignore_errors=True)
            (home / ".Trash").mkdir(parents=True)
            sup.mkdir(parents=True)
            d = home / "Desktop" / BK / "데이터"
            (home / "Desktop" / BK).mkdir(parents=True, exist_ok=True)
            (home / "Desktop" / BK / ".hanishiki_backup_ok").write_text("verified\n")   # 검증을 통과한 백업의 표시
            (d / "llm").mkdir(parents=True)
            (d / "hanishiki_config.json").write_text("{}")
            (t / "vols").mkdir(exist_ok=True)

        # ★ pgrep 은 기계 전체를 본다 — 사용자의 앱이나 격리 사본(실행 파일 이름이 같다)이 떠 있으면 '앱이 실행 중' 으로 멈춰
        #   시험이 엉뚱하게 실패했다(검토 r58). 가짜 pgrep 을 PATH 맨 앞에 둔다(1 = 안 떠 있음 · 0 = 떠 있음).
        stub = t / "stub"
        stub.mkdir()
        BK = "ハンイシキ_백업_2001-01-01_000000"

        def pgrep(running: bool) -> None:
            (stub / "pgrep").write_text("#!/bin/sh\nexit %d\n" % (0 if running else 1))
            (stub / "pgrep").chmod(0o755)

        def run(answers: str = "2\n1\ny\n", script: Path = t / "r.sh") -> str:
            r = subprocess.run(["/bin/bash", str(script)], input=answers, capture_output=True, text=True,
                               env=dict(os.environ, HOME=str(home), PATH="%s:%s" % (stub, os.environ.get("PATH", ""))),
                               timeout=60)
            return r.stdout + r.stderr

        pgrep(False)

        setup()
        out = run()
        check((sup / "Hanishiki" / "hanishiki_config.json").exists() and "복원 완료" in out,
              "복원: 앱을 한 번도 켜지 않은 맥(자료 폴더 없음) → 새 위치에 바로 들어간다")
        setup()
        (sup / "Hanishiki").mkdir()
        run()
        check((sup / "Hanishiki" / "hanishiki_config.json").exists() and not (sup / "Hanishiki" / "데이터").exists(),
              "복원: 빈 자료 폴더가 있어도 한 단계 밑('데이터/')에 넣지 않는다")
        setup()
        (sup / "Hanishiki").mkdir()
        (sup / "Hanishiki" / "software_render").write_text("")
        (sup / "Hanishiki" / "old.txt").write_text("x")
        run()
        check((sup / "Hanishiki" / "software_render").exists() and not (sup / "Hanishiki" / "old.txt").exists()
              and any(p.name.startswith("Hanishiki_교체전_") for p in (home / ".Trash").iterdir()),
              "복원: 지금 것은 휴지통으로 · software_render 는 이 맥의 것을 남긴다")
        setup()
        (home / "Desktop" / BK / "데이터" / "software_render").write_text("")
        out = run()
        # ★ 같은 인텔 맥으로 되돌리는 경우(백업 뒤 원본을 휴지통으로 · macOS 재설치) 지우면 본 창이 다시 검다 — 남기고 알린다(검토 r58 2차)
        check((sup / "Hanishiki" / "software_render").exists() and "백업에 든 software_render" in out,
              "복원: 백업에 든 software_render 는 지우지 않고 남겼다고 알린다")
        # 자료가 없던 맥에서 복사가 실패하면 반쯤 복사된 것을 앱이 읽지 않게 휴지통으로
        setup()
        bad = home / "Desktop" / BK / "데이터" / "archive_index.db"
        bad.write_text("x")
        bad.chmod(0)
        out = run()
        bad.chmod(0o644)
        check("복원에 실패했습니다" in out and not (sup / "Hanishiki").exists()
              and any(p.name.startswith("Hanishiki_복원실패_") for p in (home / ".Trash").iterdir()),
              "복원: 자료가 없던 맥에서 실패하면 반쯤 복사된 것을 휴지통으로 비킨다")
        # 백업 안에 복사된 이 파일로 열면 그 백업 자신을 고를 수 있다
        setup()
        inner = home / "Desktop" / BK / "r.sh"
        inner.write_text(body, encoding="utf-8")
        (home / "Desktop").rename(home / "Elsewhere")
        out = run(script=home / "Elsewhere" / BK / "r.sh")
        check("이 파일이 든 백업" in out and (sup / "Hanishiki" / "hanishiki_config.json").exists(),
              "복원: 백업 안의 이 파일로 열면 그 백업을 찾는다(바탕화면 · 디스크 맨 위가 아니어도)")
        (home / "Elsewhere").rename(home / "Desktop")
        setup()
        (sup / "Hanishiki").mkdir()
        (sup / "Hanishiki" / "keep.txt").write_text("x")
        pgrep(True)
        out = run()
        pgrep(False)
        check("앱이 실행 중입니다" in out and (sup / "Hanishiki" / "keep.txt").exists()
              and not (sup / "Hanishiki" / "hanishiki_config.json").exists(),
              "복원: 앱이 켜져 있으면 아무것도 바꾸지 않고 멈춘다")
        setup()
        out = run("0\n")
        check("대상 폴더: %s" % (sup / "Hanishiki") in out, "머리의 '대상 폴더' 는 둘 다 없으면 새 위치(복원할 자리와 같다)")
        # 백업 쪽 — 백업 옆에 적는 '되돌리는 법' 이 고친 복원과 같은 꼴인가(폴더 안의 것 · 받는 맥의 홈)
        setup()
        (sup / "Hanishiki").mkdir()
        (sup / "Hanishiki" / "hanishiki_config.json").write_text("{}")
        run("1\n1\nn\n")
        guides = list((home / "Desktop").glob("ハンイシキ_백업_2*/읽어주십시오_복원안내.txt"))
        g = guides[0].read_text(encoding="utf-8") if guides else ""
        check('mkdir -p "$HOME/Library/Application Support/Hanishiki" && cp -Rp "' in g
              and '/데이터/." "$HOME/Library/Application Support/Hanishiki/"' in g,
              "백업: 복원 안내의 명령이 폴더 안의 것을 받는 맥의 홈으로 옮긴다 (%d)" % len(guides))
        ok_marks = list((home / "Desktop").glob("ハンイシキ_백업_2*/.hanishiki_backup_ok"))
        check(any("2001-01-01" not in str(m) for m in ok_marks), "백업: 검증을 통과하면 표시(.hanishiki_backup_ok)를 남긴다")
        # ── 검토 r58 3차 ──
        import unicodedata
        # 같은 초에 두 번 — 앞의 백업 안에 한 벌이 더 들어가지 않고 따로 생긴다
        setup()
        (sup / "Hanishiki").mkdir()
        (sup / "Hanishiki" / "hanishiki_config.json").write_text("{}")
        run("1\n1\nn\n")
        run("1\n1\nn\n")
        made = sorted(d for d in (home / "Desktop").iterdir() if d.name != BK and (d / "데이터").is_dir())
        check(len(made) == 2 and all((d / ".hanishiki_backup_ok").exists() and not (d / "데이터" / "Hanishiki").exists() for d in made),
              "백업: 잇따라 두 번 해도 따로 생기고 앞의 백업 안에 겹쳐 들어가지 않는다 (%d)" % len(made))
        # 앱이 켜져 있으면 백업하지 않는다
        setup()
        (sup / "Hanishiki").mkdir()
        (sup / "Hanishiki" / "hanishiki_config.json").write_text("{}")
        pgrep(True)
        out = run("1\n1\nn\n")
        pgrep(False)
        check("앱이 실행 중입니다" in out and not [d for d in (home / "Desktop").iterdir() if d.name != BK],
              "백업: 앱이 켜져 있으면 하지 않는다")
        # 복사가 실패하면 그 백업을 '_불완전' 으로 바꾸고 표시를 남기지 않는다 · 복원 목록에서는 '검증 안 됨'
        setup()
        (sup / "Hanishiki").mkdir()
        (sup / "Hanishiki" / "hanishiki_config.json").write_text("{}")
        locked = sup / "Hanishiki" / "Cookies"
        locked.write_text("x")
        locked.chmod(0)
        run("1\n1\nn\n")
        locked.chmod(0o644)
        bad_bk = [d for d in (home / "Desktop").iterdir() if d.name.endswith("_불완전")]
        check(len(bad_bk) == 1 and not (bad_bk[0] / ".hanishiki_backup_ok").exists(),
              "백업: 복사가 실패한 백업은 '_불완전' 으로 이름을 바꾸고 검증 표시를 남기지 않는다")
        shutil.rmtree(sup / "Hanishiki")
        out = run("2\n2\nn\n")       # 1) 은 BK(검증됨) · 2) 가 _불완전 — 고르면 한 번 더 묻고, n 이면 그만둔다
        check("검증 안 됨" in out and "검증을 통과했다는 표시가 없습니다" in out and not (sup / "Hanishiki").exists(),
              "복원: 검증 표시가 없는 백업은 표를 붙이고, 고르면 한 번 더 묻는다")
        # HFS+ · exFAT 처럼 이름이 풀어쓴(NFD) 꼴이어도 찾는다 — APFS 는 받은 바이트를 그대로 두므로 NFD 이름으로 흉내 낸다
        setup()
        (home / "Desktop" / BK).rename(home / "Desktop" / unicodedata.normalize("NFD", BK))
        out = run("2\n1\n")
        check((sup / "Hanishiki" / "hanishiki_config.json").exists(), "복원: 이름이 NFD 인 백업 폴더(HFS+ · exFAT)도 찾는다")
        # exFAT 백업의 AppleDouble(._이름) — 짝이 있는 것은 걷는다
        setup()
        d = home / "Desktop" / BK / "데이터"
        (d / "._hanishiki_config.json").write_text("AD")
        (d / "._lonely").write_text("x")
        run("2\n1\n")
        check(not (sup / "Hanishiki" / "._hanishiki_config.json").exists() and (sup / "Hanishiki" / "._lonely").exists(),
              "복원: exFAT 백업의 '._이름'(짝이 있는 것)은 걷는다 · 짝 없는 것은 그대로")
        # 메뉴 번호의 앞 0 — '01' 은 1 번(8진수 · 오류가 아니다)
        setup()
        out = run("2\n01\n")
        check((sup / "Hanishiki" / "hanishiki_config.json").exists() and "value too great" not in out,
              "복원: 메뉴 번호 '01' 을 1 번으로 읽는다")
        # 자료 폴더가 다른 곳을 가리키는 링크여도 알맹이를 백업한다
        setup()
        real = home / "OtherDisk" / "HanishikiData"
        real.mkdir(parents=True)
        (real / "hanishiki_config.json").write_text("{}")
        (sup / "Hanishiki").symlink_to(real)
        run("1\n1\ny\n")
        made = [d for d in (home / "Desktop").iterdir() if d.name != BK and (d / "데이터").exists()]
        check(len(made) == 1 and not (made[0] / "데이터").is_symlink() and (made[0] / "데이터" / "hanishiki_config.json").is_file()
              and real.exists() and (sup / "Hanishiki").is_symlink(),
              "백업: 자료 폴더가 링크여도 알맹이를 복사하고, 원본(링크 · 알맹이)은 그대로 둔다")


def relocate_behaviour() -> None:
    """bundle_python.sh 의 relocate_shebangs — 빌드 맥 경로가 든 첫 줄을 옮겨도 되는 꼴로 바꾸고, 그대로 돈다(검토 r58)."""
    import tempfile
    sh = (CHERNOBYL / "scripts/bundle_python.sh").read_text(encoding="utf-8")
    m = re.search(r"^RELOC_L2=.*?^}\n", sh, re.S | re.M)
    check(m is not None, "bundle_python: relocate_shebangs 가 있다")
    if not m:
        return
    check(sh.count("relocate_shebangs\n") >= 2, "bundle_python: 새로 깔 때 · 이미 깔린 번들(일찍 끝나는 길) 모두에서 부른다")
    with tempfile.TemporaryDirectory(prefix="akashi-reloc-") as td:
        t = Path(td)
        b = t / "python_env" / "bin"
        b.mkdir(parents=True)
        (b / "python3").symlink_to(sys.executable)
        (b / "tool").write_text("#!/Users/someone/x/build/Hanishiki.app/Contents/Resources/python_env/bin/python3\n"
                                "import sys\nprint('ran', sys.argv[1])\n")
        (b / "tool").chmod(0o755)
        (b / "pip").write_text("#!/bin/sh\n'''exec' \"$(dirname -- \"$0\")/python3\" \"$0\" \"$@\"\n' '''\nprint('pip')\n")
        pip_before = (b / "pip").read_text()
        (t / "go.sh").write_text('PYTHON_DIR="$1"\n' + m.group(0) + "relocate_shebangs\nrelocate_shebangs\n")
        subprocess.run(["/bin/bash", str(t / "go.sh"), str(t / "python_env")], capture_output=True, text=True, timeout=30)
        first = (b / "tool").read_text().splitlines()[0]
        check(first == "#!/bin/sh" and "/Users/" not in (b / "tool").read_text(), "relocate: 빌드 맥 경로가 없어진다")
        r = subprocess.run([str(b / "tool"), "ok"], capture_output=True, text=True, timeout=30)
        check(r.stdout.strip() == "ran ok", "relocate: 바꾼 스크립트가 옆의 python3 로 돈다 (%r)" % (r.stdout + r.stderr)[-120:])
        check((b / "pip").read_text() == pip_before and os.access(b / "tool", os.X_OK),
              "relocate: 이미 옮겨도 되는 것은 그대로 · 실행 권한 유지 · 두 번 해도 같다")


def gate_paren_behaviour() -> None:
    """arch_gate.sh — 'Helper (GPU)' 처럼 괄호로 끝나는 파일도 빌드 맥 경로 검사를 받는가(검토 r58).
    작은 x86_64 실행 파일 둘을 직접 짓는다 — 하나는 LC_RPATH 로 /opt/homebrew/lib 를 가리킨다(파일만 읽고 돌리지 않는다)."""
    import shutil
    import tempfile
    if not shutil.which("clang"):
        print("  건너뜀 — clang 이 없다")
        return
    with tempfile.TemporaryDirectory(prefix="akashi-gate-") as td:
        t = Path(td)
        app = t / "G.app"
        (app / "Contents" / "MacOS").mkdir(parents=True)
        (app / "Contents" / "Resources" / "c").mkdir(parents=True)
        (t / "m.c").write_text("int main(void){return 0;}\n")
        (app / "Contents" / "Info.plist").write_text(
            '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
            "<key>CFBundleExecutable</key><string>G</string></dict></plist>")
        cc = ["clang", "-arch", "x86_64", "-mmacosx-version-min=13.0", str(t / "m.c"), "-o"]
        a = subprocess.run(cc + [str(app / "Contents" / "MacOS" / "G")], capture_output=True, text=True, timeout=120)
        b = subprocess.run(cc + [str(app / "Contents" / "Resources" / "c" / "Helper (GPU)"), "-Wl,-rpath,/opt/homebrew/lib"],
                           capture_output=True, text=True, timeout=120)
        if a.returncode or b.returncode:
            check(False, "arch_gate 시험 빌드: " + (a.stderr + b.stderr)[-300:])
            return
        r = subprocess.run(["/bin/bash", str(CHERNOBYL / "arch_gate.sh"), str(app), "x86_64", "99.0"],
                           capture_output=True, text=True, timeout=120)
        out = r.stdout + r.stderr
        check(r.returncode != 0 and "Helper (GPU): 빌드 맥의 경로를 가리킴" in out and "빌드 맥 경로 1개" in out,
              "arch_gate: 괄호로 끝나는 파일도 빌드 맥 경로를 잡는다 (%d)" % r.returncode)
        # ★ build-x86_64.sh 처럼 상대 경로로 넘겨도 — 예전엔 임시 링크가 허공을 가리켜 그대로 건너뛰었다(검토 r58)
        r = subprocess.run(["/bin/bash", str(CHERNOBYL / "arch_gate.sh"), "G.app", "x86_64", "99.0"],
                           capture_output=True, text=True, timeout=120, cwd=str(t))
        out = r.stdout + r.stderr
        check(r.returncode != 0 and "빌드 맥 경로 1개" in out, "arch_gate: 상대 경로로 넘겨도 잡는다 (%d)" % r.returncode)


def nested_sign_behaviour() -> None:
    """codesign_app.sh — Resources 안 Chrome 꼴 번들(앱 › 프레임워크 › Helper (GPU).app)을 안쪽부터 서명하고,
    STRICT_SIGN=1 이면 그 번들까지 따로 검증한다(검토 r58 — r58 후보 인텔판의 Chrome 이 서명 없이 --deep 을 통과했다).
    임시 서명(ALLOW_ADHOC=1)으로만 — 인증서 · 네트워크를 쓰지 않는다."""
    import shutil
    import tempfile

    def plist(path: Path, exe: str, ident: str, kind: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
                        "<key>CFBundleExecutable</key><string>%s</string><key>CFBundleIdentifier</key><string>%s</string>"
                        "<key>CFBundlePackageType</key><string>%s</string></dict></plist>" % (exe, ident, kind))

    def exe(path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile("/usr/bin/true", path)  # copy2 는 시스템 파일의 보호 표시(chflags)까지 옮기려다 실패한다
        path.chmod(0o755)
        subprocess.run(["codesign", "--remove-signature", str(path)], capture_output=True, timeout=30)

    with tempfile.TemporaryDirectory(prefix="akashi-nested-") as td:
        app = Path(td) / "N.app"
        plist(app / "Contents" / "Info.plist", "N", "t.akashi.n", "APPL")
        exe(app / "Contents" / "MacOS" / "N")
        c = app / "Contents" / "Resources" / "chromium" / "C.app"
        plist(c / "Contents" / "Info.plist", "C", "t.akashi.c", "APPL")
        exe(c / "Contents" / "MacOS" / "C")
        fw = c / "Contents" / "Frameworks" / "F.framework"
        va = fw / "Versions" / "A"
        exe(va / "F")
        plist(va / "Resources" / "Info.plist", "F", "t.akashi.f", "FMWK")
        h = va / "Helpers" / "H (GPU).app"
        plist(h / "Contents" / "Info.plist", "H (GPU)", "t.akashi.h", "APPL")
        exe(h / "Contents" / "MacOS" / "H (GPU)")
        (fw / "Versions" / "Current").symlink_to("A")
        for n in ("F", "Resources", "Helpers"):
            (fw / n).symlink_to("Versions/Current/" + n)
        r = subprocess.run(["/bin/bash", str(CHERNOBYL / "codesign_app.sh"), str(app)], capture_output=True, text=True,
                           env=dict(os.environ, SIGN_ID="-", ALLOW_ADHOC="1", STRICT_SIGN="1"), timeout=300)
        out = r.stdout + r.stderr
        ok_c = subprocess.run(["codesign", "--verify", "--strict", str(c)], capture_output=True, timeout=60).returncode == 0
        ok_h = subprocess.run(["codesign", "--verify", "--strict", str(h)], capture_output=True, timeout=60).returncode == 0
        check(r.returncode == 0 and ok_c and ok_h and "Resources 안 번들 모두 검증됨" in out,
              "codesign_app: Resources 안 Chrome 꼴 번들을 안쪽부터 서명 · STRICT 검증 통과 (%d · C %s · H %s)"
              % (r.returncode, ok_c, ok_h))
        # 서명 뒤에 안쪽 Helper 를 깨면 STRICT 검증이 잡는가 — 메인 --deep 은 이것을 자료로만 본다
        (h / "Contents" / "MacOS" / "H (GPU)").write_bytes((h / "Contents" / "MacOS" / "H (GPU)").read_bytes() + b"x")
        deep = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], capture_output=True, timeout=60)
        hv = subprocess.run(["codesign", "--verify", "--strict", str(h)], capture_output=True, timeout=60)
        check(hv.returncode != 0, "codesign_app: 깨진 안쪽 Helper 는 따로 검증하면 잡힌다(메인 --deep %s)"
              % ("통과 — 그래서 따로 본다" if deep.returncode == 0 else "실패"))
        # 없는 인증서로 STRICT — 시간 도장 서버 탓이 아니라 서명 · 인증서 문제라고 말하고 멈춘다(검토 r58)
        r = subprocess.run(["/bin/bash", str(CHERNOBYL / "codesign_app.sh"), str(app)], capture_output=True, text=True,
                           env=dict(os.environ, SIGN_ID="0" * 40, STRICT_SIGN="1"), timeout=120)
        out = r.stdout + r.stderr
        check(r.returncode == 1 and "이 인증서로 서명하지 못했습니다" in out and "시간 도장 서버" not in out,
              "codesign_app: 인증서 문제를 시간 도장 서버 탓으로 돌리지 않는다 (%d)" % r.returncode)


def macho_arch_behaviour() -> None:
    """Common::machoRunsOnThisBuild — 인텔판(x86_64)에서 x86_64 조각이 없는 Mach-O 만 false(검토 r58).
    소스에서 함수만 떼어 공식 Qt(universal) QtCore 로 x86_64 를 짓고 Rosetta 로 돌린다. 없으면 건너뛴다."""
    import shutil
    import tempfile
    qt = Path.home() / "Qt" / "6.11.3" / "macos" / "lib"
    if not (qt / "QtCore.framework").is_dir() or not shutil.which("clang++"):
        print("  건너뜀 — 공식 Qt 6.11.3 또는 clang++ 가 없다")
        return
    if subprocess.run(["arch", "-x86_64", "/usr/bin/true"], capture_output=True).returncode != 0:
        print("  건너뜀 — Rosetta 가 없다")
        return
    cm = (CHERNOBYL / "src/core/Common.cpp").read_text(encoding="utf-8")
    m = re.search(r"^bool machoRunsOnThisBuild\(const QString &path\)\n\{.*?^\}\n", cm, re.S | re.M)
    check(m is not None, "Common: machoRunsOnThisBuild 가 있다")
    if not m:
        return
    with tempfile.TemporaryDirectory(prefix="akashi-macho-") as td:
        t = Path(td)
        (t / "t.cpp").write_text("#include <QFile>\n#include <QString>\n#include <cstdio>\nnamespace Common {\n" + m.group(0)
                                 + "}\nint main(int argc, char **argv) { for (int i = 1; i < argc; ++i)"
                                   " std::printf(\"%d\\n\", Common::machoRunsOnThisBuild(QString::fromLocal8Bit(argv[i])) ? 1 : 0);"
                                   " return 0; }\n")
        b = subprocess.run(["clang++", "-arch", "x86_64", "-std=c++17", "-mmacosx-version-min=13.0", "-F", str(qt),
                            "-I", str(qt / "QtCore.framework" / "Headers"), str(t / "t.cpp"), "-o", str(t / "t"),
                            "-framework", "QtCore", "-Wl,-rpath," + str(qt)], capture_output=True, text=True, timeout=180)
        if b.returncode != 0:
            check(False, "machoRunsOnThisBuild 시험 빌드: " + (b.stderr or b.stdout)[-300:])
            return
        arm = t / "arm"
        x86 = t / "x86"
        for name, a in ((arm, "arm64e"), (x86, "x86_64")):   # /usr/bin/true 는 x86_64 · arm64e(cputype 은 arm64 와 같다)
            subprocess.run(["lipo", "/usr/bin/true", "-thin", a, "-output", str(name)], capture_output=True, timeout=30)
        (t / "txt").write_text("hello")
        fake_java = t / "java"
        fake_java.write_bytes(bytes.fromhex("cafebabe") + (52).to_bytes(4, "big") + b"\0" * 32)
        fat_arm = t / "fatarm"
        subprocess.run(["lipo", "-create", str(arm), "-output", str(fat_arm)], capture_output=True, timeout=30)
        files = ["/usr/bin/true", str(arm), str(x86), str(fat_arm), str(t / "txt"), str(fake_java), str(t / "missing")]
        r = subprocess.run(["arch", "-x86_64", str(t / "t")] + files, capture_output=True, text=True, timeout=60)
        got = r.stdout.split()
        want = ["1", "0", "1", "0", "1", "1", "1"]
        check(got == want, "machoRunsOnThisBuild(x86_64): universal 1 · arm64만 0 · x86_64 1 · 뚱뚱한 arm64만 0 · 글 1 · Java 1 · 없음 1 (%s)"
              % " ".join(got))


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

    print("⑤ 검토 r58 — 알림 글 검증에서 나온 것")
    restore_behaviour()
    relocate_behaviour()
    gate_paren_behaviour()
    nested_sign_behaviour()
    macho_arch_behaviour()
    cs = (CHERNOBYL / "codesign_app.sh").read_text(encoding="utf-8")
    check("find \"$APP/Contents/Resources\" -depth" in cs and 'STRICT_SIGN:-0}" = "1"' in cs,
          "codesign_app: Resources 안 번들을 안쪽부터(-depth) · STRICT_SIGN 이면 남은 실패 · 안쪽 검증 실패에 멈춘다")
    check("--timestamp" in cs and "NO_TIMESTAMP" in cs, "codesign_app: 빌드는 시간 도장을 받는다(못 받으면 멈춤 · NO_TIMESTAMP 로만 끈다)")
    for b in ("build.sh", "build-x86_64.sh"):
        check("STRICT_SIGN=1 bash" in (CHERNOBYL / b).read_text(encoding="utf-8"), "%s: STRICT_SIGN=1 로 서명한다" % b)
    check('env.insert("PIP_PREFER_BINARY", "1")' in cm and not guarded(cm, '"PIP_PREFER_BINARY"', "__x86_64__"),
          "Common: pip 은 휠을 먼저(PIP_PREFER_BINARY) — 두 판 모두")
    check("metadataChangeTime()" in sr, "SelfRepair: 재서명 건너뛰기 열쇠에 ctime(다시 깔면 바뀐다)")
    be = (CHERNOBYL / "src/core/HanishikiBackend.cpp").read_text(encoding="utf-8")
    check(be.count("Common::machoRunsOnThisBuild(") >= 2 and "Common::machoRunsOnThisBuild(llm" in sr,
          "AI 엔진: 상태 · 켜기 · 자가진단이 다른 맥용 엔진을 '있음' 으로 보지 않는다")
    for f in ("src/platforms/RealChromeCrawler.cpp", "src/platforms/PenChromeCrawler.cpp"):
        check("attempts >= (ownAlive ? 40 : 20)" in (CHERNOBYL / f).read_text(encoding="utf-8"),
              "%s: 띄운 Chrome 이 살아 있으면 CDP 를 20초까지 기다린다" % Path(f).name)
    check(rel.find("sign_extra_problems(app") < rel.find('cmd = ["gh", "release", "create"') and "Timestamp=" in rel,
          "release: 올리기 전에 시간 도장 · 캡처용 Chrome 서명을 본다")

    print("통과" if not fails else "실패 %d" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
