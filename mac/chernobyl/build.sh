#!/bin/bash
set -e
cd "$(dirname "$0")"

# ═══ 빌드 잠금 ═══════════════════════════════════════════════════════════
#  같은 build/ 에서 빌드를 두 개 겹쳐 돌리면 서로의 산출물을 지운다.
#  make/ninja 는 링크 전에 대상 파일을 지우므로, 뒤에 시작한 쪽이 앞선 쪽이 막
#  만들어 둔 실행 파일을 없애 버린다. 그러면 빌드는 '성공' 이라고 하는데
#  Contents/MacOS 에 실행 파일이 없어 앱이 조용히 안 뜬다(실제로 두 번 겪었다).
#
#  mkdir 은 원자적이라 잠금으로 쓸 수 있다(flock 은 맥 기본에 없다).
LOCK="build/.build.lock"
mkdir -p build
if ! mkdir "$LOCK" 2>/dev/null; then
    OWNER="$(cat "$LOCK/pid" 2>/dev/null || echo '?')"
    if [ "$OWNER" != "?" ] && kill -0 "$OWNER" 2>/dev/null; then
        echo "❌ 이미 빌드가 돌고 있습니다 (PID $OWNER). 끝난 뒤에 다시 실행하세요."
        echo "   강제로 풀려면:  rm -rf '$PWD/$LOCK'"
        exit 1
    fi
    echo "⚠ 남아 있던 잠금을 정리합니다(PID $OWNER 는 이미 없음)."
    rm -rf "$LOCK"; mkdir "$LOCK"
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT INT TERM

echo "=== Building ==="
cmake --build build --target Hanishiki

# 빌드 산출 .app 자동 탐색(이름은 -DAPP_NAME 옵션에 따라 달라짐 — 하드코딩 금지). 인자/ENV 로 지정 가능.
APPDIR="${1:-${APPDIR:-$(ls -d build/*.app 2>/dev/null | head -1)}}"
if [ -z "$APPDIR" ] || [ ! -d "$APPDIR" ]; then
    echo "❌ build/ 에 .app 이 없습니다. cmake 구성/빌드를 확인하세요."
    exit 1
fi
FWDIR="$APPDIR/Contents/Frameworks"

echo "=== macdeployqt ($APPDIR) ==="
MACDEPLOYQT="$(command -v macdeployqt || echo /opt/homebrew/opt/qtbase/bin/macdeployqt)"
"$MACDEPLOYQT" "$APPDIR" 2>&1 | grep -v "^$\|File exists" || true
# ★ Qt 6.12 의 macdeployqt 는 qt.conf 를 더는 쓰지 않는다(6.11 은 썼다). 앱은 main.cpp 에서 번들 PlugIns 로 플러그인 경로를
#   고정하므로 없어도 돌지만, 판마다 번들 모양이 달라지지 않게 r47 과 같은 것을 둔다.
if [ ! -f "$APPDIR/Contents/Resources/qt.conf" ]; then
  printf '[Paths]\nPlugins = PlugIns\nImports = Resources/qml\nQmlImports = Resources/qml\n' > "$APPDIR/Contents/Resources/qt.conf"
  echo "  qt.conf 를 두었습니다(macdeployqt 가 쓰지 않음)"
fi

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

# ★ companion sub-app(anipo/AINU) 재복사 제거 — CMakeLists 가 의도적으로 제외한 것.
#   이들은 codesign "sealed resource missing" → 번들이 macOS 에서 SIGKILL 되는 원인이었다.
#   (이전 build.sh 가 이걸 다시 넣어 CMake 가 고친 버그를 재현하고 있었음)

# ★ QtWebEngineProcess 헬퍼의 /opt/homebrew 절대경로 → @rpath 정정 (macdeployqt 가 헬퍼는 안 고침).
#   안 하면 배포본에서 렌더러가 못 떠 '백지 창'이 된다. (위 @executable_path 처리와 상보적)
bash "$(dirname "$0")/fix_webengine_helper.sh" "$APPDIR" || true

# ★ 서명 직전: 끊어진 심볼릭 링크 제거.
#   codesign --verify --deep 는 끊어진 링크를 하나라도 만나면 그 위치가 아니라
#   앱 전체를 가리키며 "No such file or directory" 로 실패한다. 원인을 찾기가 아주 나쁘다.
#   그런 앱을 macOS 는 SIGKILL 로 죽인다.
#   같은 정리가 CMakeLists 의 POST_BUILD 에도 있지만 그건 '타겟이 다시 링크될 때만' 돈다.
#   build.sh 는 소스 변경 없이도 macdeployqt 와 헬퍼 수정을 다시 돌리는 별도 경로이므로
#   여기에도 있어야 한다(실제로 없어서 두 번째 빌드마다 서명이 깨졌다).
#   CMake 쪽처럼 링크를 몽땅 지우지는 않는다 — Frameworks 에는 libfoo.1.dylib 같은
#   정상 링크도 있다. 끊어진 것만 고른다.
BROKEN=0
while IFS= read -r link; do
    [ -z "$link" ] && continue
    echo "  끊어진 링크 제거: ${link#$APPDIR/}"
    rm -f "$link"; BROKEN=$((BROKEN + 1))
done < <(find "$APPDIR" -type l ! -exec test -e {} \; -print 2>/dev/null)
[ "$BROKEN" -gt 0 ] && echo "=== 끊어진 심볼릭 링크 $BROKEN 개 정리함 ==="

# ★ 소스의 자원을 번들에 다시 맞춘다(codesign 앞에서).
#   CMake 의 자원 복사가 POST_BUILD 라 '타겟이 다시 링크될 때만' 도는 탓에,
#   자원만 바꾼 빌드는 조용히 옛것을 남긴다. 자세한 사정은 sync_resources.sh 주석 참고.
#   같은 스크립트를 CMake 의 항상 도는 타겟도 부른다(IDE·CI 경로 보호).
echo "=== 자원 동기화(소스 → 번들) ==="
bash "$(dirname "$0")/sync_resources.sh" "$APPDIR"

# ★ 번들 도구의 아키텍처 확인은 서명 직전으로 옮겼다(아래 '번들 안 모든 실행 파일이 arm64 인지') — perl 을 넣은 뒤에 · 전부를 본다.

# ★ Info.plist 의 LSMinimumSystemVersion 을 '실제로 필요한 값' 으로 맞춘다.
#   Info.plist.in 에는 12.0 이라고 손으로 적혀 있었는데, 실측하면 26.0 이 필요하다
#   (실행 파일 minos 26.0, 그리고 QtWebChannel·libicu 등 Homebrew dylib 63개가 26.0).
#   그 값은 우리가 고른 게 아니라 Homebrew 병이 어떤 macOS 에서 만들어졌느냐로 정해진다.
#   손으로 적어 두면 Homebrew 를 올릴 때마다 조용히 어긋나고, 그러면 macOS 12~25
#   사용자는 설치는 되는데 실행만 안 되는(원인 안 보이는) 상태가 된다.
#   → 번들 안 Mach-O 들의 minos 최대값을 그때그때 계산해 적는다.
#   반드시 codesign 앞에서 — plist 를 서명 뒤에 고치면 봉인이 깨진다.
FLOOR="$(
  { vtool -show-build "$APPDIR/Contents/MacOS/$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APPDIR/Contents/Info.plist")" 2>/dev/null
    find "$APPDIR/Contents/Frameworks" "$APPDIR/Contents/PlugIns" -type f 2>/dev/null | while IFS= read -r f; do
        file -b "$f" 2>/dev/null | grep -q "Mach-O" && vtool -show-build "$f" 2>/dev/null
    done
  } | awk '/minos/{print $2}' | sort -V | tail -1
)"
if [ -n "$FLOOR" ]; then
    DECLARED="$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$APPDIR/Contents/Info.plist" 2>/dev/null || echo '')"
    if [ "$DECLARED" != "$FLOOR" ]; then
        echo "=== 최소 macOS 정정: ${DECLARED:-(없음)} → $FLOOR (실측) ==="
        /usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion $FLOOR" "$APPDIR/Contents/Info.plist" 2>/dev/null \
          || /usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string $FLOOR" "$APPDIR/Contents/Info.plist"
    else
        echo "=== 최소 macOS $FLOOR (선언과 실측 일치) ==="
    fi
fi

# ★ 번들 폴더 이름을 '보이는 이름'(카타카나)으로 바꾼다 — 서명 직전에.
#   Finder 는 .app 의 파일명을 그대로 보여준다. CFBundleDisplayName 은 메뉴 막대·Dock
#   에만 쓰인다(실측: LSDisplayName=ハンイシキ 인데 kMDItemDisplayName=Hanishiki 였다).
#   그래서 폴더 이름을 바꿔야 Finder 에도 카타카나로 뜬다.
#   ★ 바꾸는 것은 '폴더 이름' 뿐이다:
#     · 실행 파일 이름(CFBundleExecutable)은 ASCII 그대로 — kill_app.sh 의 pgrep -x 가 쓴다.
#     · 사용자 데이터 경로는 app.setApplicationName(ASCII) 이 정하므로 영향 없다.
#       (여기를 잘못 건드리면 데이터 폴더가 갈라져 설정·수집물을 잃는다.)
#     · DMG 파일 이름도 ASCII 로 둔다(make_dmg.sh 가 실행 파일 이름을 쓴다).
#   codesign 앞에서 해야 한다 — 서명 뒤에 옮기면 경로가 바뀌어 다시 서명해야 한다.
DISPLAY_NAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' "$APPDIR/Contents/Info.plist" 2>/dev/null || true)"
if [ -n "$DISPLAY_NAME" ] && [ "$(basename "$APPDIR" .app)" != "$DISPLAY_NAME" ]; then
    NEWDIR="$(dirname "$APPDIR")/$DISPLAY_NAME.app"
    rm -rf "$NEWDIR"
    if mv "$APPDIR" "$NEWDIR"; then
        echo "=== 번들 이름 → $DISPLAY_NAME.app (Finder 표시용, 실행 파일은 ASCII 유지) ==="
        APPDIR="$NEWDIR"
        FWDIR="$APPDIR/Contents/Frameworks"
    else
        echo "⚠ 번들 이름 변경 실패 — ASCII 이름 그대로 진행합니다."
    fi
fi

# ★ exiftool 용 perl 을 넣는다 — 서명 '전' 이어야 한다.
#   Apple 이 /usr/bin/perl 을 걷어내는 날 EXIF 기록이 통째로 죽지 않게 들고 다닌다.
#   실패해도 빌드를 멈추지 않는다(앱은 시스템 perl 로 폴백) — 다만 조용히 넘어가지는 않는다.
bash "$(dirname "$0")/bundle_perl.sh" "$APPDIR" || echo "⚠ perl 번들 단계에서 문제가 있었습니다(계속 진행)."

# ★ 번들 perl 은 위의 아키텍처 점검·최소 macOS 실측보다 뒤에 들어온다(그 단계들이
#   먼저 돈다). 그래서 두 점검의 사각지대에 있다 — 여기서 따로 찍어 사람이 보게 한다.
if [ -x "$APPDIR/Contents/Resources/tools/perl/bin/perl" ]; then
    _P="$APPDIR/Contents/Resources/tools/perl/bin/perl"
    echo "=== 번들 perl 점검 ==="
    echo "  아키텍처   : $(lipo -archs "$_P" 2>/dev/null)"
    echo "  최소 macOS : $(vtool -show-build "$_P" 2>/dev/null | awk '/minos/{print $2; exit}')"
    if otool -L "$_P" 2>/dev/null | grep -q "/System/Library/Perl"; then
        echo "  ⚠ 아직 시스템 perl 에 매달려 있습니다 — 들고 다니는 뜻이 없습니다."
    else
        echo "  시스템 의존: 없음 ✓"
    fi
fi

# ★ 판 번호(CFBundleVersion) — VERSION 의 앞 두 자리 + 다음 맥 릴리스 번호(mac-<VERSION>-rN 의 N+1). 예: 4.0.47
#   예전엔 판마다 늘 4.0.0 이라 고침 꾸러미(minApp · maxApp)가 r46 과 r47 을 가르지 못했다. 서명 전에 고친다.
VER="$(tr -d '[:space:]' < "$(dirname "$0")/../../VERSION")"
LAST_R="$(git -C "$(dirname "$0")" tag -l "mac-${VER}-r*" 2>/dev/null | sed -nE 's/^mac-.*-r([0-9]+)$/\1/p' | sort -n | tail -1)"
if [ -n "$LAST_R" ]; then
    BUNDLE_VER="$(echo "$VER" | cut -d. -f1-2).$((LAST_R + 1))"
    /usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUNDLE_VER}" "$APPDIR/Contents/Info.plist"
    echo "  판 번호    : ${BUNDLE_VER} (다음 릴리스 r$((LAST_R + 1)))"
fi

# ★ 번들 안 모든 실행 파일(Mach-O)이 arm64(또는 arm64e)를 품는지 — 서명 직전, perl 까지 넣은 뒤에 전부 본다.
#   예전엔 네 개(ffmpeg · ffprobe · deno · rclone)만, 그것도 빌드하는 맥의 uname -m 과 견주어 '알리기만' 했다. 로제타는 macOS 27 을
#   끝으로 빠진다(애플, WWDC 2025) — Intel 전용 파일이 하나라도 섞이면 다음 macOS 에서 그 기능이 'Bad CPU type' 으로 멈춘다.
#   빌드를 세운다. (ffprobe 가 x86_64 로만 들어가 아무도 몰랐던 적이 있다 — 이 맥엔 로제타가 있어 그냥 돌았다)
echo "=== 번들 안 모든 실행 파일이 arm64 인지 (로제타는 macOS 27 뒤 사라진다) ==="
NOARM=0; NMACHO=0
while IFS= read -r -d '' f; do
    A="$(lipo -archs "$f" 2>/dev/null)" || continue
    [ -z "$A" ] && continue
    NMACHO=$((NMACHO + 1))
    case " $A " in
        *" arm64 "*|*" arm64e "*) ;;
        *) echo "  ✗ ${f#"$APPDIR"/}: $A — arm64 판으로 바꾸십시오"; NOARM=$((NOARM + 1)) ;;
    esac
done < <(find "$APPDIR/Contents" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' \
                -o \( -path '*.framework/Versions/*' ! -path '*.framework/Versions/*/*/*' \) \) -print0)   # 프레임워크 본체(0644 · 확장자 없음 — Qt 23개)도
if [ "$NOARM" -gt 0 ]; then
    echo "✗ arm64 가 없는 실행 파일 $NOARM 개 — 빌드를 멈춥니다(로제타가 없는 macOS 에서 그 기능이 멈춘다)"
    exit 1
fi
echo "  실행 파일 $NMACHO 개 모두 arm64"

echo "=== Codesign (inside-out + --deep --strict verify) ==="
# 단일 서명 경로로 위임 — 서명/검증 실패 시 codesign_app.sh 가 exit 1 → set -e 로 중단.
# ★ STRICT_SIGN=1 — 안쪽 번들(캡처용 Chrome)까지 서명 · 검증이 안 되면 멈춘다(앱의 자동 복구는 경고만).
STRICT_SIGN=1 bash "$(dirname "$0")/codesign_app.sh" "$APPDIR"

echo "=== Done! ==="
echo "Run: open \"$APPDIR\""
