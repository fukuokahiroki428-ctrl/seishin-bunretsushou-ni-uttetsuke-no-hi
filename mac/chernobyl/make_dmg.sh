#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════
#  배포용 DMG 를 만든다.
#
#  사용:  ./make_dmg.sh [bundle.app]
#         (인자 없으면 build/ 의 .app 을 자동으로 찾는다)
#         ./make_dmg.sh build-x86_64/ハンイシキ.app   → 인텔판 build-x86_64/Hanishiki-<판>-intel.dmg
#
#  주의할 점들 — 전에 물린 적이 있는 것들이다:
#   · 파일 이름은 ASCII 로만 만든다. 앱 표시 이름은 ハンイシキ 지만, GitHub 릴리즈
#     자산 이름이나 다른 도구가 비ASCII 에서 깨지는 일이 있어 Hanishiki 를 쓴다.
#   · DMG 에 넣기 전에 서명을 검증한다. 깨진 앱을 담아 배포하면 받는 쪽에서
#     macOS 가 SIGKILL 로 죽인다(원인이 안 보인다).
#   · 이 앱은 공증(notarize)되어 있지 않다. 받는 사람은 Gatekeeper 경고를 본다.
#     공증하려면 notarytool submit + stapler staple 이 따로 필요하다.
# ═══════════════════════════════════════════════════════════════════════════
set -e
cd "$(dirname "$0")"

APP="${1:-$(ls -d build/*.app 2>/dev/null | head -1)}"
[ -n "$APP" ] && [ -d "$APP" ] || { echo "❌ .app 을 찾지 못했습니다."; exit 1; }
APP="$(cd "$(dirname "$APP")" && pwd)/$(basename "$APP")"

VERSION="$(cat ../../VERSION 2>/dev/null || echo 0.0.0)"
# ★ DMG 파일 이름은 ASCII 로 고정한다.
#   번들 폴더 이름은 이제 카타카나(ハンイシキ.app)라 basename 을 쓰면 DMG 이름까지
#   비ASCII 가 된다. GitHub 릴리즈 자산 이름이나 다른 도구에서 깨질 수 있다.
#   실행 파일 이름(CFBundleExecutable)은 ASCII 로 유지되므로 그것을 쓴다.
NAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP/Contents/Info.plist" 2>/dev/null \
        || basename "$APP" .app)"
# 볼륨 이름(창 제목)은 보이는 것이므로 표시 이름을 쓴다.
VOLNAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' "$APP/Contents/Info.plist" 2>/dev/null || echo "$NAME")"
OUT="build/${NAME}-${VERSION}.dmg"
# ★ 인텔판 — 실행 파일에 arm64 가 없고 x86_64 만 있으면 인텔판으로 본다(번들 자신이 말하게 — 폴더 이름에 기대지 않는다).
#   이름 끝에 -intel 을 붙여 애플 실리콘판 DMG 와 이름이 겹치지 않게 하고(같은 릴리스에 둘 다 올라간다), 인텔판 빌드
#   폴더(build-x86_64/)에 둔다. 애플 실리콘판은 위 OUT 그대로다.
#   ★ lipo 가 아니라 /usr/bin/file 로 본다 — lipo 는 개발자 도구(CLT)의 껍데기라, 큰 macOS 갱신 뒤 CLT 가 깨지면(codesign_app.sh
#     머리 주석) 빈 값을 돌려준다. 예전엔 그때 애플 실리콘판으로 넘겨짚어 build/ 의 애플 실리콘 DMG 를 지우고 인텔 앱을 그 이름으로
#     담았다(검토 2026-12). 읽지 못하면 만들지 않는다 — 넘겨짚지 않는다.
INTEL=0
_info="$(/usr/bin/file -b "$APP/Contents/MacOS/$NAME" 2>/dev/null || true)"
HAS_ARM=0; HAS_X86=0
printf '%s' "$_info" | grep -Eq 'arm64e?' && HAS_ARM=1
printf '%s' "$_info" | grep -q 'x86_64' && HAS_X86=1
if [ "$HAS_ARM$HAS_X86" = "00" ]; then
    echo "❌ 실행 파일의 아키텍처를 읽지 못했습니다(${_info:-빈 값}) — DMG 를 만들지 않습니다"
    exit 1
fi
[ "$HAS_ARM" = "0" ] && INTEL=1
if [ "$INTEL" = "1" ]; then
    OUT="build-x86_64/${NAME}-${VERSION}-intel.dmg"
    mkdir -p build-x86_64
    echo "=== 인텔판(x86_64) DMG ==="
fi

# ── 서명 확인 — 깨진 걸 담아 배포하지 않는다 ──────────────────────────────
echo "=== 서명 확인 ==="
if ! codesign --verify --deep --strict "$APP" 2>&1; then
    # ★ '무효' 라고만 하면 원인을 못 찾는다. 실제로 겪은 경우는 번들이 망가진 게
    #   아니라 '고치는 중' 이었다 — 앱은 기동 9초 뒤 봉인이 깨진 걸 알면 스스로
    #   재서명을 시작하고, 그 일은 1분쯤 걸린다. 그 사이에 여기서 검사하면
    #   안쪽만 새로 서명되고 바깥 봉인은 옛것이라 반드시 무효로 나온다.
    #   그러니 진행 중인 재서명이 있는지 먼저 보고 다르게 안내한다.
    if pgrep -f "codesign_app.sh" >/dev/null 2>&1; then
        echo "⏳ 지금 앱이 스스로 서명을 복구하는 중입니다(1분쯤)."
        echo "   그것이 끝난 뒤에 다시 실행하십시오. 번들이 망가진 것이 아닙니다."
    else
        echo "❌ 서명이 유효하지 않습니다. DMG 를 만들지 않습니다."
        echo "   (이대로 배포하면 받는 쪽에서 macOS 가 앱을 죽입니다)"
        echo "   고치려면: ./codesign_app.sh \"$APP\""
    fi
    exit 1
fi
echo "  ✔ 유효"

# ── 담을 것만 모은다 ──────────────────────────────────────────────────────
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT INT TERM
# -R 이 아니라 -Rp: 심볼릭 링크·권한을 그대로 옮겨야 서명 봉인이 유지된다.
cp -Rp "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"      # 끌어다 놓기용

# ── 받는 사람용 안내와 준비 스크립트 ──────────────────────────────────────
#   공증을 안 했으므로 받는 쪽에서 첫 실행이 막힌다. 매번 xattr 명령을 알려 주는
#   대신 더블클릭용 .command 를 같이 넣는다. 그 스크립트는 이 앱 하나의 격리
#   표시만 뗀다 — 시스템 Gatekeeper 는 절대 건드리지 않는다.
# ★ 안내문의 '필요한 macOS' 는 빌드가 실측한 값(LSMinimumSystemVersion)으로 적는다 — 손으로 적은 26.0 은 실제 바닥(26.5)과 달랐고,
#   빌드하는 맥 · Homebrew 가 바뀌면 또 어긋난다. 값을 못 읽으면 DMG 를 만들지 않는다.
_minos="$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$APP/Contents/Info.plist" 2>/dev/null || true)"
if [ -z "$_minos" ]; then echo "❌ 앱의 LSMinimumSystemVersion 을 읽지 못했습니다 — build.sh 를 먼저"; exit 1; fi
for _f in "$(dirname "$0")"/resources/dmg/*; do
    [ -e "$_f" ] || continue
    cp -p "$_f" "$STAGE/"
    case "$_f" in *.txt) sed -i '' "s/@@MINOS@@/$_minos/g" "$STAGE/$(basename "$_f")" ;; esac
    # ★ 인텔판 안내문 — '애플 실리콘(arm64) 맥' 줄만 인텔 맥으로 바꾼다(애플 실리콘판 안내문은 그대로).
    if [ "$INTEL" = "1" ]; then
        case "$_f" in *.txt) sed -i '' "s/애플 실리콘(arm64) 맥/인텔(x86_64) 맥 — 애플 실리콘 맥은 -intel 이 없는 DMG 를 쓰십시오/" "$STAGE/$(basename "$_f")" ;; esac
        # ★ 인텔 맥(OpenCore Legacy Patcher 로 Ventura 를 올린 옛 맥) 전용 안내 — 본 창이 검을 때 켜는 길(main.cpp 의 표시 파일)과
        #   Ventura 에서 여는 법. 화면이 검으면 앱 안의 설정에 손이 닿지 않으니 DMG 안내문에 둔다.
        #   ★ 파일 이름(한글 — NFC/NFD 가 갈릴 수 있다)이 아니라 안내문 안의 '필요한 환경' 머리로 고른다.
        case "$_f" in *.txt) grep -q '필요한 환경' "$STAGE/$(basename "$_f")" && cat >> "$STAGE/$(basename "$_f")" <<'INTELNOTE'


인텔 맥(OpenCore Legacy Patcher) 참고
────────────────────────────────────────────────────────
· 처음 열 때는 2번의 가) xattr 한 줄을 권합니다 — 앱 안의 캡처용 Chrome 까지
  격리 표시가 한 번에 풀립니다. macOS 13·14 에서는 "오른쪽 클릭 → 열기 → 열기"
  로도 열리고, DMG 의 .command 파일도 같은 방법으로 처음 한 번 열 수 있습니다.
  처음 열 때 '확인 중…' 막대가 1분쯤 걸릴 수 있습니다(앱이 약 1.2GB).

· 앱은 약 1.2GB, 이 DMG 는 약 0.6GB 입니다(설치한 뒤 DMG 는 지워도 됩니다).
  128GB 맥이면 macOS 업데이트 · 메모리 스왑용으로 15~20GB 는 비워 두십시오.

· 본 창이 검거나 깜빡이거나 켜자마자 꺼지면, 먼저 OpenCore-Patcher 앱 →
  Post-Install Root Patch → Start Root Patching 을 한 뒤 다시 시동하십시오
  (macOS 업데이트 뒤엔 다시 해야 합니다). 그래도 같으면 앱을 ⌘Q(또는 Dock
  아이콘 오른쪽 클릭 → 종료)로 완전히 끄고 터미널에서
      mkdir -p ~/Library/Application\ Support/Hanishiki
      touch ~/Library/Application\ Support/Hanishiki/software_render
  를 한 뒤 다시 켜십시오. 다음 실행부터 본 창을 GPU 없이 그립니다(조금 느립니다).
  되돌리려면 그 software_render 파일을 지우고 앱을 다시 켜십시오.

· 애플 실리콘 맥의 자료는 "데이터 백업·복원.command" 로 옮겨 올 수 있습니다
  (앱을 끈 채로 하십시오). 파이썬 꾸러미는 인텔판이 따로(pypkgs_x86_64) 받아
  쓰고, software_render 파일은 복원해도 이 맥의 것을 그대로 둡니다. 다만
    - 로컬 AI 엔진은 애플 실리콘용이 따라옵니다. 복원한 뒤 "AI 설치.command" 를
      한 번 더 실행하면 받아 둔 모델은 그대로 두고 엔진만 인텔용으로 바꿉니다.
    - 캡처용 Chrome 의 로그인은 그 맥의 키체인에 묶여 따라오지 않습니다 — 다시
      로그인하십시오. 저장 위치가 외장 디스크나 다른 사용자 폴더면 설정에서 다시
      고르십시오.

· 로컬 AI 는 인텔 맥에서 CPU 로만 돌아 느립니다. 8GB 메모리 · 128GB 디스크라면
  "AI 설치" 의 1) 기본 또는 2) 만 권합니다.

· 5번(개발자인증)은 인텔 맥에서는 하지 않으셔도 됩니다 — Xcode 명령줄 도구(수 GB)가
  있어야 하고, 앱이 '서명' 경고를 내도 앱은 그대로 쓸 수 있습니다.
INTELNOTE
        ;; esac
    fi
    case "$_f" in *.command) chmod +x "$STAGE/$(basename "$_f")" ;; esac
    echo "  동봉: $(basename "$_f")"
done
# 개발자 인증(코드 서명 다시 하기) — 서명 인증서가 만료 · 교체됐을 때 사용자가 직접 돌린다. 원본은 packaging/ 의 하나만 둔다.
_cert="$(dirname "$0")/packaging/ハンイシキ_개발자인증.command"
if [ ! -f "$_cert" ]; then
    echo "❌ $_cert 가 없습니다 — 앱의 안내(서명 인증서 만료 때)가 이 파일을 가리킵니다. 되살린 뒤 다시 하십시오."
    exit 1
fi
cp -p "$_cert" "$STAGE/"
chmod +x "$STAGE/$(basename "$_cert")"
echo "  동봉: $(basename "$_cert")"

echo "=== DMG 만드는 중 ($OUT) ==="
# ★ 둘째 울타리 — arm64 가 없는 번들은 무슨 일이 있어도 build/ 의 애플 실리콘 DMG 자리에 쓰지 않는다
case "$OUT" in
    build/*)
        if [ "$HAS_ARM" != "1" ]; then
            echo "❌ arm64 가 없는 앱을 애플 실리콘판 DMG 자리($OUT)에 쓰려 했습니다 — 멈춥니다"
            exit 1
        fi ;;
esac
rm -f "$OUT"
_vol="$VOLNAME $VERSION"; [ "$INTEL" = "1" ] && _vol="$_vol Intel"
hdiutil create -volname "$_vol" \
               -srcfolder "$STAGE" \
               -ov -format UDZO \
               -quiet \
               "$OUT"

# ── 담긴 것이 성한지 되확인 ───────────────────────────────────────────────
echo "=== 결과 확인 ==="
MNT="$(mktemp -d)"
hdiutil attach "$OUT" -nobrowse -quiet -mountpoint "$MNT"
if codesign --verify --deep --strict "$MNT/$(basename "$APP")" 2>&1; then
    echo "  ✔ DMG 안 앱의 서명 정상"
else
    echo "  ❌ DMG 안에서 서명이 깨졌습니다"
    hdiutil detach "$MNT" -quiet; rmdir "$MNT"; exit 1
fi
MINOS="$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' \
         "$MNT/$(basename "$APP")/Contents/Info.plist" 2>/dev/null || echo '?')"
hdiutil detach "$MNT" -quiet; rmdir "$MNT"

echo ""
echo "=== 완료 ==="
echo "  파일     : $(cd "$(dirname "$OUT")" && pwd)/$(basename "$OUT")"
echo "  크기     : $(du -h "$OUT" | cut -f1)"
echo "  최소 macOS: $MINOS"
echo "  ※ 공증 안 됨 — 받는 사람은 Gatekeeper 경고를 봅니다."
