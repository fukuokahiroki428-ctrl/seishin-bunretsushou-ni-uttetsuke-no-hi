#!/bin/bash
# Comprehensive codesign script for Predormition.app
# 컴포넌트를 inside-out 으로 서명한 뒤 --deep --strict 로 검증한다.
# ★ set -e 안 씀: 일부 nested(companion) 서명 실패는 허용하되,
#   메인 번들 서명/검증은 반드시 성공해야 하며 실패 시 즉시 비정상 종료(exit 1)한다.

APP="$1"
if [ -z "$APP" ] || [ ! -d "$APP" ]; then
    echo "Usage: $0 <path-to-app-bundle>"
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENTITLEMENTS="${ENTITLEMENTS:-$SCRIPT_DIR/hanishiki.entitlements}"

# ─────────────────────────────────────────────────────────────────────────────
# 서명 ID 선택 (우선순위)
#   1) Developer ID Application — 배포+공증 가능(Gatekeeper 통과). 하드닝 런타임+entitlements 적용.
#   2) Apple Development (사용자 개발자 ID) — 로컬 안정 식별자 → TCC 권한 영구 유지.
#        이전 버전 Predormition 이 이걸로 서명됨. 평범 서명(하드닝 런타임 X) — 이전과 동일 동작.
#   3) ad-hoc(-) — 인증서가 하나도 없을 때. 매 빌드 해시가 바뀌어 권한이 재설정됨.
#   SIGN_ID 환경변수로 강제 지정 가능.
# ─────────────────────────────────────────────────────────────────────────────
# ★ 이름이 아니라 지문(SHA-1 40자)으로 서명한다 — 인증서를 만료 전에 갱신하면 같은 이름의 인증서가 둘 생겨,
#   이름으로 넘기면 codesign 이 'ambiguous' 로 멈췄다(검토). 이름(SIGN_NAME)은 판별 · 기록에만 쓴다.
IDS="$(security find-identity -v -p codesigning 2>/dev/null)"
if [ -z "$SIGN_ID" ]; then
    SIGN_LINE=$(printf '%s\n' "$IDS" | grep -m1 '"Developer ID Application:')
    [ -z "$SIGN_LINE" ] && SIGN_LINE=$(printf '%s\n' "$IDS" | grep -m1 '"Apple Development:')
    if [ -n "$SIGN_LINE" ]; then
        SIGN_ID=$(printf '%s\n' "$SIGN_LINE" | grep -oE '[0-9A-F]{40}' | head -1)
        SIGN_NAME=$(printf '%s\n' "$SIGN_LINE" | sed -E 's/.*"(.*)".*/\1/')
    fi
    [ -z "$SIGN_ID" ] && SIGN_ID="-"
fi
# 지문으로 받았으면 그 이름을, 이름으로 받았으면 그 이름의 지문을 찾는다(같은 이름이 둘이면 첫 것 — 둘 다 같은 신원이다)
if printf '%s' "$SIGN_ID" | grep -qiE '^[0-9a-f]{40}$'; then
    [ -z "${SIGN_NAME:-}" ] && SIGN_NAME=$(printf '%s\n' "$IDS" | grep -i -m1 "$SIGN_ID" | sed -E 's/.*"(.*)".*/\1/')
elif [ "$SIGN_ID" != "-" ]; then
    SIGN_NAME="$SIGN_ID"
    _fp=$(printf '%s\n' "$IDS" | grep -F -m1 "\"$SIGN_ID\"" | grep -oE '[0-9A-F]{40}' | head -1)
    [ -n "$_fp" ] && SIGN_ID="$_fp"
fi
[ -z "${SIGN_NAME:-}" ] && SIGN_NAME="$SIGN_ID"
# ★ 인증서로 서명돼 있던 번들을 ad-hoc 으로 바꾸지 않는다. 그러면 앱의 신원이 바뀌어 macOS 가 권한(TCC)을
#   초기화한다(2026-09-26 실제로 겪음). 인증서가 만료되면(2027-01-17) find-identity -v 에서 빠져 여기로 온다 —
#   예전엔 조용히 ad-hoc 으로 서명했다. 그대로 두면 앱은 봉인이 깨진 채로도 돈다(하드닝 런타임 없음).
#   일부러 ad-hoc 으로 서명하려면 ALLOW_ADHOC=1(격리 사본 시험 등).
if [ "$SIGN_ID" = "-" ] && [ "${ALLOW_ADHOC:-0}" != "1" ]; then
    OLD_TEAM=$(codesign -dvv "$APP" 2>&1 | sed -n 's/^TeamIdentifier=//p')
    if [ -n "$OLD_TEAM" ] && [ "$OLD_TEAM" != "not set" ]; then
        echo "[codesign] ❌ 쓸 수 있는 서명 인증서가 없습니다(만료 · 없음). 팀 $OLD_TEAM 로 서명된 번들을 ad-hoc 으로 바꾸지 않습니다."
        echo "[codesign]    인증서를 갱신한 뒤 다시 하거나, ハンイシキ_개발자인증.command(DMG · 저장소 packaging/)로 직접 다시 서명하십시오."
        echo "[codesign]    (그 파일로 임시 서명을 고르면 됩니다 — 스크립트로 일부러 ad-hoc 이면 ALLOW_ADHOC=1)"
        exit 3
    fi
fi

# ★ codesign 은 Xcode 명령줄 도구의 codesign_allocate 를 쓴다(/usr/bin 의 것은 그쪽으로 넘기는 껍데기다). 큰 macOS 업데이트 뒤엔
#   명령줄 도구가 깨져 있기 일쑤고('invalid active developer path'), DMG 로 설치한 맥에는 아예 없을 수 있다 — 그러면 서명마다
#   실패해 '왜' 를 알 수 없었고, 껍데기가 '도구 설치' 창을 띄우기도 했다. 먼저 본다(xcode-select -p 는 창을 띄우지 않는다).
#   없으면 4 로 끝낸다 — 앱(resealAppBundle)이 이 값을 보고 알맞은 안내를 한다.
#   ★ 파일이 없다고 바로 그만두지 않는다 — macOS 27 의 codesign 은 codesign_allocate 없이도 서명한다(검토 r54: 개발자 도구 자리가
#     깨진 맥에서 실측). r53 은 여기서 4 로 끝내 명령줄 도구가 없는 맥에서 앱의 서명 복구(resealAppBundle)를 막았다.
#     파일 검사는 빠른 길로만 쓰고, 실패하면 임시 폴더의 작은 실행 파일을 임시 서명해 보고 그것도 안 될 때만 4 로 끝낸다.
#   ★ 이 확인은 인증서 고르기 · '팀 서명을 ad-hoc 으로 바꾸지 않음(3)' 뒤에 둔다 — 서명할 인증서가 없으면 codesign 을 한 번도
#     부르지 않고 3 으로 끝난다. 예전엔 앞에 있어, 인증서가 없는 인텔 맥(Ventura · 개발자 도구 없음)에서 켤 때마다 시험 서명이
#     껍데기를 불러 '도구 설치' 창을 띄웠다(검토 2026-12). (security find-identity · codesign -dvv 는 codesign_allocate 를 안 쓴다)
#   ★ macOS 26 보다 옛 판(인텔판의 Ventura 13 등)은 시험 서명을 하지 않는다 — 그 판의 codesign 은 codesign_allocate 껍데기를
#     부르고, 도구가 없으면 그것이 창을 띄운다. 도구 자리가 없으면 바로 4 로 끝낸다. 26 · 27 은 예전처럼 시험해 본다.
_DEV="$(xcode-select -p 2>/dev/null || true)"
_OSMAJ="$(sw_vers -productVersion 2>/dev/null | cut -d. -f1)"
if [ -z "$_DEV" ] || { [ ! -x "$_DEV/usr/bin/codesign_allocate" ] && [ ! -x "$_DEV/Toolchains/XcodeDefault.xctoolchain/usr/bin/codesign_allocate" ]; }; then
    if [ -n "$_OSMAJ" ] && [ "$_OSMAJ" -lt 26 ] 2>/dev/null; then
        echo "✗ Xcode 명령줄 도구가 없거나 macOS 업데이트로 깨졌습니다 — 서명할 수 없습니다."
        echo "   터미널에서:  xcode-select --install   (설치가 끝난 뒤 다시 하십시오)"
        exit 4
    fi
    _PD="$(mktemp -d -t hanishiki_csprobe 2>/dev/null || true)"
    if [ -z "$_PD" ] || ! { cp /usr/bin/true "$_PD/p" 2>/dev/null && codesign --force -s - "$_PD/p" >/dev/null 2>&1; }; then
        [ -n "$_PD" ] && rm -rf "$_PD"
        echo "✗ Xcode 명령줄 도구가 없거나 macOS 업데이트로 깨졌습니다 — 서명할 수 없습니다."
        echo "   터미널에서:  xcode-select --install   (설치가 끝난 뒤 다시 하십시오)"
        exit 4
    fi
    rm -rf "$_PD"
fi
case "$SIGN_NAME" in
    "Developer ID Application:"*) IS_DEVID=1; echo "[codesign] Using Developer ID: $SIGN_NAME" ;;
    "-")  IS_DEVID=0; echo "[codesign] 서명 인증서 없음 → ad-hoc(-)." ;;
    *)    IS_DEVID=0; echo "[codesign] Using identity: $SIGN_NAME (개발자 ID — 로컬 안정 식별자)" ;;
esac

# 하드닝 런타임+타임스탬프+entitlements 는 Developer ID(공증 경로)에서만.
#   Apple Development/ad-hoc 은 이전 버전처럼 평범하게 서명(하드닝 런타임 켜면 entitlements 없이 막힐 위험).
SIGN_FLAGS=(--force --sign "$SIGN_ID")
RUNTIME_FLAGS=()
if [ "$IS_DEVID" = "1" ]; then
    RUNTIME_FLAGS=(--options runtime --timestamp)
    [ -f "$ENTITLEMENTS" ] && RUNTIME_FLAGS+=(--entitlements "$ENTITLEMENTS")
elif [ "$SIGN_ID" != "-" ] && [ "${STRICT_SIGN:-0}" = "1" ] && [ "${NO_TIMESTAMP:-0}" != "1" ]; then
    # ★ 빌드(배포본)는 Apple Development 서명에도 시간 도장(secure timestamp)을 받는다. 도장이 없으면 인증서가 만료된 뒤
    #   (2027-01-17) codesign --verify 가 '지금' 시각으로 인증서를 따져 실패한다 — 이미 내려받은 판이 앱의 봉인 검사 ·
    #   첫실행_준비.command 에서 '서명이 깨졌다' 가 되고, 인증서 없는 맥(인텔판)에서는 고칠 길도 없다. 도장이 있으면 서명한
    #   시각으로 따진다. Apple 의 도장 서버는 Apple Development 인증서도 받는다(2026-12-04 실측). 네트워크가 필요하다 —
    #   먼저 작은 파일로 한 번 해 보고, 안 되면 배포본을 도장 없이 내지 않도록 멈춘다(일부러 없이 하려면 NO_TIMESTAMP=1).
    #   앱의 자동 복구 · 개발자인증 파일(STRICT_SIGN 없음)은 예전처럼 도장 없이 한다(오프라인 · 느린 맥에서도 되게).
    #   ★ 먼저 도장 없이 서명해 본다 — 열쇠고리가 잠겼거나(SSH · 화면 없는 빌드) 인증서 · 키 접근이 막힌 것을 '도장 서버' 탓으로
    #     돌리면 엉뚱하게 네트워크를 보게 된다(검토 r58). 서명이 되는데 도장만 안 되면 서버 쪽이다 — 세 번까지 다시 해 본다.
    _TD="$(mktemp -d -t hanishiki_tsprobe 2>/dev/null || true)"
    if [ -z "$_TD" ] || ! cp /usr/bin/true "$_TD/p" 2>/dev/null; then
        [ -n "$_TD" ] && rm -rf "$_TD"
        echo "[codesign] ❌ 임시 폴더를 만들지 못했습니다(시간 도장 확인용) — 중단."
        exit 1
    fi
    if ! _out="$(codesign --force -s "$SIGN_ID" "$_TD/p" 2>&1)"; then
        rm -rf "$_TD"
        echo "[codesign] ❌ 이 인증서로 서명하지 못했습니다(시간 도장과 무관): $(printf '%s' "$_out" | tail -1)"
        echo "[codesign]    열쇠고리가 잠겼거나(SSH · 화면 없는 빌드) 키 접근이 막혔을 수 있습니다 — 화면 앞에서 다시 하십시오."
        exit 1
    fi
    _ts_ok=0
    for _try in 1 2 3; do
        if _out="$(codesign --force --timestamp -s "$SIGN_ID" "$_TD/p" 2>&1)" \
           && codesign -dvv "$_TD/p" 2>&1 | grep -q '^Timestamp='; then
            _ts_ok=1; break
        fi
        sleep 3
    done
    rm -rf "$_TD"
    if [ "$_ts_ok" = "1" ]; then
        RUNTIME_FLAGS=(--timestamp)
        echo "[codesign] 시간 도장(secure timestamp)을 받습니다 — 인증서가 만료돼도 서명이 유효하게 남습니다"
    else
        echo "[codesign] ❌ 시간 도장 서버(timestamp.apple.com)에서 도장을 받지 못했습니다(세 번): $(printf '%s' "$_out" | tail -1)"
        echo "[codesign]    배포본을 도장 없이 내지 않습니다. 네트워크를 확인한 뒤 이 서명만 다시 하면 됩니다(빌드는 다시 안 해도 됨):"
        echo "[codesign]      STRICT_SIGN=1 bash codesign_app.sh <앱>      (도장 없이 하려면 NO_TIMESTAMP=1)"
        exit 1
    fi
fi

# 실행 코드/번들용(하드닝 런타임 포함). nested 라이브러리에도 적용해도 무해.
sign_rt() { codesign "${SIGN_FLAGS[@]}" "${RUNTIME_FLAGS[@]}" "$@"; }

# ★ 예전에는 모든 서명 호출이 `2>/dev/null || true` 였다. 어디서 실패했는지 알 길이
#   없었고, 마지막 --deep 검증만 "깨졌다" 고 말해 원인을 손으로 찾아야 했다
#   (실제로 파일 54개가 서명이 안 된 채 남아 있었는데 로그에는 아무것도 없었다).
#   이제는 세고, 처음 몇 건은 이유까지 보여 준다.
#   ★ 실패 개수를 변수에 세면 안 된다. 아래 서명 루프들은
#       find ... | while read ...   /   while read ... < <(...)
#     형태라 서브셸에서 돌고, 서브셸에서 올린 변수는 밖으로 나오지 않는다
#     (그래서 처음엔 늘 0 으로 나왔다). 파일에 적어야 밖에서 셀 수 있다.
SIGN_FAIL_LOG="$(mktemp -t predormition_sign)"
trap 'rm -f "$SIGN_FAIL_LOG"' EXIT
try_sign() {
    local out target="${*: -1}"
    if out="$(sign_rt "$@" 2>&1)"; then return 0; fi
    printf '%s\t%s\n' "$target" "$(echo "$out" | tail -1)" >> "$SIGN_FAIL_LOG"
    return 1
}

echo "[codesign] Signing $APP ..."

# 0. 기존 _CodeSignature 제거 · Finder 정보 같은 확장 속성을 먼저 걷는다(남아 있으면 메인 번들 서명이
#    "resource fork, Finder information, or similar detritus not allowed" 로 실패한다 — 2026-11-05 iCloud 의 문서 폴더)
find "$APP" -name "_CodeSignature" -type d -exec rm -rf {} + 2>/dev/null || true
xattr -cr "$APP" 2>/dev/null || true

# 1. companion app 안의 Python.framework 구조 정상화(있을 때만 — 현재 빌드엔 미포함)
find "$APP/Contents/Resources" -maxdepth 1 -name "*.app" -type d 2>/dev/null | while IFS= read -r capp; do
    for loc in "Contents/Resources" "Contents/Frameworks"; do
        fw="$capp/$loc/Python.framework"
        if [ -d "$fw/Versions/3.14" ]; then
            if [ -d "$fw/Versions/Current" ] && [ ! -L "$fw/Versions/Current" ]; then
                rm -rf "$fw/Versions/Current"; ln -sf 3.14 "$fw/Versions/Current"
            fi
            if [ -f "$fw/Python" ] && [ ! -L "$fw/Python" ]; then
                rm -f "$fw/Python"; ln -sf Versions/Current/Python "$fw/Python"
            fi
            if [ -d "$fw/Resources" ] && [ ! -L "$fw/Resources" ]; then
                rm -rf "$fw/Resources"; ln -sf Versions/Current/Resources "$fw/Resources"
            fi
        fi
    done
    find "$capp" -name "*.dist-info" -type d -exec rm -rf {} + 2>/dev/null || true
    find "$capp" -name "*.egg-info" -type d -exec rm -rf {} + 2>/dev/null || true
done

# 2. 모든 Mach-O 바이너리를 개별 서명(가장 안쪽 먼저)
find "$APP" -type f -print0 2>/dev/null | while IFS= read -r -d $'\0' f; do
    if file "$f" 2>/dev/null | grep -q "Mach-O"; then
        try_sign "$f" || true
    fi
done
echo "[codesign] All Mach-O binaries signed"

# 3. Qt 프레임워크
find "$APP/Contents/Frameworks" -maxdepth 1 -name "*.framework" -type d 2>/dev/null | while IFS= read -r fw; do
    try_sign "$fw" || true
done
echo "[codesign] Qt frameworks signed"

# 4. WebEngine 헬퍼(.app)
find "$APP" -name "QtWebEngineProcess.app" -type d 2>/dev/null | while IFS= read -r helper; do
    try_sign "$helper" || true
done
echo "[codesign] WebEngine helper signed"

# 5. Python 프레임워크
find "$APP" -path "*/Python.framework" -not -path "*/Versions/*" -type d 2>/dev/null | while IFS= read -r pfw; do
    try_sign "$pfw" || true
done

# 5.5 ★ Resources 안의 번들(캡처용 Chrome 의 Helper.app · Framework · Chromium.app)을 가장 안쪽부터 서명한다.
#     2번은 파일을 find 가 내놓는 순서로 서명한다. 번들의 주 실행 파일 · 프레임워크 바이너리는 그 안의 번들(Helper.app)이
#     먼저 서명돼 있어야 서명되는데("In subcomponent: … Helper.app"), 그 순서가 디스크마다 달랐다 — 애플 실리콘판은 우연히
#     맞았고, 인텔판(r58 후보)은 Chrome for Testing 의 주 실행 파일 · 프레임워크가 서명되지 않은 채 남았다(mac-x64 판은 원래
#     서명이 없다). Chromium.app 은 Resources/chromium/ 두 단계 밑이라 6번(한 단계)도, 마지막 --deep 검증도(번들 밖 자료로
#     봉인한다) 잡지 못했다. find -depth 는 자식을 부모보다 먼저 내놓는다 = 안쪽부터.
find "$APP/Contents/Resources" -depth -type d \( -name "*.app" -o -name "*.framework" -o -name "*.xpc" -o -name "*.appex" \) \
     -not -path "*/Python.framework/*" -not -name "Python.framework" 2>/dev/null | while IFS= read -r nb; do
    try_sign "$nb" || true
done
echo "[codesign] Nested bundles in Resources signed (inside-out)"

# 6. companion app(있을 때만 — 실패해도 진행)
find "$APP/Contents/Resources" -maxdepth 1 -name "*.app" -type d 2>/dev/null | while IFS= read -r capp; do
    try_sign "$capp" || true
    echo "[codesign] Signed companion: $(basename "$capp") (may have warnings)"
done

# 7. Contents/MacOS 의 실행 파일(yt-dlp/ffmpeg/ffprobe/main exe 등)
find "$APP/Contents/MacOS" -type f -print0 2>/dev/null | while IFS= read -r -d $'\0' f; do
    file "$f" 2>/dev/null | grep -q "Mach-O" && { try_sign "$f" || true; }
done
echo "[codesign] Main executables signed"

# 7.5 개별 서명 결과 보고 — 예전엔 전부 2>/dev/null 로 삼켜서, 마지막 --deep 검증이
#     "깨졌다" 고만 말했고 어디가 문제인지는 손으로 찾아야 했다(파일 54개가 서명이
#     안 된 채 남아 있었는데 로그에는 아무것도 없었다).
#     ★ 앞 단계에서 실패했다가 5.5(안쪽부터)로 서명된 것은 지운다 — 지금도 검증이 안 되는 것만 남긴다.
if [ -s "$SIGN_FAIL_LOG" ]; then
    _still="$(mktemp -t predormition_sign2)"
    while IFS=$'\t' read -r f why; do
        codesign --verify --strict "$f" >/dev/null 2>&1 || printf '%s\t%s\n' "$f" "$why" >> "$_still"
    done < "$SIGN_FAIL_LOG"
    mv -f "$_still" "$SIGN_FAIL_LOG"
fi
if [ -s "$SIGN_FAIL_LOG" ]; then
    nfail=$(wc -l < "$SIGN_FAIL_LOG" | tr -d ' ')
    echo "[codesign] ⚠ 개별 서명 실패 ${nfail} 건 — 아래 검증에서 걸릴 수 있습니다:"
    head -5 "$SIGN_FAIL_LOG" | while IFS=$'\t' read -r f why; do
        echo "[codesign]    ${f#$APP/}"
        echo "[codesign]      $why"
    done
    [ "$nfail" -gt 5 ] && echo "[codesign]    … 외 $((nfail - 5)) 건"
    # ★ 빌드(STRICT_SIGN=1 — build.sh · build-x86_64.sh 의 마지막 서명)에서는 멈춘다. CMake 의 POST_BUILD 서명과
    #   verify_or_resign.sh 는 일부러 엄격하지 않다 — 빌드할 때마다 네트워크(시간 도장)를 쓰지 않게, build.sh 가 뒤에서 다시 엄격하게 한다. 서명 안 된 채 남은 것은 마지막 --deep 검증이
    #   못 잡을 수 있고(Resources 안 번들은 자료로 봉인된다), 애플 실리콘에서는 서명 없는 실행 파일이 아예 돌지 않는다.
    #   앱의 자동 복구 · 개발자인증 파일은 예전처럼 경고만 한다(사용자 맥에서 복구 자체를 막지 않게).
    if [ "${STRICT_SIGN:-0}" = "1" ]; then
        echo "[codesign] ❌ 서명되지 않은 것이 남았습니다(STRICT_SIGN=1) — 중단."
        exit 1
    fi
else
    echo "[codesign] 개별 서명 실패 없음"
fi

# 8. ★ 메인 번들 — 반드시 성공해야 함(실패 시 즉시 중단).
#    일본어/유니코드 앱 이름의 NFC/NFD 충돌 회피: 부모 dir 로 cd 후 상대 경로 사용.
rm -rf "$APP/Contents/_CodeSignature" 2>/dev/null || true
APP_NAME=$(basename "$APP")
APP_PARENT=$(dirname "$APP")
if ! ( cd "$APP_PARENT" && codesign "${SIGN_FLAGS[@]}" "${RUNTIME_FLAGS[@]}" "$APP_NAME" ); then
    echo "[codesign] ❌ 메인 번들 서명 실패 — 중단."
    exit 1
fi
echo "[codesign] Main bundle signed"

# 9. quarantine 제거(로컬 실행 편의 — 다운로드본엔 영향 없음)
xattr -cr "$APP" 2>/dev/null || true
echo "[codesign] Quarantine removed"

# 10. ★ 엄격 검증 — nested 까지(--deep --strict). 실패 시 비정상 종료(거짓 'OK' 방지).
echo "[codesign] Verifying (--deep --strict) ..."
if ! codesign --verify --deep --strict --verbose=2 "$APP"; then
    echo "[codesign] ❌ VERIFY FAILED — 서명이 깨졌습니다(이대로면 실행 시 SIGKILL 위험)."
    exit 1
fi
# 10.5 ★ --deep 은 Resources 안의 번들(캡처용 Chrome)을 코드로 보지 않고 자료로 봉인만 한다 — 그 안이 서명되지 않았어도
#      통과했다(r58 후보 인텔판). 빌드에서는 그 번들들을 하나씩 따로 검증한다.
if [ "${STRICT_SIGN:-0}" = "1" ]; then
    _nbad=0
    while IFS= read -r nb; do
        if ! codesign --verify --strict "$nb" >/dev/null 2>&1; then
            echo "[codesign] ❌ 안쪽 번들 검증 실패: ${nb#$APP/}"
            _nbad=$((_nbad + 1))
        fi
    done < <(find "$APP/Contents/Resources" -depth -type d \( -name "*.app" -o -name "*.framework" -o -name "*.xpc" -o -name "*.appex" \) \
                  -not -path "*/Python.framework/*" -not -name "Python.framework" 2>/dev/null)
    if [ "$_nbad" -gt 0 ]; then
        echo "[codesign] ❌ Resources 안 번들 ${_nbad}개가 서명 검증을 통과하지 못했습니다 — 중단."
        exit 1
    fi
    echo "[codesign] Resources 안 번들 모두 검증됨"
fi
echo "[codesign] ✅ VERIFIED OK"

# Developer ID 서명일 때만 Gatekeeper 평가 미리보기(공증 전이면 reject 가 정상 — 정보용).
if [ "$SIGN_ID" != "-" ]; then
    echo "[codesign] Gatekeeper 평가(spctl):"
    spctl -a -vv --type execute "$APP" 2>&1 || true
    echo "[codesign] 배포하려면: notarytool submit + stapler staple (README 참고)."
fi
