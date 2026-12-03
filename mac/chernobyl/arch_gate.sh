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
#  ★ 고르는 파일은 build.sh 의 arm64 게이트와 같다(실행 권한 · .dylib · .so · 프레임워크 본체 — Qt 본체는 0644 · 확장자 없음).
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

HOME_REAL="$(cd ~ 2>/dev/null && pwd -P)"
NMACHO=0; NOARCH=0; OVER=0; BADPATH=0; NOVER=0; FLOOR=""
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
        NOVER=$((NOVER + 1))
    else
        if [ -z "$FLOOR" ] || ver_gt "$v" "$FLOOR"; then FLOOR="$v"; fi
        if ver_gt "$v" "$MAXV"; then
            echo "  ✗ $rel: minos $v > $MAXV"; OVER=$((OVER + 1))
        fi
    fi
    # 빌드 맥의 자리를 가리키는 의존(LC_LOAD_DYLIB 등) · rpath(LC_RPATH)
    bad="$( { otool -arch "$ARCH" -L "$f" 2>/dev/null | tail -n +2 | awk '{print $1}'
              otool -arch "$ARCH" -l "$f" 2>/dev/null | awk '/cmd LC_RPATH/{r=1} r && /^ *path /{print $2; r=0}'
            } | grep -E "^/opt/homebrew|^/usr/local/|^${HOME_REAL:-/nonexistent}/" | head -3 | tr '\n' ' ')"
    if [ -n "$bad" ]; then
        echo "  ✗ $rel: 빌드 맥의 경로를 가리킴 — $bad"; BADPATH=$((BADPATH + 1))
    fi
done < <(find "$APP/Contents" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' \
                -o \( -path '*.framework/Versions/*' ! -path '*.framework/Versions/*/*/*' \) \) -print0)

[ -n "${ARCH_GATE_FLOOR_OUT:-}" ] && printf '%s\n' "$FLOOR" > "$ARCH_GATE_FLOOR_OUT"
_nv=""; [ "$NOVER" -gt 0 ] && _nv=" · 판 표시 없음 ${NOVER}개"
echo "  실행 파일 ${NMACHO}개 · 가장 높은 minos ${FLOOR:-?}${_nv}"
if [ "$NMACHO" -eq 0 ]; then
    echo "✗ 실행 파일을 하나도 찾지 못했습니다 — 번들이 비었습니다"
    exit 1
fi
if [ $((NOARCH + OVER + BADPATH)) -gt 0 ]; then
    echo "✗ 게이트 실패 — $ARCH 없음 ${NOARCH}개 · minos 초과 ${OVER}개 · 빌드 맥 경로 ${BADPATH}개"
    exit 1
fi
echo "  ✓ 모두 $ARCH · minos ≤ $MAXV · 빌드 맥 경로 없음"
exit 0
