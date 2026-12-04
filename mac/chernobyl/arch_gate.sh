#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════
#  정적 게이트 — 번들 안 모든 실행 파일(Mach-O)이 정해진 아키텍처를 품고, 그 슬라이스의 최소 macOS(minos)가
#  정해진 값 이하인지 본다. 아무것도 실행하지 않는다(lipo · vtool · otool 로 파일만 읽는다).
#
#  사용:  ./arch_gate.sh <bundle.app> [x86_64] [13.0]
#         ./arch_gate.sh <bundle.app> --arch x86_64 --minos 13.0
#         ARCH_GATE_FLOOR_OUT=<파일> 이면 찾은 가장 높은 minos 를 그 파일에 적는다(build-x86_64.sh 가 Info.plist 에 쓴다).
#  끝:    0 통과 · 1 실패(목록을 찍는다) · 2 사용법
#
#  ★ 왜 '정적' 으로 보나 — 인텔판(2014 MacBook Pro · OpenCore Ventura)을 시험할 인텔 맥이 없다. 이 arm64 맥에서 로제타로
#    돌려 보면, 번들 안에 arm64 전용 자식 실행 파일이 섞여 있어도 그것은 네이티브로 떠서 '잘 된다' 로 보인다.
#    진짜 인텔 맥에서는 그 기능만 'Bad CPU type' 으로 멈춘다. minos 도 같다 — 이 맥(macOS 27)에서는 minos 14~26 파일도
#    잘 돌지만 Ventura(13)에서는 dyld 가 거부한다. 그래서 파일 머리만 읽어 전부 확인한다.
#  ★ 고르는 파일은 파일 머리(Mach-O magic)로 정한다 — 이름 · 권한과 상관없이 번들 안 Mach-O 전부(아래 macho_files).
#  ★ 빌드하는 맥의 경로(/opt/homebrew · /usr/local · 이 사용자의 홈)를 가리키는 의존 · rpath 도 실패로 본다 — 받는 맥에는
#    없는 자리이고(Homebrew 가 없으면 앱이 안 뜸), 홈 경로는 공개 DMG 에 사용자 이름을 남긴다. 공식 Qt 를 ~/Qt 에서 쓰는
#    인텔판은 CMake 가 실행 파일에 ~/Qt/.../lib rpath 를 박는다 — build-x86_64.sh 가 지우고, 여기서 남았는지 본다.
# ═══════════════════════════════════════════════════════════════════════════
APP=""; ARCH="x86_64"; MAXV="13.0"; _pos=0
while [ $# -gt 0 ]; do
    case "$1" in
        --arch)  ARCH="$2"; shift 2 ;;
        --minos) MAXV="$2"; shift 2 ;;
        -h|--help) sed -n '2,12p' "$0"; exit 2 ;;
        *)
            case "$_pos" in
                0) APP="$1" ;;
                1) ARCH="$1" ;;
                2) MAXV="$1" ;;
            esac
            _pos=$((_pos + 1)); shift ;;
    esac
done
if [ -z "$APP" ] || [ ! -d "$APP/Contents" ]; then
    echo "사용법: $0 <bundle.app> [아키텍처=x86_64] [최고 minos=13.0]"
    exit 2
fi
APP="${APP%/}"
# ★ 절대 경로로 — build-x86_64.sh 는 'build-x86_64/Hanishiki.app' 처럼 상대 경로로 넘긴다. 그러면 아래 otool_path 의 임시 링크
#   (괄호로 끝나는 파일용)가 임시 폴더 기준으로 풀려 허공을 가리켜, 고친 검사가 실제 빌드에서는 그대로 건너뛰어졌다(검토 r58).
APP="$(cd "$APP" && pwd -P)" || { echo "사용법: $0 <bundle.app> — 폴더로 들어가지 못했습니다"; exit 2; }

# a > b 인가(판 번호를 점으로 끊어 수로 견준다 — 13.0 = 13 · 10.15 < 13.0)
ver_gt() {
    awk -v a="$1" -v b="$2" 'BEGIN{n=split(a,x,".");m=split(b,y,".");k=(n>m?n:m);
        for(i=1;i<=k;i++){p=(i<=n?x[i]+0:0);q=(i<=m?y[i]+0:0);if(p>q)exit 0;if(p<q)exit 1}exit 1}'
}

# 그 아키텍처 슬라이스의 minos — LC_BUILD_VERSION(minos) 이 없으면 옛 LC_VERSION_MIN_MACOSX(version)
minos_of() {
    vtool -arch "$ARCH" -show-build "$1" 2>/dev/null | awk '
        /^ *minos /{print $2; exit}
        /cmd LC_VERSION_MIN_MACOSX/{v=1}
        v && /^ *version /{print $2; exit}'
}

# ★ 볼 파일 고르기 — 이름 · 권한이 아니라 파일 머리(magic)로(검토 A4 · doctor.py r54 와 같은 까닭).
#   이름으로 고르면 0644 · 확장자 없는 Mach-O(-bundle 등)가 빠져 '모든 Mach-O' 를 본다는 말이 거짓이 된다.
#   파일마다 head · xxd 를 띄우면 파이썬 환경(수만 개)에서 몇 분이 걸려, 파이썬 한 번으로 머리 4바이트를 읽는다.
#   파이썬이 없으면(이 게이트는 CLT 의 vtool 을 쓰므로 보통 있다) 예전 이름 기준에 .bundle · .node 를 더해 고른다.
macho_files() {
    if command -v python3 >/dev/null 2>&1 && python3 -I -B -c 'pass' >/dev/null 2>&1; then
        find "$APP/Contents" -type f -print0 | python3 -I -B -c '
import sys
M = {bytes.fromhex(h) for h in ("feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe", "bebafeca", "cafebabf", "bfbafeca")}
out = sys.stdout.buffer
for p in sys.stdin.buffer.read().split(b"\0"):
    if not p:
        continue
    try:
        with open(p, "rb") as fh:
            if fh.read(4) in M:
                out.write(p + b"\0")
    except OSError:
        pass
'
    else
        find "$APP/Contents" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' -o -name '*.bundle' -o -name '*.node' \
                -o \( -path '*.framework/Versions/*' ! -path '*.framework/Versions/*/*/*' \) \) -print0
    fi
}

HOME_REAL="$(cd ~ 2>/dev/null && pwd -P)"
NMACHO=0; NOARCH=0; OVER=0; BADPATH=0; NOVER=0; DANGLE=0; FLOOR=""

# ★ 번들 안을 가리키는 의존이 진짜 있는가 — Qt 쪽(MacOS · Frameworks · PlugIns)만. 2026-12 인텔판 첫 빌드에서 공식 Qt 에는
#   QtSerialPort 모듈이 없어 position/libqtposition_nmea 가 없는 프레임워크를 가리킨 채 실렸다(macdeployqt 는 ERROR 를 찍고도
#   0 으로 끝난다). 이 맥(Homebrew Qt 에는 있음)에서는 안 보이고, 받는 맥에서 그 플러그인을 고를 때만 'Library not loaded' 가 된다.
#   약한 의존(LC_LOAD_WEAK_DYLIB)은 없어도 뜨므로 보지 않는다. 시스템 자리(/System · /usr/lib)는 공유 캐시라 파일로 볼 수 없다.
#   파이썬 확장(Resources)은 제 이름이 @rpath/… 꼴이라 macdeployqt 가 ERROR 를 찍지만 의존이 아니다 — 여기서 보지 않는다.
MAIN_EXE_DIR="$APP/Contents/MacOS"
MAIN_EXE="$MAIN_EXE_DIR/$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP/Contents/Info.plist" 2>/dev/null)"
MAIN_RPATHS="$(otool -arch "$ARCH" -l "$MAIN_EXE" 2>/dev/null | awk '/cmd LC_RPATH/{r=1} r && /^ *path /{print $2; r=0}')"
# @loader_path · @executable_path 를 실제 자리로(실행 파일 자리는 그 파일을 품은 가장 가까운 *.app/Contents/MacOS — 보통 앱 자신)
at_path() {
    local p="$1" ldir="$2" edir="$MAIN_EXE_DIR"
    case "$ldir" in */Contents/MacOS|*/Contents/MacOS/*) edir="${ldir%%/Contents/MacOS*}/Contents/MacOS" ;; esac
    case "$p" in
        @loader_path*)     printf '%s' "$ldir${p#@loader_path}" ;;
        @executable_path*) printf '%s' "$edir${p#@executable_path}" ;;
        *)                 printf '%s' "$p" ;;
    esac
}
# ★ otool 은 경로 끝의 '(…)' 를 정적 라이브러리(.a)의 구성원 이름으로 읽는다 — 'Chrome for Testing Helper (GPU)' 같은 파일은
#   otool -L/-l 이 말없이 실패해 빌드 맥 경로 검사를 건너뛰었다(검토 r58). 괄호로 끝나면 괄호 없는 임시 링크로 읽는다.
OTMP="$(mktemp -d -t arch_gate)"
trap 'rm -rf "$OTMP"' EXIT
OTN=0
otool_path() {
    case "$1" in
        *")") OTN=$((OTN + 1))
              case "$1" in /*) ln -sf "$1" "$OTMP/m$OTN" ;; *) ln -sf "$PWD/$1" "$OTMP/m$OTN" ;; esac
              printf '%s' "$OTMP/m$OTN" ;;
        *)    printf '%s' "$1" ;;
    esac
}
missing_deps() {   # $1 = 파일(의존을 풀 자리 기준) · $2 = otool 로 읽을 경로(괄호 우회 — 없으면 $1)
    local f="$1" of="${2:-$1}" ldir lc deps rps dep rest rp ok
    ldir="$(dirname "$f")"
    lc="$(otool -arch "$ARCH" -l "$of" 2>/dev/null)"
    deps="$(awk '/cmd LC_(LOAD_DYLIB|REEXPORT_DYLIB|LOAD_UPWARD_DYLIB|LAZY_LOAD_DYLIB)$/{d=1} d && /^ *name /{print $2; d=0}' <<<"$lc")"
    rps="$(awk '/cmd LC_RPATH/{r=1} r && /^ *path /{print $2; r=0}' <<<"$lc")"
    while IFS= read -r dep; do
        case "$dep" in
            ""|/System/*|/usr/lib/*) continue ;;
            @rpath/*)
                rest="${dep#@rpath/}"; ok=0
                while IFS= read -r rp; do
                    [ -z "$rp" ] && continue
                    [ -e "$(at_path "$rp" "$ldir")/$rest" ] && { ok=1; break; }
                done <<<"$rps"$'\n'"$MAIN_RPATHS"
                [ "$ok" = 1 ] || printf '%s ' "$dep" ;;
            @loader_path/*|@executable_path/*)
                [ -e "$(at_path "$dep" "$ldir")" ] || printf '%s ' "$dep" ;;
        esac
    done <<<"$deps"
}
echo "=== 정적 게이트: 모든 실행 파일이 $ARCH 를 품고 minos ≤ $MAXV 인지 ($(basename "$APP")) ==="
while IFS= read -r -d '' f; do
    A="$(lipo -archs "$f" 2>/dev/null)" || continue
    [ -z "$A" ] && continue
    NMACHO=$((NMACHO + 1))
    rel="${f#"$APP"/}"
    case " $A " in
        *" $ARCH "*) ;;
        *) echo "  ✗ $rel: $A — $ARCH 가 없습니다"; NOARCH=$((NOARCH + 1)); continue ;;
    esac
    v="$(minos_of "$f")"
    if [ -z "$v" ]; then
        # ★ 판 표시(LC_BUILD_VERSION · LC_VERSION_MIN_MACOSX)가 없는 Mach-O 는 dyld 가 판으로 거부하지 않는다 — 실패로 보지 않고
        #   이름만 알린다(무엇이 셈에서 빠졌는지 보이게).
        echo "  ⚠ $rel: 판 표시 없음(minos 를 읽지 못함)"
        NOVER=$((NOVER + 1))
    else
        if [ -z "$FLOOR" ] || ver_gt "$v" "$FLOOR"; then FLOOR="$v"; fi
        if ver_gt "$v" "$MAXV"; then
            echo "  ✗ $rel: minos $v > $MAXV"; OVER=$((OVER + 1))
        fi
    fi
    # 빌드 맥의 자리를 가리키는 의존(LC_LOAD_DYLIB 등) · rpath(LC_RPATH)
    of="$(otool_path "$f")"
    bad="$( { otool -arch "$ARCH" -L "$of" 2>/dev/null | tail -n +2 | awk '{print $1}'
              otool -arch "$ARCH" -l "$of" 2>/dev/null | awk '/cmd LC_RPATH/{r=1} r && /^ *path /{print $2; r=0}'
            } | grep -E "^/opt/homebrew|^/usr/local/|^${HOME_REAL:-/nonexistent}/" | head -3 | tr '\n' ' ')"
    if [ -n "$bad" ]; then
        echo "  ✗ $rel: 빌드 맥의 경로를 가리킴 — $bad"; BADPATH=$((BADPATH + 1))
    fi
    case "$rel" in
        Contents/MacOS/*|Contents/Frameworks/*|Contents/PlugIns/*)
            gone="$(missing_deps "$f" "$of")"
            if [ -n "$gone" ]; then
                echo "  ✗ $rel: 번들에 없는 의존 — $gone"; DANGLE=$((DANGLE + 1))
            fi ;;
    esac
done < <(macho_files)

[ -n "${ARCH_GATE_FLOOR_OUT:-}" ] && printf '%s\n' "$FLOOR" > "$ARCH_GATE_FLOOR_OUT"
_nv=""; [ "$NOVER" -gt 0 ] && _nv=" · 판 표시 없음 ${NOVER}개"
echo "  실행 파일 ${NMACHO}개 · 가장 높은 minos ${FLOOR:-?}${_nv}"
if [ "$NMACHO" -eq 0 ]; then
    echo "✗ 실행 파일을 하나도 찾지 못했습니다 — 번들이 비었습니다"
    exit 1
fi
if [ $((NOARCH + OVER + BADPATH + DANGLE)) -gt 0 ]; then
    echo "✗ 게이트 실패 — $ARCH 없음 ${NOARCH}개 · minos 초과 ${OVER}개 · 빌드 맥 경로 ${BADPATH}개 · 없는 의존 ${DANGLE}개"
    exit 1
fi
echo "  ✓ 모두 $ARCH · minos ≤ $MAXV · 빌드 맥 경로 없음 · 번들 안 의존 모두 있음"
exit 0
