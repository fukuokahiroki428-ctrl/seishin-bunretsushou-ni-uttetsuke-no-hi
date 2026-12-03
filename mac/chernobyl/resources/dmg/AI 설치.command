#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════
# AI 모델 설치 — DMG 안에 넣어 배포하는 사용자용 실행 파일(더블클릭).
#
#   배포본(DMG)에는 앱만 들어간다. 로컬 AI 모델은 1~9GB 라 GitHub 릴리즈
#   파일당 2GB 제한에 걸려 함께 넣을 수 없다. 이 파일이 모델을 받아
#   설치된 앱 "내부"(Predormition.app/Contents/Resources/llm)에 합쳐 넣는다.
#
#   - 모델은 공식 배포처(Hugging Face)에서 직접 받는다 → 용량 제한 없음.
#   - llama-server(추론 엔진)도 없으면 함께 설치.
#   - 앱 번들 안에 파일을 넣으면 codesign 봉인이 깨지므로 끝에 자동 재서명.
#   - 중간에 끊겨도 다시 실행하면 이어받는다(이미 받은 건 건너뜀).
# ═══════════════════════════════════════════════════════════════════════════
set -uo pipefail

# ★ 앱 파일명. DMG 안의 .app 을 찾아 자동으로 맞춘다 — 이름이 바뀌어도 따라가게.
#   (예전엔 "Predormition" 이 박혀 있어서 이름이 바뀌면 앱을 못 찾았다)
APP_NAME="$(basename "$(ls -d "$(cd "$(dirname "$0")" && pwd)"/*.app 2>/dev/null | head -1)" .app 2>/dev/null)"
[ -z "$APP_NAME" ] && APP_NAME="Hanishiki"
HF="https://huggingface.co/Qwen"

echo ""
echo "════════════════════════════════════════════"
echo "  $APP_NAME — 로컬 AI(ハニワ) 설치"
echo "════════════════════════════════════════════"
echo ""

# ── 1) 앱 찾기 ─────────────────────────────────────────────────────────────
APP=""
for c in "/Applications/$APP_NAME.app" "$HOME/Applications/$APP_NAME.app" \
         "$(cd "$(dirname "$0")" && pwd)/$APP_NAME.app"; do
    [ -d "$c" ] && { APP="$c"; break; }
done
if [ -z "$APP" ]; then
    echo "먼저 $APP_NAME.app 을 Applications 폴더로 끌어넣어 설치해 주세요."
    echo "설치한 뒤 이 파일을 다시 더블클릭하면 됩니다."
    echo ""
    read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."
    exit 1
fi
echo "앱 위치: $APP"

# ★ 앱 안에 넣지 않는다.
#   모델은 5GB 가 넘는데, 앱 안에 두면 앱을 새로 깔거나 지웠다 다시 넣을 때마다
#   함께 사라져 그때마다 5GB 를 다시 받아야 한다(실제로 그렇게 날렸다).
#   서명한 번들에 나중에 파일을 넣는 것이라 서명 봉인도 깨진다.
#   사용자 데이터 폴더에 두면 앱을 몇 번을 다시 깔아도 남는다.
#   (앱은 이 위치를 먼저 보고, 없으면 번들 안을 본다.)
# ★ 폴더 이름은 .app 파일명이 아니라 '실행 파일 이름'(CFBundleExecutable)이다.
#   앱은 app.setApplicationName(APP_NAME_ASCII) 로 데이터 폴더를 정한다. 즉 ASCII 다.
#   .app 파일명은 Finder 표시용이라 카타카나(ハンイシキ.app)인데, 그걸 그대로 쓰면
#   모델을 Miyo/ハンイシキ/llm 에 넣게 되고 앱은 Miyo/Hanishiki 를 봐서 못 찾는다.
#   설치는 끝났다고 나오는데 AI 는 계속 꺼져 있는, 원인이 안 보이는 고장이 된다.
#   (실제로 그 상태였다 — 이 줄이 $APP_NAME 을 쓰고 있었다.)
DATA_NAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP/Contents/Info.plist" 2>/dev/null || echo "$APP_NAME")"
# 새 위치(조직 폴더 없음) 우선, 없으면 옛 Miyo/ 밑.
_sup="$HOME/Library/Application Support"
if [ -d "$_sup/$DATA_NAME" ]; then LLM_DIR="$_sup/$DATA_NAME/llm"
else                              LLM_DIR="$_sup/Miyo/$DATA_NAME/llm"; fi
echo "설치 위치: $LLM_DIR"
echo "  (앱을 다시 설치해도 지워지지 않는 자리입니다)"

# 예전 판이 앱 안에 넣어 둔 것이 있으면 옮겨 온다 — 다시 받지 않아도 되게.
OLD_LLM="$APP/Contents/Resources/llm"
if [ -d "$OLD_LLM" ] && [ -n "$(ls -A "$OLD_LLM" 2>/dev/null)" ] && [ ! -d "$LLM_DIR" ]; then
    echo "예전에 앱 안에 설치된 AI 를 새 자리로 옮깁니다..."
    mkdir -p "$(dirname "$LLM_DIR")"
    if mv "$OLD_LLM" "$LLM_DIR" 2>/dev/null; then
        echo "  옮겼습니다 — 다시 받지 않아도 됩니다."
    else
        cp -R "$OLD_LLM" "$LLM_DIR" && rm -rf "$OLD_LLM" \
            && echo "  옮겼습니다 — 다시 받지 않아도 됩니다."
    fi
fi

if ! mkdir -p "$LLM_DIR" 2>/dev/null; then
    echo ""
    echo "설치 폴더를 만들 수 없습니다: $LLM_DIR"
    echo ""
    read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."
    exit 1
fi

# ── 2) 무엇을 받을지 고르기 ────────────────────────────────────────────────
echo ""
echo "설치할 AI 를 고르세요. (숫자 입력 후 Enter)"
echo ""
echo "  1) 기본        1.0GB  — 대화용. 가볍고 빠름."
echo "  2) 코드 수리   3.0GB  — 기본 + 코드 자가수리용(권장)."
echo "  3) 전체        9.3GB  — 위 전부 + 최고 품질 7B."
echo "  4) 그림 읽기   3.0GB  — 기본 + 그림을 보고 답하는 모델."
echo "  5) 전체+그림  12.3GB  — 3) 과 4) 를 모두."
echo ""
read -r -p "선택 [2]: " CHOICE
CHOICE="${CHOICE:-2}"

# ★ 1순위 = 이 프로젝트의 보관 릴리즈(ai-assets-v1).
#   허깅페이스나 원 배포처가 사라져도 설치할 수 있도록 모델 원본을 직접 보관해 둔다.
#   2GB 넘는 모델은 .partaa/.partab… 로 나눠 올려두고, 받은 뒤 합쳐서 쓴다.
MIRROR="https://github.com/fukuokahiroki428-ctrl/seishin-bunretsushou-ni-uttetsuke-no-hi/releases/download/ai-assets-v1"
# 엔진(llama-server)은 별도 보관 릴리즈. ai-assets-v1 이 immutable 이라 나중에
# 추가할 수 없어 분리했다. macOS arm64/x64 + Windows x64/arm64 4종이 들어 있다.
ENGINE_MIRROR="https://github.com/fukuokahiroki428-ctrl/seishin-bunretsushou-ni-uttetsuke-no-hi/releases/download/ai-engines-v1"

# ── 무결성 대조 ────────────────────────────────────────────────────────────
#   보관 릴리즈에 ENGINES_SHA256.txt / MODELS_SHA256.txt 가 같이 올라와 있는데
#   지금까지 한 번도 쓰지 않았다. 엔진과 모델(최대 3.8GB)을 아무 대조 없이 설치했다.
#   특히 모델은 .partaa/.partab 를 이어붙이는 경로가 있어, 조각 하나만 어긋나도
#   파일은 만들어지고 앱은 깨진 모델을 로드한다.
#
#   목록에 없는 이름(원 배포처에서 받은 경우 등)은 검증을 건너뛰고 통과시킨다.
#   불일치면 파일을 지운다 — 남기면 다음 실행에서 "이미 있음" 으로 건너뛰어
#   손상본이 영구히 자리를 차지한다.
#
#   목록은 한 번만 받아 재사용한다.
SUMS_CACHE=$(mktemp -d)
trap 'rm -rf "$SUMS_CACHE"' EXIT

fetch_sums() {   # fetch_sums <목록URL> → 캐시 파일 경로를 출력
    local url="$1"
    local f="$SUMS_CACHE/$(echo "$url" | tr -c 'A-Za-z0-9' '_')"
    [ -s "$f" ] || curl -fsSL "$url" -o "$f" 2>/dev/null || :
    printf '%s' "$f"
}

verify_sha256() {   # verify_sha256 <파일> <목록상의이름> <목록URL> <라벨>
    local path="$1" name="$2" listurl="$3" label="$4"
    local list want got
    list=$(fetch_sums "$listurl")
    [ -s "$list" ] || { echo "  ⚠ $label 체크섬 목록을 받지 못했습니다 — 검증 생략"; return 0; }
    # "<해시>  <이름>" 또는 "<해시> *<이름>"
    want=$(awk -v n="$name" '{ f=$2; sub(/^\*/,"",f); if (f==n) { print $1; exit } }' "$list")
    if [ -z "$want" ]; then
        echo "  ⚠ $label 체크섬 목록에 $name 이(가) 없습니다 — 검증 생략"
        return 0
    fi
    echo "  · 무결성 확인 중..."
    got=$(shasum -a 256 "$path" 2>/dev/null | awk '{print $1}')
    if [ "$want" = "$got" ]; then echo "  ✔ 체크섬 확인"; return 0; fi
    echo "  ✗ 체크섬 불일치 — 받은 파일이 손상됐습니다. 지웁니다."
    echo "     기대: $want"
    echo "     실제: $got"
    rm -f "$path"
    return 1
}

M15="$HF/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf"
M3="$HF/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf"
MC3="$HF/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/qwen2.5-coder-3b-instruct-q4_k_m.gguf"
MC7A="$HF/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/main/qwen2.5-coder-7b-instruct-q4_k_m-00001-of-00002.gguf"
MC7B="$HF/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/main/qwen2.5-coder-7b-instruct-q4_k_m-00002-of-00002.gguf"

# ── 그림을 읽는 모델 ───────────────────────────────────────────────────────
#   ★ 두 파일이 한 벌이다. 모델만 받으면 그림을 못 읽는다.
#     mmproj 는 그림을 모델이 알아듣는 형태로 바꿔 주는 부품이다.
#   ★ 받는 곳이 Qwen 공식이 아니라 ggml-org 인 이유:
#     Qwen 공식 VL GGUF 저장소는 접근이 막혀 있다(실측 HTTP 401).
#     ggml-org 는 llama.cpp 를 만드는 쪽이고, 이 앱의 엔진과 같은 계열이다.
#     실측: 모델 1.8GB · mmproj 1.2GB, 둘 다 정상 응답(HTTP 206).
VLHF="https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF/resolve/main"
MV3="$VLHF/Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf"
MV3P="$VLHF/mmproj-Qwen2.5-VL-3B-Instruct-f16.gguf"

case "$CHOICE" in
    1) MODELS="$M15" ;;
    3) MODELS="$M15 $M3 $MC3 $MC7A $MC7B" ;;
    4) MODELS="$M15 $MV3 $MV3P" ;;
    5) MODELS="$M15 $M3 $MC3 $MC7A $MC7B $MV3 $MV3P" ;;
    *) MODELS="$M15 $MC3" ;;
esac

# ── 3) llama-server(추론 엔진) ─────────────────────────────────────────────
SRV="$LLM_DIR/llama-server"
# ★ 아키텍처는 하드웨어에 묻는다 — 로제타 아래 터미널은 uname -m 이 x86_64 라 Intel 엔진을 받았고, 그 엔진은 로제타가 빠지는
#   macOS 에서 'Bad CPU type' 으로 멈춘다(앱은 애플 실리콘 전용). 이미 깔린 엔진이 Intel 전용이면 arm64 판으로 바꾼다(검토 r54).
#   lipo 는 개발자 도구의 껍데기라 도구 없는 맥에서 설치 창을 띄운다 — /usr/bin/file 로 본다.
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then PAT="macos-arm64"; else PAT="macos-x64"; fi
# ★ 인텔 맥(macos-x64)에서도 arch 를 본다(검토 L1) — 애플 실리콘 맥의 데이터 폴더를 '데이터 백업·복원' 으로 옮겨 오면
#   llm/ 의 arm64 전용 엔진이 따라와 '이미 설치됨' 으로 넘어가고, 앱에서 'Bad CPU type' 으로 뜨지 않는다.
srv_ok() {
    [ -x "$SRV" ] || return 1
    if [ "$PAT" = "macos-arm64" ]; then /usr/bin/file -b "$SRV" 2>/dev/null | grep -Eqw 'arm64e?'
    else /usr/bin/file -b "$SRV" 2>/dev/null | grep -qw 'x86_64'; fi
}
if ! srv_ok; then
    echo ""
    if [ -x "$SRV" ]; then
        if [ "$PAT" = "macos-arm64" ]; then echo "   설치된 엔진이 Intel 전용이라 arm64 판으로 바꿉니다"
        else echo "   설치된 엔진이 애플 실리콘 전용이라 Intel 판으로 바꿉니다"; fi
    fi
    echo "▶ 추론 엔진(llama-server) 설치 중..."
    # ★ 1순위 = 우리 엔진 보관본(ai-engines-v1). 모델과 같은 원칙이다.
    #   원 배포처(ggml-org)가 사라지거나 자산 이름 규칙이 바뀌어도 설치가 되게
    #   엔진 바이너리를 직접 들고 있는다. 보관본은 지금 모델과 맞물려 동작이
    #   확인된 조합이라 최신본보다 오히려 예측 가능하다.
    #   보관본이 없을 때만 원 배포처의 최신 릴리즈를 찾는다.
    ENGINE_NAME="llama-engine-$PAT.tar.gz"
    ENGINE_FROM_MIRROR=1
    ZIP_URL="$ENGINE_MIRROR/$ENGINE_NAME"
    if ! curl -fsIL "$ZIP_URL" >/dev/null 2>&1; then
        echo "   보관본이 없어 원 배포처에서 찾습니다..."
        ENGINE_FROM_MIRROR=0
        ZIP_URL=$(curl -fsSL https://api.github.com/repos/ggml-org/llama.cpp/releases/latest \
            | grep -o '"browser_download_url": *"[^"]*"' | grep "$PAT" | head -1 \
            | sed 's/.*": *"//; s/"$//')
    fi
    if [ -z "$ZIP_URL" ]; then
        echo "  ✗ 엔진 다운로드 주소를 찾지 못했습니다. 인터넷 연결을 확인해 주세요."
        read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."; exit 1
    fi
    TMP=$(mktemp -d)
    ARCHIVE="$TMP/llama_archive"
    OK=0
    if curl -fL --retry 3 -o "$ARCHIVE" "$ZIP_URL"; then
        # 보관본에서 받았을 때만 대조한다 — 원 배포처 파일은 목록에 없다.
        if [ "$ENGINE_FROM_MIRROR" = "1" ] \
           && ! verify_sha256 "$ARCHIVE" "$ENGINE_NAME" "$ENGINE_MIRROR/ENGINES_SHA256.txt" "엔진"; then
            echo "  ✗ 엔진 무결성 확인 실패 — 설치를 중단합니다."
            rm -rf "$TMP"
            read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."; exit 1
        fi
        mkdir -p "$TMP/x"
        # ★ mac/linux 자산은 .tar.gz, windows 는 .zip — 확장자로 분기(unzip 으로 tar.gz 를 풀면 실패).
        case "$ZIP_URL" in
            *.tar.gz|*.tgz) tar -xzf "$ARCHIVE" -C "$TMP/x" 2>/dev/null && OK=1 ;;
            *.zip)          unzip -oq "$ARCHIVE" -d "$TMP/x" 2>/dev/null && OK=1 ;;
            *)              tar -xzf "$ARCHIVE" -C "$TMP/x" 2>/dev/null && OK=1 || \
                            { unzip -oq "$ARCHIVE" -d "$TMP/x" 2>/dev/null && OK=1; } ;;
        esac
    fi
    if [ "$OK" = "1" ]; then
        rm -f "$SRV" "$LLM_DIR"/*.dylib 2>/dev/null   # 옛 엔진 · 그 dylib 를 새것 옆에 남기지 않는다(모델 *.gguf 는 그대로)
        find "$TMP/x" -name "llama-server" -type f -exec cp {} "$LLM_DIR/" \; 2>/dev/null
        find "$TMP/x" -name "*.dylib" -exec cp {} "$LLM_DIR/" \; 2>/dev/null
        chmod +x "$SRV" 2>/dev/null
        if [ -x "$SRV" ]; then echo "  ✔ 엔진 설치 완료"; else echo "  ✗ 엔진 파일을 찾지 못했습니다"; fi
    else
        echo "  ✗ 엔진 설치 실패 (인터넷 연결을 확인해 주세요)"
        FAIL_ENGINE=1
    fi
    rm -rf "$TMP"
else
    echo "▶ 추론 엔진 이미 설치됨 — 건너뜀"
fi

# ── 4) 모델 받기 (이어받기 지원) ───────────────────────────────────────────
FAIL=${FAIL_ENGINE:-0}
for URL in $MODELS; do
    NAME=$(basename "$URL")
    OUT="$LLM_DIR/$NAME"
    if [ -f "$OUT" ]; then
        echo "▶ $NAME — 이미 있음, 건너뜀"
        continue
    fi
    echo ""
    echo "▶ 다운로드: $NAME"

    # ★ 받는 동안에는 항상 "$OUT.part" 에 쓰고, 다 받은 뒤에만 최종 이름으로 옮긴다.
    #   예전에는 최종 이름에 바로 받아서 두 가지 문제가 있었다:
    #     - 창을 닫거나 Ctrl-C 로 끊으면 '잘린 파일' 이 최종 이름으로 남고, 다음 실행에서
    #       "이미 있음, 건너뜀" 으로 처리돼 손상된 모델이 설치 완료로 보고됐다.
    #     - 실패하면 부분 파일을 지워버려서, 안내문과 달리 이어받기가 실제로는 안 됐다.
    # ★ 받는 곳마다 임시 파일을 따로 쓴다. 예전엔 셋이 같은 .part 를 공유해서,
    #   보관본 시도가 실패하며 그 파일을 지울 때 원 배포처에서 받다 만 것까지 같이
    #   지워졌다 → 안내와 달리 폴백 경로는 매번 0부터 다시 받았다.
    MIR_OUT="$OUT.mirror.part"
    MRG_OUT="$OUT.merge.part"
    TMP_OUT="$OUT.part"

    # ① 보관 릴리즈에서 통째로 (-C - 로 이어받기)
    if curl -fL --retry 3 -C - --progress-bar -o "$MIR_OUT" "$MIRROR/$NAME"; then
        mv -f "$MIR_OUT" "$OUT"
        if ! verify_sha256 "$OUT" "$NAME" "$MIRROR/MODELS_SHA256.txt" "모델"; then FAIL=1; continue; fi
        echo "  ✔ 완료(보관본)"
        continue
    fi

    # ② 보관 릴리즈의 분할본 (2GB 넘는 모델은 .partaa/.partab… 로 올려둠)
    #   ★ 경로에 공백이 있어도 안전하도록 배열로 모은다(예전엔 따옴표 없는 $PARTS 라
    #     공백 있는 경로에서 병합이 통째로 실패했다).
    PARTS=(); OK=1
    for SFX in aa ab ac ad ae af; do
        if curl -fsIL "$MIRROR/$NAME.part$SFX" >/dev/null 2>&1; then
            echo "   조각 part$SFX 받는 중..."
            if curl -fL --retry 3 -C - --progress-bar -o "$OUT.chunk$SFX" "$MIRROR/$NAME.part$SFX"; then
                PARTS+=("$OUT.chunk$SFX")
            else OK=0; break; fi
        else
            break
        fi
    done
    if [ "${#PARTS[@]}" -gt 0 ] && [ "$OK" = "1" ]; then
        if cat "${PARTS[@]}" > "$MRG_OUT"; then
            rm -f "${PARTS[@]}"
            mv -f "$MRG_OUT" "$OUT"
            # 조각을 이어붙인 경로라 여기가 특히 중요하다 — 하나만 어긋나도 파일은 만들어진다.
            if ! verify_sha256 "$OUT" "$NAME" "$MIRROR/MODELS_SHA256.txt" "모델"; then FAIL=1; continue; fi
            echo "  ✔ 완료(보관본 조각 합침)"
            continue
        fi
    fi
    [ "${#PARTS[@]}" -gt 0 ] && rm -f "${PARTS[@]}"
    # ★ 여기서 지우는 건 이 경로가 만든 것들뿐 — $TMP_OUT(원 배포처 이어받기용)은 건드리지 않는다.
    rm -f "$MIR_OUT" "$MRG_OUT" 2>/dev/null

    # ③ 원 배포처(Hugging Face)
    echo "   보관본이 없어 원 배포처에서 받습니다..."
    if curl -fL --retry 3 -C - --progress-bar -o "$TMP_OUT" "$URL"; then
        mv -f "$TMP_OUT" "$OUT"
        # 원 배포처 파일도 보관본과 같으면 목록에 있다. 없으면 검증을 건너뛴다.
        if ! verify_sha256 "$OUT" "$NAME" "$MIRROR/MODELS_SHA256.txt" "모델"; then FAIL=1; continue; fi
        echo "  ✔ 완료"
    else
        # ★ 부분 파일(.part)은 남겨둔다 — 다시 실행하면 -C - 가 이어받는다.
        echo "  ✗ 실패 — 다시 실행하면 받다 만 지점부터 이어받습니다"
        FAIL=1
    fi
done

# ── 5) 서명은 건드리지 않는다 ─────────────────────────────────────────────
#   모델 · llama-server 는 앱 밖(자료 폴더)에 둔다 — 앱 번들은 바뀌지 않는다. 예전엔 여기서 첫 번째 인증서(없으면 임시 서명)로
#   --deep 재서명했다: 인증서가 만료된 맥에서는 앱이 말없이 임시 서명으로 바뀌어 macOS 권한(전체 디스크 접근 · 자동화)이 풀렸고,
#   --deep 은 macOS 13 부터 서명에 쓰지 말라는 옵션이다. 옛 판이 앱 안에 둔 AI 를 옮겨 왔다면(위 3번) 앱을 켤 때 스스로 봉인을
#   고친다(인증서를 지문으로 골라 · 임시 서명으로 내려가지 않게 — 앱 안의 codesign_app.sh).

echo ""
echo "════════════════════════════════════════════"
if [ "$FAIL" = "0" ]; then
    echo "  ✅ 설치 완료!"
    echo "  앱을 열고 설정 → 로컬 AI 에서 'AI 켜기' 를 누르세요."
    echo "  대화창에 '코드 고쳐줘' 라고 하면 스스로 점검·수리합니다."
else
    echo "  ⚠ 일부 파일을 받지 못했습니다."
    echo "  이 파일을 다시 더블클릭하면 못 받은 것만 이어받습니다."
fi
echo "════════════════════════════════════════════"
echo ""
read -n 1 -s -r -p "아무 키나 누르면 닫힙니다..."
echo ""
