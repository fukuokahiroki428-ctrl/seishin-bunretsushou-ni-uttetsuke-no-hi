#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════
#  인텔판(x86_64 · macOS 13 Ventura 이상) 빌드 — 2014 MacBook Pro 같은 인텔 맥(OpenCore Legacy Patcher Ventura 포함)용.
#
#  사용:  ./build-x86_64.sh
#  결과:  build-x86_64/ハンイシキ.app   (DMG 는 ./make_dmg.sh build-x86_64/ハンイシキ.app → build-x86_64/Hanishiki-<판>-intel.dmg)
#
#  ★ 왜 build.sh 를 고치지 않고 따로 두나 — 사용자 결정(2026-10-09): "실리콘 버전하고 인텔 버전하고 앱 따로". 애플 실리콘판
#    (Homebrew Qt 6.12 · arm64 전용 게이트 · minos 26.0 · 번들 perl)은 한 글자도 바뀌지 않아야 한다. 인텔판은 다른 Qt ·
#    다른 부품 · 다른 게이트를 쓴다. 한 스크립트에 갈래를 넣으면 애플 실리콘판의 길이 조용히 바뀔 수 있다.
#  ★ 무엇이 다른가
#    · Qt: 공식 universal Qt 6.11.3($HOME/Qt/6.11.3/macos — minos 13.0). Qt 6.12 는 macOS 14.4 이상이라 Ventura 에서 못 돈다.
#      Homebrew Qt(arm64 · minos 26)가 섞이지 않게 /opt/homebrew · /usr/local 을 찾는 자리에서 뺀다.
#    · 부품: assets-x86_64/(gitignore) 의 Chrome for Testing mac-x64 · ffmpeg · ffprobe · deno · rclone · x86_64 파이썬.
#      CMake 변수(HANISHIKI_BIN_TOOLS_DIR · HANISHIKI_CHROMIUM_APP · HANISHIKI_PYTHON_ARCH)로 넘긴다 — 기본값은 arm64 자리.
#    · perl 을 번들하지 않는다 — 이 맥의 /usr/bin/perl 은 minos 27.2 라 Ventura 에서 못 돈다. 앱은 시스템 perl 로 물러선다.
#    · 게이트: 모든 Mach-O 가 x86_64 를 품고 minos ≤ 13.0(arch_gate.sh). arm64 게이트는 쓰지 않는다.
#    · universal 파일(공식 Qt 프레임워크 등)은 x86_64 만 남긴다 — 받는 맥이 120GB 라 arm64 절반(수백 MB)은 짐일 뿐이다.
#      INTEL_THIN=0 이면 그대로 둔다.
#  ★ 시험 — 이 arm64 맥에서는 격리 사본(akashi/iso.py)으로만 돌린다. ~/Applications 에 설치하지 말 것: 번들 ID 가 같아
#    사용자의 애플 실리콘 앱을 덮는다.
# ═══════════════════════════════════════════════════════════════════════════
set -e
cd "$(dirname "$0")"
# ★ cd 뒤에는 $(dirname "$0") 를 다시 쓰지 않는다 — 저장소 뿌리에서 'bash mac/chernobyl/build-x86_64.sh' 로 부르면
#   상대 경로가 mac/chernobyl/mac/chernobyl/... 로 어긋난다(검토 A5). 이 폴더의 절대 경로를 한 번 잡아 둔다.
HERE="$(pwd)"

BDIR="build-x86_64"
QT_X86="${QT_X86_DIR:-$HOME/Qt/6.11.3/macos}"
ASSETS="${ASSETS_X86_DIR:-$PWD/assets-x86_64}"
# ★ 절대 경로로 — CMake 캐시 · bundle_python.sh(빌드 폴더에서 돈다)에 넘기므로 상대 경로면 다른 자리를 본다
[ -d "$ASSETS" ] && ASSETS="$(cd "$ASSETS" && pwd)"
MINOS_MAX="13.0"
QXLSX_SRC="${QXLSX_SRC:-$PWD/build/_deps/qxlsx-src}"

# ═══ 빌드 잠금 — build.sh 와 같은 방식(디렉터리가 달라 애플 실리콘판 빌드와는 겹치지 않는다) ═══
LOCK="$BDIR/.build.lock"
mkdir -p "$BDIR"
if ! mkdir "$LOCK" 2>/dev/null; then
    OWNER="$(cat "$LOCK/pid" 2>/dev/null || echo '?')"
    if [ "$OWNER" != "?" ] && kill -0 "$OWNER" 2>/dev/null; then
        echo "❌ 이미 인텔판 빌드가 돌고 있습니다 (PID $OWNER). 끝난 뒤에 다시 실행하세요."
        echo "   강제로 풀려면:  rm -rf '$PWD/$LOCK'"
        exit 1
    fi
    echo "⚠ 남아 있던 잠금을 정리합니다(PID $OWNER 는 이미 없음)."
    rm -rf "$LOCK"; mkdir "$LOCK"
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT INT TERM

# ═══ 미리 확인 — 빠진 부품을 빌드 30분 뒤가 아니라 지금 알린다(아무것도 받지 않는다) ═══
echo "=== 인텔판 재료 확인 ==="
MISS=0
need() { if [ ! -e "$1" ]; then echo "  ✗ 없음: $1${2:+ — $2}"; MISS=$((MISS + 1)); fi; }
need "$QT_X86/lib/cmake/Qt6/Qt6Config.cmake" "공식 Qt 6.11.3(universal)"
need "$QT_X86/bin/macdeployqt"
need "$QT_X86/lib/QtWebEngineCore.framework" "Qt WebEngine 모듈"
need "$ASSETS/chromium/Chromium.app" "Chrome for Testing mac-x64"
for t in ffmpeg ffprobe deno rclone; do need "$ASSETS/tools/$t"; done
need "$ASSETS/python_standalone/cpython-3.14-x86_64-apple-darwin.tar.gz" "python-build-standalone x86_64"
need "$QXLSX_SRC/QXlsx/CMakeLists.txt" "애플 실리콘판 빌드가 받아 둔 QXlsx 소스(build/_deps/qxlsx-src) — 네트워크 없이 재사용"
if [ "$MISS" -gt 0 ]; then
    echo "❌ 재료 ${MISS}개가 없습니다 — 빌드하지 않습니다(빌드 중에 받지 않습니다)."
    exit 1
fi
# 재료 자체가 x86_64 인지 — 잘못 받은 것(arm64 판)을 30분 빌드 뒤 게이트에서야 알지 않게
for f in "$QT_X86/lib/QtCore.framework/QtCore" "$ASSETS/tools/ffmpeg" "$ASSETS/tools/ffprobe" \
         "$ASSETS/tools/deno" "$ASSETS/tools/rclone" \
         "$ASSETS/chromium/Chromium.app/Contents/MacOS/Google Chrome for Testing"; do
    [ -e "$f" ] || continue
    if ! lipo -archs "$f" 2>/dev/null | grep -qw x86_64; then
        echo "  ✗ x86_64 가 아님: ${f#"$PWD"/} ($(lipo -archs "$f" 2>/dev/null))"; MISS=$((MISS + 1))
    fi
done
[ "$MISS" -gt 0 ] && { echo "❌ x86_64 가 아닌 재료가 있습니다 — 빌드하지 않습니다."; exit 1; }
echo "  ✓ Qt $(basename "$(dirname "$QT_X86")") · 부품 · 파이썬 · QXlsx 모두 있음"

# sync_resources.sh(아래 · CMake 의 항상 도는 타겟)가 인텔 부품을 '소스' 로 보게 한다
export HANISHIKI_BIN_TOOLS_DIR="$ASSETS/tools"
export HANISHIKI_CHROMIUM_APP="$ASSETS/chromium/Chromium.app"
# ★ bundle_python.sh(CMake POST_BUILD — cmake --build 의 환경을 물려받는다)도 위에서 확인한 바로 그 tarball 을 쓰게 한다.
#   안 넘기면 ASSETS_X86_DIR 를 바꿨을 때 늘 assets-x86_64/ 를 봐서, 확인은 지나고 빌드 끝에 멈추거나 다른 tarball 이 들어간다(검토 A3).
export HANISHIKI_PYTHON_TARBALL="$ASSETS/python_standalone/cpython-3.14-x86_64-apple-darwin.tar.gz"

echo "=== CMake 구성 ($BDIR · x86_64 · macOS $MINOS_MAX) ==="
# ★ CMAKE_IGNORE_PREFIX_PATH — Homebrew 의 Qt(arm64 · minos 26)가 하나라도 섞이면 링크가 깨지거나 Ventura 에서 안 뜬다.
# ★ FETCHCONTENT_SOURCE_DIR_QXLSX — 애플 실리콘판이 받아 둔 같은 태그(v1.5.0)의 소스를 쓴다(네트워크 없이 · 같은 코드).
#   x86_64 로 새로 짓는 것은 build-x86_64/_deps 안에서다(애플 실리콘판의 build/ 는 건드리지 않는다).
cmake -S . -B "$BDIR" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_PREFIX_PATH="$QT_X86" \
    -DQt6_DIR="$QT_X86/lib/cmake/Qt6" \
    -DCMAKE_IGNORE_PREFIX_PATH="/opt/homebrew;/usr/local" \
    -DCMAKE_OSX_ARCHITECTURES=x86_64 \
    -DCMAKE_OSX_DEPLOYMENT_TARGET="$MINOS_MAX" \
    -DFETCHCONTENT_SOURCE_DIR_QXLSX="$QXLSX_SRC" \
    -DMACDEPLOYQT_BIN="$QT_X86/bin/macdeployqt" \
    -DHANISHIKI_BIN_TOOLS_DIR="$ASSETS/tools" \
    -DHANISHIKI_CHROMIUM_APP="$ASSETS/chromium/Chromium.app" \
    -DHANISHIKI_PYTHON_ARCH=x86_64

echo "=== Building (x86_64) ==="
cmake --build "$BDIR" --target Hanishiki --parallel "$(sysctl -n hw.ncpu 2>/dev/null || echo 4)"

APPDIR="${1:-$(ls -d "$BDIR"/*.app 2>/dev/null | head -1)}"
if [ -z "$APPDIR" ] || [ ! -d "$APPDIR" ]; then
    echo "❌ $BDIR/ 에 .app 이 없습니다. cmake 구성/빌드를 확인하세요."
    exit 1
fi
EXE_NAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APPDIR/Contents/Info.plist")"
FWDIR="$APPDIR/Contents/Frameworks"

echo "=== macdeployqt — 공식 Qt ($APPDIR) ==="
"$QT_X86/bin/macdeployqt" "$APPDIR" 2>&1 | grep -v "^$\|File exists" || true
if [ ! -f "$APPDIR/Contents/Resources/qt.conf" ]; then
  printf '[Paths]\nPlugins = PlugIns\nImports = Resources/qml\nQmlImports = Resources/qml\n' > "$APPDIR/Contents/Resources/qt.conf"
  echo "  qt.conf 를 두었습니다(macdeployqt 가 쓰지 않음)"
fi
# ★ 공식 Qt 설치에는 QtSerialPort 모듈이 없다(Homebrew Qt 에는 있다). macdeployqt 는 위치 플러그인 nmea(직렬 GPS 수신기용)를
#   QtSerialPort 없이 실어 두고 ERROR 만 찍는다 — 받는 맥에서 그 플러그인을 고르면 'Library not loaded'. 맥북의 위치는
#   CoreLocation 플러그인(libqtposition_cl)이 맡으니 nmea 는 뺀다. 나머지 빠진 의존은 아래 게이트(arch_gate.sh)가 잡는다.
NMEA="$APPDIR/Contents/PlugIns/position/libqtposition_nmea.dylib"
if [ -f "$NMEA" ] && [ ! -e "$FWDIR/QtSerialPort.framework" ]; then
  rm -f "$NMEA"
  echo "  위치 플러그인 nmea 제거(QtSerialPort 없음 · 위치는 CoreLocation 플러그인이 맡음)"
fi

# ★ 아래 세 덩어리(프레임워크 경로 · WebEngine 헬퍼 · 끊어진 링크)는 build.sh 와 같은 일이다 — 까닭은 build.sh 주석 참고.
echo "=== Fixing framework paths ==="
for fwbin in "$FWDIR"/Qt*.framework/Versions/A/Qt*; do
  [ -f "$fwbin" ] || continue; file "$fwbin" 2>/dev/null | grep -q "Mach-O" || continue
  ARGS=""
  while IFS= read -r dep; do
    [ -z "$dep" ] && continue; R=${dep#@executable_path/../Frameworks/}
    [ "$R" = "$dep" ] && continue; ARGS="$ARGS -change $dep @loader_path/../../../$R"
  done < <(otool -L "$fwbin" 2>/dev/null | awk 'NR>1{print $1}' | grep "@executable_path")
  [ -n "$ARGS" ] && eval install_name_tool $ARGS "\"$fwbin\"" 2>/dev/null
done
for dylib in "$FWDIR"/*.dylib; do
  [ -f "$dylib" ] || continue; file "$dylib" 2>/dev/null | grep -q "Mach-O" || continue
  ARGS=""
  while IFS= read -r dep; do
    [ -z "$dep" ] && continue; R=${dep#@executable_path/../Frameworks/}
    [ "$R" = "$dep" ] && continue; ARGS="$ARGS -change $dep @loader_path/$R"
  done < <(otool -L "$dylib" 2>/dev/null | awk 'NR>1{print $1}' | grep "@executable_path")
  [ -n "$ARGS" ] && eval install_name_tool $ARGS "\"$dylib\"" 2>/dev/null
done
PROC="$FWDIR/QtWebEngineCore.framework/Versions/A/Helpers/QtWebEngineProcess.app/Contents/MacOS/QtWebEngineProcess"
if [ -f "$PROC" ]; then
  ARGS=""
  while IFS= read -r dep; do
    [ -z "$dep" ] && continue; R=${dep#@executable_path/../Frameworks/}
    [ "$R" = "$dep" ] && continue; ARGS="$ARGS -change $dep @loader_path/../../../../../../../$R"
  done < <(otool -L "$PROC" 2>/dev/null | awk 'NR>1{print $1}' | grep "@executable_path")
  [ -n "$ARGS" ] && eval install_name_tool $ARGS "\"$PROC\"" 2>/dev/null
fi
bash "$HERE/fix_webengine_helper.sh" "$APPDIR" || true

# ★ ~/Qt/... 를 가리키는 rpath 지우기 — CMake 는 빌드 트리 실행 파일에 Qt 의 lib 폴더(절대 경로)를 rpath 로 박는다.
#   Homebrew Qt 면 /opt/homebrew/lib 이지만 공식 Qt 는 '이 사용자의 홈' 아래라, 그대로 두면 (1) 공개 DMG 에 사용자 이름이
#   남고 (2) 이 맥에서 격리 사본을 시험할 때 번들 Qt 대신 ~/Qt 의 Qt 를 불러 '번들이 빠져도 잘 도는' 착시가 생긴다.
#   받는 맥에서는 @executable_path/../Frameworks(macdeployqt 가 넣음)로 찾는다.
echo "=== 빌드 맥 경로의 rpath 지우기 ==="
NRP=0
while IFS= read -r -d '' f; do
    file -b "$f" 2>/dev/null | grep -q "Mach-O" || continue
    while IFS= read -r rp; do
        [ -z "$rp" ] && continue
        case "$rp" in
            "$QT_X86"*|"$HOME"/*|/opt/homebrew*|/usr/local/*)
                install_name_tool -delete_rpath "$rp" "$f" 2>/dev/null && NRP=$((NRP + 1)) ;;
        esac
    done < <(otool -l "$f" 2>/dev/null | awk '/cmd LC_RPATH/{r=1} r && /^ *path /{print $2; r=0}')
done < <(find "$APPDIR/Contents/MacOS" "$FWDIR" "$APPDIR/Contents/PlugIns" -type f -print0 2>/dev/null)
echo "  지운 rpath ${NRP}개"
# 지운 뒤에도 실행 파일이 번들 Frameworks 를 찾을 길은 남아 있어야 한다(macdeployqt 가 보통 넣지만 — 없으면 넣는다)
if ! otool -l "$APPDIR/Contents/MacOS/$EXE_NAME" 2>/dev/null | grep -q "path @executable_path/../Frameworks"; then
    install_name_tool -add_rpath "@executable_path/../Frameworks" "$APPDIR/Contents/MacOS/$EXE_NAME"
    echo "  @executable_path/../Frameworks rpath 를 넣었습니다"
fi

BROKEN=0
while IFS= read -r link; do
    [ -z "$link" ] && continue
    echo "  끊어진 링크 제거: ${link#$APPDIR/}"
    rm -f "$link"; BROKEN=$((BROKEN + 1))
done < <(find "$APPDIR" -type l ! -exec test -e {} \; -print 2>/dev/null)
[ "$BROKEN" -gt 0 ] && echo "=== 끊어진 심볼릭 링크 $BROKEN 개 정리함 ==="

echo "=== 자원 동기화(소스 → 번들 · 인텔 부품) ==="
bash "$HERE/sync_resources.sh" "$APPDIR"

# ★ perl 은 넣지 않는다(위 머리 주석). 혹시 남아 있으면(번들을 옮겨 쓴 경우) 뺀다 — arm64 · minos 27.2 라 게이트에 걸린다.
if [ -d "$APPDIR/Contents/Resources/tools/perl" ]; then
    rm -rf "$APPDIR/Contents/Resources/tools/perl"
    echo "  번들 perl 제거(인텔판은 시스템 perl 을 쓴다)"
fi

# ★ universal 파일에서 x86_64 만 남기기 — 서명 전이어야 한다(뒤에서 통째로 다시 서명한다).
if [ "${INTEL_THIN:-1}" = "1" ]; then
    echo "=== universal → x86_64 만 (INTEL_THIN=0 이면 건너뜀) ==="
    NTHIN=0; BEFORE="$(du -sk "$APPDIR" | cut -f1)"
    while IFS= read -r -d '' f; do
        A="$(lipo -archs "$f" 2>/dev/null)" || continue
        case " $A " in *" x86_64 "*) ;; *) continue ;; esac
        [ "$A" = "x86_64" ] && continue
        _mode="$(stat -f %Lp "$f")"
        if lipo "$f" -thin x86_64 -output "$f.__thin" 2>/dev/null; then
            chmod "$_mode" "$f.__thin" && mv -f "$f.__thin" "$f" && NTHIN=$((NTHIN + 1))
        else
            rm -f "$f.__thin"
        fi
    done < <(find "$APPDIR/Contents" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' \
                    -o \( -path '*.framework/Versions/*' ! -path '*.framework/Versions/*/*/*' \) \) -print0)
    AFTER="$(du -sk "$APPDIR" | cut -f1)"
    echo "  ${NTHIN}개 · $(( (BEFORE - AFTER) / 1024 ))MB 줄임"
fi

# ★ 정적 게이트 — 서명 전에. 하나라도 걸리면 빌드를 세운다(진짜 인텔 맥 · Ventura 에서 그 기능이 멈출 파일이다).
FLOOR_FILE="$BDIR/.arch_gate_floor"
ARCH_GATE_FLOOR_OUT="$FLOOR_FILE" bash "$HERE/arch_gate.sh" "$APPDIR" x86_64 "$MINOS_MAX"
FLOOR="$(cat "$FLOOR_FILE" 2>/dev/null || true)"; rm -f "$FLOOR_FILE"

# ★ LSMinimumSystemVersion — 번들 전체(x86_64 슬라이스)에서 실측한 가장 높은 minos. 게이트를 지났으니 13.0 이하다.
#   그보다 낮게 나와도(모두 12.0 등) 실행 파일 자신이 13.0 이라 사실상 13.0 이 된다.
[ -z "$FLOOR" ] && FLOOR="$MINOS_MAX"
/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion $FLOOR" "$APPDIR/Contents/Info.plist" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string $FLOOR" "$APPDIR/Contents/Info.plist"
echo "=== 최소 macOS $FLOOR (실측 · 인텔판) ==="

# 번들 폴더 이름 → 보이는 이름(ハンイシキ.app) — build.sh 와 같다(실행 파일 · 데이터 폴더 이름은 ASCII 그대로)
DISPLAY_NAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' "$APPDIR/Contents/Info.plist" 2>/dev/null || true)"
if [ -n "$DISPLAY_NAME" ] && [ "$(basename "$APPDIR" .app)" != "$DISPLAY_NAME" ]; then
    NEWDIR="$(dirname "$APPDIR")/$DISPLAY_NAME.app"
    rm -rf "$NEWDIR"
    if mv "$APPDIR" "$NEWDIR"; then
        echo "=== 번들 이름 → $DISPLAY_NAME.app ==="
        APPDIR="$NEWDIR"
        FWDIR="$APPDIR/Contents/Frameworks"
    else
        echo "⚠ 번들 이름 변경 실패 — ASCII 이름 그대로 진행합니다."
    fi
fi

# 판 번호(CFBundleVersion) — build.sh 와 같은 셈(다음 맥 릴리스 번호). 인텔판은 같은 릴리스에 함께 올라가므로 같은 번호다.
VER="$(tr -d '[:space:]' < "$HERE/../../VERSION")"
LAST_R="$(git -C "$HERE" tag -l "mac-${VER}-r*" 2>/dev/null | sed -nE 's/^mac-.*-r([0-9]+)$/\1/p' | sort -n | tail -1)"
if [ -n "$LAST_R" ]; then
    BUNDLE_VER="$(echo "$VER" | cut -d. -f1-2).$((LAST_R + 1))"
    /usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUNDLE_VER}" "$APPDIR/Contents/Info.plist"
    echo "  판 번호    : ${BUNDLE_VER} (다음 릴리스 r$((LAST_R + 1)))"
fi

echo "=== Codesign (inside-out + --deep --strict verify) ==="
# ★ STRICT_SIGN=1 — 안쪽 번들(캡처용 Chrome)까지 서명 · 검증이 안 되면 멈춘다(r58 후보에서 Chrome 이 서명 없이 나갈 뻔했다).
STRICT_SIGN=1 bash "$HERE/codesign_app.sh" "$APPDIR"

echo "=== Done! (인텔판) ==="
echo "  실행 파일: $(lipo -archs "$APPDIR/Contents/MacOS/$EXE_NAME" 2>/dev/null) · 최소 macOS $FLOOR"
echo "  ⚠ 이 맥의 ~/Applications 에 설치하지 마십시오(사용자의 애플 실리콘 앱을 덮습니다) — 시험은 akashi/iso.py 격리 사본으로."
echo "  DMG: ./make_dmg.sh \"$APPDIR\""
echo "  릴리스에 함께 올리려면: python3 akashi/release.py --notes <알림> --intel (주지 않으면 애플 실리콘판만)"
