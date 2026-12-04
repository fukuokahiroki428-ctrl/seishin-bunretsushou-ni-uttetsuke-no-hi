#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════
#  ハンイシキ — 데이터 백업 · 복원
#
#  앱이 사용자 폴더에 두는 것들을 다른 디스크로 통째 옮겨 두거나, 되돌립니다.
#
#      ~/Library/Application Support/Miyo/<앱>/
#        hanishiki_config.json 설정·계정 토큰      ← 가장 중요 (옛 이름: miyo_config.json)
#        llm/                  AI 엔진·모델 (9GB 넘을 수 있음)
#        archive_index.db      산출물 색인
#        script_overrides/     AI 가 고친 스크립트
#        chrome_capture_profile*/  캡쳐용 크롬 프로필(로그인 상태)
#        tools/                yt-dlp 자동 갱신본
#
#  ★ 백업한 뒤에는 반드시 '검증' 합니다 — 항목 수와 핵심 파일 해시를 대조합니다.
#    검증을 통과해야만 원본을 지울 수 있게 했습니다. 복사가 덜 됐는데 지워 버리면
#    되돌릴 수가 없기 때문입니다.
#
#  ★ 지울 때도 영구 삭제하지 않습니다 — 휴지통으로 옮깁니다.
# ═══════════════════════════════════════════════════════════════════════════
set -uo pipefail

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
# ★ 데이터 폴더 위치.
#   지금은 조직 폴더 없이 …/Application Support/<앱> 을 쓴다.
#   예전엔 …/Application Support/Miyo/<앱> 이었다('Miyo' 는 카메라 시절 흔적).
#   앱이 기동할 때 옛 위치를 새 위치로 옮기지만, 아직 한 번도 안 띄웠으면
#   옛 위치에 그대로 있다. 둘 다 본다 — 새 것을 먼저.
data_dir_for() {   # $1 = 앱 이름(ASCII)
    # ★ 옛 위치만 있을 때만 옛 위치를 쓴다. 둘 다 없으면(앱을 한 번도 켜지 않은 맥) 새 위치 — 예전엔 그때도 옛 위치를 내놓아
    #   머리의 '대상 폴더' 는 Miyo/… 인데 복원은 다른 곳에 들어가거나 부모 폴더가 없어 실패했다(검토 r58).
    local sup="$HOME/Library/Application Support"
    if [ ! -d "$sup/$1" ] && [ -d "$sup/Miyo/$1" ]; then echo "$sup/Miyo/$1"; else echo "$sup/$1"; fi
}
BASE="$HOME/Library/Application Support"

# 한 줄 읽기 — 더블클릭(Terminal)과 파이프 실행 양쪽에서 동작하게.
#   [ -r /dev/tty ] 가 참인데 실제로 열면 실패하는 경우가 있어 '열어 보고' 판단한다.
#   ★ 터미널에서 읽기에 '성공' 했으면 빈 줄(Enter 만)도 답이다. 예전엔 빈 답이면 표준 입력을 한 번 더 읽어, Enter 만 누르면
#     말없이 멈춰 있다가 다음에 친 줄이 그 질문의 답이 됐다(검토 r58).
ask() {
    local __v=""
    if { : </dev/tty; } 2>/dev/null && read -r __v </dev/tty; then :; else read -r __v || __v=""; fi
    printf '%s' "$__v"
}

# 메뉴 번호 — 숫자만 · 세 자리까지 · 10진수로. bash 는 '010' 을 8진수(8)로, '08' 은 오류로 읽었다(검토 r58). 아니면 0(그만둠).
menu_num() {
    local s; s="$(printf '%s' "${1:-0}" | tr -d '[:space:]')"
    # ★ 범위([0-9])가 아니라 낱낱이 — ja_JP 로케일의 bash 3.2 는 범위를 정렬 순서로 견줘 전각 '１' 을 숫자로 통과시켰다(검토 r58 4차)
    case "$s" in ''|*[!0123456789]*) echo 0; return ;; esac
    [ "${#s}" -gt 3 ] && { echo 0; return; }
    echo $((10#$s))
}
# 항목 수 — AppleDouble(._이름: exFAT · FAT · SMB 디스크가 확장 속성을 담는 '보이는' 파일)은 빼고 센다. 그렇지 않으면 그런
#   디스크로의 백업은 늘 '항목 수 불일치' 로 검증에 실패했다(검토 r58).
count_items() { find "$1" ! -name '._*' 2>/dev/null | wc -l | tr -d ' '; }
app_running() { pgrep -x "$DATA_NAME" >/dev/null 2>&1; }
# 검증을 통과한 백업에만 남기는 표시(이름은 ASCII — HFS+ · exFAT 의 NFD 이름과 상관없이 찾힌다)
BACKUP_OK=".hanishiki_backup_ok"
# 실패하거나 검증을 못 넘긴 백업 — 좋은 백업처럼 남겨 두면 복원이 그것을 쓰고 '복원 완료' 라 했다(검토 r58). 이름을 바꿔 둔다.
mark_incomplete() {
    if mv "$1" "${1}_불완전" 2>/dev/null; then
        echo "    (이 백업은 '$(basename "$1")_불완전' 으로 이름을 바꿔 두었습니다 — 복원에 쓰지 마십시오)"
    fi
}

# ── 어느 앱의 데이터인가 ──────────────────────────────────────────────────
#   ★ 폴더 이름은 .app 파일명이 아니라 실행 파일 이름(CFBundleExecutable)이다.
#     .app 은 Finder 표시용이라 카타카나(ハンイシキ.app)지만 데이터 폴더는 ASCII 다.
#     이걸 헷갈리면 엉뚱한 곳을 백업하거나, 복원해도 앱이 못 찾는다.
DATA_NAME=""
for CAND in "$SELF_DIR"/*.app "/Applications"/*.app "$HOME/Applications"/*.app; do
    [ -d "$CAND" ] || continue
    ID="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$CAND/Contents/Info.plist" 2>/dev/null || echo "")"
    case "$ID" in
        com.hanishiki.*|com.miyo.*|com.predormition.*)
            DATA_NAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$CAND/Contents/Info.plist" 2>/dev/null || echo "")"
            [ -n "$DATA_NAME" ] && break ;;
    esac
done
if [ -z "$DATA_NAME" ]; then
    N=$(/bin/ls -1d "$BASE"/*/ 2>/dev/null | wc -l | tr -d ' ')
    [ "$N" = "1" ] && DATA_NAME="$(basename "$(/bin/ls -1d "$BASE"/*/ | head -1)")"
fi
[ -z "$DATA_NAME" ] && DATA_NAME="Hanishiki"
DIR="$(data_dir_for "$DATA_NAME")"

echo ""
echo "  ハンイシキ — 데이터 백업 · 복원"
echo "  ═════════════════════════════════════════════"
echo ""
echo "  대상 폴더: $DIR"
echo ""
echo "    1) 백업   — 다른 디스크로 통째 복사하고 검증합니다."
echo "    2) 복원   — 백업에서 되돌립니다."
echo "    0) 그만둔다"
echo ""
printf "  번호를 입력하고 Enter: "
MODE="$(ask)"; MODE="$(printf '%s' "${MODE:-0}" | tr -d '[:space:]')"

# ══════════════════════════════════════════════════════════════════════════
#  백업
# ══════════════════════════════════════════════════════════════════════════
do_backup() {
    if [ ! -d "$DIR" ] || [ -z "$(/bin/ls -A "$DIR" 2>/dev/null)" ]; then
        echo ""; echo "  백업할 것이 없습니다 — $DIR 가 비어 있습니다."; echo ""
        return 1
    fi
    # ★ 앱이 켜져 있으면 복사하는 사이에 파일이 바뀌거나 사라지고, '원본을 휴지통으로' 를 고르면 앱이 쓰던 폴더를 통째로
    #   가져가 그 뒤의 기록이 휴지통에만 남았다(APFS 는 열린 파일이 있어도 옮겨진다 — 검토 r58). 먼저 끄게 한다.
    if app_running; then
        echo ""
        echo "  ✘ 앱이 실행 중입니다. 앱을 ⌘Q 로 완전히 끈 뒤 다시 해 주십시오."
        return 1
    fi
    # ★ 자료 폴더가 다른 디스크를 가리키는 링크여도 '알맹이' 를 복사한다 — cp -R 은 인자로 받은 링크를 따라가지 않아
    #   링크 하나만 담고도 검증을 통과했다(검토 r58).
    local SRCDIR; SRCDIR="$(cd "$DIR" 2>/dev/null && pwd -P)" || { echo "  ✘ $DIR 에 들어가지 못했습니다."; return 1; }

    echo ""
    echo "  들어 있는 것:"
    du -sh "$SRCDIR"/* 2>/dev/null | sort -rh | head -12 | while read -r sz path; do
        printf "    %-8s %s\n" "$sz" "$(basename "$path")"
    done
    local NEED_MB; NEED_MB="$(du -sm "$SRCDIR" 2>/dev/null | cut -f1)"
    echo ""
    echo "  합계: $(du -sh "$SRCDIR" 2>/dev/null | cut -f1)"
    echo ""

    # 붙어 있는 디스크를 보여주고 고르게 한다.
    echo "  어디에 백업할까요?"
    echo ""
    local i=0; local -a VOLS=()
    for v in /Volumes/*; do
        [ -d "$v" ] || continue
        local free_mb; free_mb="$(df -m "$v" 2>/dev/null | tail -1 | awk '{print $4}')"
        [ -z "$free_mb" ] && continue
        # ★ 마운트된 DMG·읽기전용 볼륨은 뺀다.
        #   DMG 를 열어 둔 채로 이 파일을 실행하면 그 DMG 가 목록에 뜬다(여유 0GB).
        #   골라도 쓰지 못하는 항목을 보여 주면 "골랐는데 안 된다" 가 된다.
        #   실제로 써 보고 되는 곳만 남긴다 — df 만으로는 읽기전용을 못 가린다.
        if ! ( : > "$v/.__write_test" ) 2>/dev/null; then continue; fi
        rm -f "$v/.__write_test" 2>/dev/null
        [ "$free_mb" -lt 100 ] && continue          # 100MB 도 없으면 의미 없다
        i=$((i+1)); VOLS[$i]="$v"
        printf "    %d) %-28s 여유 %sGB\n" "$i" "$(basename "$v")" "$((free_mb/1024))"
    done
    i=$((i+1)); VOLS[$i]="$HOME/Desktop"
    printf "    %d) %-28s (바탕화면)\n" "$i" "Desktop"
    echo "    0) 그만둔다"
    echo ""
    printf "  번호: "
    local pick; pick="$(menu_num "$(ask)")"
    [ "$pick" = "0" ] && { echo "  그만두었습니다."; return 1; }
    local VOL="${VOLS[$pick]:-}"
    [ -z "$VOL" ] && { echo "  잘못 고르셨습니다."; return 1; }

    local FREE_MB; FREE_MB="$(df -m "$VOL" 2>/dev/null | tail -1 | awk '{print $4}')"
    if [ "${FREE_MB:-0}" -lt "$((NEED_MB + 500))" ]; then
        echo ""
        echo "  ✘ 공간이 모자랍니다 — 필요 $((NEED_MB/1024))GB, 여유 $((FREE_MB/1024))GB"
        return 1
    fi

    # ★ 이름이 겹치지 않게 — 예전엔 분 단위라, 같은 분에 다시 하면 앞의 백업 '데이터/' 안에 통째로 한 벌이 더 들어가
    #   좋은 백업까지 망가뜨렸다(mkdir -p 가 있던 폴더를 그냥 썼다 — 검토 r58). 초까지 넣고, 그래도 있으면 번호를 붙인다.
    local base="$VOL/ハンイシキ_백업_$(date +%Y-%m-%d_%H%M%S)" DEST n=2
    DEST="$base"
    while [ -e "$DEST" ]; do DEST="${base}_$n"; n=$((n+1)); done
    echo ""
    echo "  백업 위치: $DEST"
    echo "  복사 중… (용량이 크면 수 분 걸립니다)"
    mkdir "$DEST" && mkdir "$DEST/데이터" || { echo "  ✘ 폴더를 만들지 못했습니다."; return 1; }
    if ! cp -Rp "$SRCDIR/." "$DEST/데이터/"; then
        echo "  ✘ 복사에 실패했습니다. 원본은 그대로 있습니다."
        mark_incomplete "$DEST"
        return 1
    fi

    # ── 검증 — 이걸 통과해야만 지울 수 있게 한다 ──────────────────────────
    echo ""
    echo "  검증 중…"
    local A B; A="$(count_items "$SRCDIR")"; B="$(count_items "$DEST/데이터")"
    printf "    항목 수  원본 %s / 백업 %s  " "$A" "$B"
    [ "$A" = "$B" ] && echo "✔" || { echo "✘ 불일치"; echo "  ✘ 검증 실패 — 원본을 지우지 마십시오."; mark_incomplete "$DEST"; return 1; }

    local ok=1
    for f in hanishiki_config.json miyo_config.json api_overrides.json archive_index.db; do
        [ -f "$SRCDIR/$f" ] || continue
        local h1 h2
        h1="$(shasum -a256 "$SRCDIR/$f" 2>/dev/null | cut -d' ' -f1)"
        h2="$(shasum -a256 "$DEST/데이터/$f" 2>/dev/null | cut -d' ' -f1)"
        if [ "$h1" = "$h2" ] && [ -n "$h1" ]; then
            printf "    %-22s ✔\n" "$f"
        else
            printf "    %-22s ✘ 불일치\n" "$f"; ok=0
        fi
    done
    [ "$ok" = "1" ] || { echo "  ✘ 검증 실패 — 원본을 지우지 마십시오."; mark_incomplete "$DEST"; return 1; }

    # ── 되돌리는 법을 백업 옆에 적어 둔다 ─────────────────────────────────
    cat > "$DEST/읽어주십시오_복원안내.txt" <<TXT
ハンイシキ 데이터 백업 — $(date '+%Y-%m-%d %H:%M')
════════════════════════════════════════════════════════

원본: $DIR
크기: $(du -sh "$DEST/데이터" 2>/dev/null | cut -f1)

되돌리는 법
────────────────────────────────────────────────────────
이 폴더의 "데이터 백업·복원.command" 를 두 번 눌러 2) 복원 을 고르시거나,
앱을 ⌘Q 로 끈 뒤 터미널에서 아래 한 줄을 실행하십시오(폴더 '안의 것' 을 옮깁니다 —
"…/데이터/." 의 끝 점까지 그대로).

  mkdir -p "\$HOME/Library/Application Support/$DATA_NAME" && cp -Rp "$DEST/데이터/." "\$HOME/Library/Application Support/$DATA_NAME/"

※ 폴더 이름이 반드시 $DATA_NAME (로마자) 여야 합니다.
   앱이 그 이름으로 찾습니다. 카타카나로 두면 못 찾습니다.

설정만 되돌리고 AI 모델은 새로 받으실 거면 llm/ 만 빼고 복사하십시오.
TXT
    cp -p "$SELF_DIR/$(basename "$0")" "$DEST/" 2>/dev/null || true
    printf 'verified %s items=%s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$A" > "$DEST/$BACKUP_OK"

    echo ""
    echo "  ═════════════════════════════════════════════"
    echo "  ✔ 백업 완료 — 검증까지 통과했습니다."
    echo "    $DEST"
    echo ""
    printf "  원본을 휴지통으로 옮길까요? (y 를 입력하면 옮깁니다): "
    local yn; yn="$(ask)"
    case "$(printf '%s' "$yn" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')" in
        y|yes)
            local dst="$HOME/.Trash/${DATA_NAME}_$(date +%Y%m%d_%H%M%S)"
            if [ -L "$DIR" ]; then
                echo "  원본 자리는 다른 곳($SRCDIR)을 가리키는 링크라 그대로 두었습니다 — 필요하면 직접 정리하십시오."
            elif app_running; then
                echo "  ✘ 그 사이 앱이 켜졌습니다 — 원본을 그대로 두었습니다(앱을 끈 뒤 직접 정리하십시오)."
            elif mv "$DIR" "$dst" 2>/dev/null; then
                echo "  ✔ 원본을 휴지통으로 옮겼습니다(영구 삭제 아님)."
            else
                echo "  ✘ 옮기지 못했습니다 — 원본을 그대로 두었습니다."
            fi ;;
        *) echo "  원본을 그대로 두었습니다." ;;
    esac
    return 0
}

# ══════════════════════════════════════════════════════════════════════════
#  복원
# ══════════════════════════════════════════════════════════════════════════
do_restore() {
    echo ""
    echo "  백업 폴더를 찾는 중…"
    local i=0; local -a CANDS=()
    # ★ 백업 안에 복사해 둔 이 파일로 열면(복원 안내가 그렇게 하라고 한다) 그 백업 자신도 후보다 — 예전엔 디스크 맨 위 ·
    #   바탕화면만 훑어 '백업을 찾지 못했습니다' 로 끝났다(검토 r58).
    # ★ 이름의 한글로 고르지 않는다 — HFS+ · exFAT 디스크는 이름을 풀어쓴(NFD) 꼴로 돌려줘 'ハンイシキ_백업_*' 글롭이 맞지
    #   않았고, 검증까지 통과한 백업을 '찾지 못했습니다' 라 했다(검토 r58). '데이터/' 가 있는 폴더 가운데 검증 표시 · 복원 안내가
    #   있거나 이름 끝이 백업 날짜 꼴(ASCII)인 것을 고른다. 검증 표시가 없는 것(중간에 끊긴 백업 등)은 표를 붙인다.
    local -a CVER=()
    add_cand() {   # $1 = 백업 폴더 · $2 = 덧붙일 말
        local ver=0 tag=""
        { [ -f "$1/$BACKUP_OK" ] || [ -f "$1/읽어주십시오_복원안내.txt" ]; } && ver=1
        case "$1" in *_불완전) ver=0 ;; esac
        [ "$ver" = "1" ] || tag="  ⚠ 검증 안 됨"
        i=$((i+1)); CANDS[$i]="$1"; CVER[$i]="$ver"
        printf "    %d) %-44s %s%s\n" "$i" "$(basename "$1")${2:-}" "$(du -sh "$1/데이터" 2>/dev/null | cut -f1)" "$tag"
    }
    [ -d "$SELF_DIR/데이터" ] && add_cand "$SELF_DIR" " (이 파일이 든 백업)"
    for v in /Volumes/* "$HOME/Desktop" "$SELF_DIR"; do
        [ -d "$v" ] || continue
        for b in "$v"/*; do
            [ -d "$b/데이터" ] || continue
            # ★ 글자가 아니라 같은 파일인지로(-ef) — NFC · NFD 로 철자가 다르면 같은 백업이 두 번 나왔다(검토 r58 4차)
            [ "$b" -ef "$SELF_DIR" ] && continue
            if [ -f "$b/$BACKUP_OK" ] || [ -f "$b/읽어주십시오_복원안내.txt" ]; then :
            else case "$(basename "$b")" in *_20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9]*) ;; *) continue ;; esac
            fi
            add_cand "$b"
        done
    done
    if [ "$i" = "0" ]; then
        echo "    ✘ 백업을 찾지 못했습니다."
        echo "      (디스크가 연결돼 있는지, 폴더 이름이 ハンイシキ_백업_… 인지 확인해 주십시오)"
        return 1
    fi
    echo "    0) 그만둔다"
    echo ""
    printf "  번호: "
    local pick; pick="$(menu_num "$(ask)")"
    [ "$pick" = "0" ] && { echo "  그만두었습니다."; return 1; }
    local SRC="${CANDS[$pick]:-}"
    [ -z "$SRC" ] && { echo "  잘못 고르셨습니다."; return 1; }
    echo "  고른 백업: $SRC"
    if [ "${CVER[$pick]:-0}" != "1" ]; then
        echo "  ⚠ 이 백업은 검증을 통과했다는 표시가 없습니다(백업이 중간에 끊겼거나 실패했을 수 있습니다)."
        printf "     그래도 이것으로 복원할까요? (y): "
        local yv; yv="$(ask)"
        case "$(printf '%s' "$yv" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')" in
            y|yes) ;;
            *) echo "  그만두었습니다."; return 1 ;;
        esac
    fi

    # ★ 앱이 켜져 있으면 복원한 설정을 앱이 끌 때 제 것으로 덮어쓴다 — 먼저 끄게 한다.
    if app_running; then
        echo ""
        echo "  ✘ 앱이 실행 중입니다. 앱을 ⌘Q 로 완전히 끈 뒤 다시 해 주십시오."
        return 1
    fi
    # ★ 한 번도 앱을 켜지 않은 맥(새로 산 맥 · 인텔판을 처음 깐 맥)이면 data_dir_for 가 새 위치를 내놓는다(위 설명).
    # ★ 공간을 먼저 본다 — 지금 것을 휴지통으로 옮겨도 공간은 생기지 않는다. 128GB 맥에 AI 모델(수 GB)까지 든 백업을 넣다가
    #   중간에 차면 반쯤 복사된 폴더가 남았다(검토 r58).
    local NEED_MB FREE_MB
    NEED_MB="$(du -sm "$SRC/데이터" 2>/dev/null | cut -f1)"
    FREE_MB="$(df -m "$BASE" 2>/dev/null | tail -1 | awk '{print $4}')"
    if [ -n "$NEED_MB" ] && [ -n "$FREE_MB" ] && [ "$FREE_MB" -lt "$((NEED_MB + 1024))" ]; then
        echo ""
        echo "  ✘ 공간이 모자랍니다 — 백업 $((NEED_MB/1024))GB(+여유 1GB), 이 맥의 여유 $((FREE_MB/1024))GB. 아무것도 바꾸지 않았습니다."
        echo "    AI 모델이 크면 백업의 데이터/llm 을 빼고 복원한 뒤 'AI 설치' 로 다시 받으셔도 됩니다."
        return 1
    fi
    # ★ 인텔판의 software_render(본 창을 GPU 없이 그리기) 표시 파일은 이 맥의 사정이다 — 복원으로 지우지 않는다.
    local keep_sr=0 TRASHED="" HAD_DATA=0
    [ -f "$DIR/software_render" ] && keep_sr=1
    [ -d "$DIR" ] && [ -n "$(/bin/ls -A "$DIR" 2>/dev/null)" ] && HAD_DATA=1
    if [ -d "$DIR" ] && [ -n "$(/bin/ls -A "$DIR" 2>/dev/null)" ]; then
        echo ""
        echo "  ⚠ 지금 데이터가 이미 있습니다: $DIR"
        printf "     덮어쓰기 전에 휴지통으로 옮깁니다. 계속할까요? (y): "
        local yn; yn="$(ask)"
        case "$(printf '%s' "$yn" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')" in
            y|yes)
                # ★ 옮기지 못했는데 그대로 복사하면 지금 것과 백업이 뒤섞인다 — 멈춘다.
                TRASHED="$HOME/.Trash/${DATA_NAME}_교체전_$(date +%Y%m%d_%H%M%S)"
                if mv "$DIR" "$TRASHED" 2>/dev/null; then
                    echo "     ✔ 기존 것을 휴지통으로 옮겼습니다."
                else
                    echo "     ✘ 기존 것을 휴지통으로 옮기지 못했습니다 — 앱을 끈 뒤 다시 해 주십시오(아무것도 바꾸지 않았습니다)."
                    return 1
                fi ;;
            *) echo "  그만두었습니다."; return 1 ;;
        esac
    fi

    echo ""
    echo "  복원 중…"
    # ★ 폴더 '안의 것' 을 옮긴다. 예전엔 cp -Rp "$SRC/데이터" "$DIR" 이라, 빈 폴더가 있으면 그 밑에 '데이터/' 가 한 단계 더
    #   생겨 앱이 아무것도 못 찾는데도 '복원 완료' 라 했다(검토 r58).
    mkdir -p "$DIR"
    if cp -Rp "$SRC/데이터/." "$DIR/"; then
        # ★ exFAT · FAT 디스크의 백업이면 확장 속성 대신 '._이름' 파일이 딸려 온다 — 짝(이름)이 있는 것만 걷는다.
        find "$DIR" -name '._*' -type f 2>/dev/null | while IFS= read -r f; do
            n="$(basename "$f")"
            # 짝이 끊긴 링크(Chrome 의 SingletonLock 등)여도 짝이다
            { [ -e "$(dirname "$f")/${n#._}" ] || [ -L "$(dirname "$f")/${n#._}" ]; } && rm -f "$f"
        done
        # software_render — 이 맥에 있던 것은 늘 남긴다. 백업에 딸려 온 것도 지우지 않는다: 같은 인텔 맥으로 되돌리는 경우
        #   (백업한 뒤 원본을 휴지통으로 옮겼거나 macOS 를 다시 깐 경우)라면 그 표시가 없으면 본 창이 다시 검다(검토 r58).
        #   애플 실리콘판은 이 파일을 보지 않는다. 남긴 것은 알려 준다.
        local sr_from_backup=0
        if [ "$keep_sr" = "1" ]; then touch "$DIR/software_render"
        elif [ -f "$DIR/software_render" ]; then sr_from_backup=1; fi
        echo "  ✔ 복원 완료 — $DIR"
        echo "    항목 $(count_items "$DIR")개"
        [ "$keep_sr" = "1" ] && echo "    (software_render 표시 파일은 이 맥의 것을 그대로 두었습니다)"
        if [ "$sr_from_backup" = "1" ]; then
            echo "    (백업에 든 software_render 표시 파일도 옮겼습니다 — 본 창을 GPU 없이 그립니다."
            echo "     이 맥에서 본 창이 GPU 로 잘 나오면 $DIR/software_render 를 지우셔도 됩니다)"
        fi
        # ★ 인텔 맥에 애플 실리콘 맥의 자료를 옮기면 AI 엔진(llm/llama-server)이 arm64 라 띄울 수 없다 — 할 일을 말한다.
        # ★ uname -m 이 아니라 하드웨어로 — Rosetta 로 연 터미널에서는 애플 실리콘 맥도 x86_64 라 답한다('AI 설치' 의 srv_ok 와 같다).
        if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" != "1" ] && [ -f "$DIR/llm/llama-server" ] \
           && ! /usr/bin/file -b "$DIR/llm/llama-server" 2>/dev/null | grep -q "x86_64"; then
            echo ""
            echo "  ⚠ 옮겨 온 AI 엔진은 애플 실리콘 맥용입니다. 이 DMG 의 'AI 설치.command' 를 한 번 더 실행하면"
            echo "    받아 둔 모델은 그대로 두고 엔진만 이 맥(인텔)용으로 바꿉니다."
        fi
    else
        echo "  ✘ 복원에 실패했습니다."
        # ★ 반쯤 복사된 것을 앱이 읽지 않게 휴지통으로 비키고, 휴지통으로 옮겼던 지금 것을 제자리로 되돌린다.
        if [ -n "$TRASHED" ] && [ -d "$TRASHED" ]; then
            mv "$DIR" "$HOME/.Trash/${DATA_NAME}_복원실패_$(date +%Y%m%d_%H%M%S)" 2>/dev/null
            if mv "$TRASHED" "$DIR" 2>/dev/null; then
                echo "    원래 자료를 제자리로 되돌렸습니다(반쯤 복사된 것은 휴지통에 있습니다)."
            else
                echo "    원래 자료는 휴지통에 있습니다: $TRASHED — 그 폴더를 $DIR 로 되돌려 놓으십시오."
            fi
        elif [ "$HAD_DATA" = "0" ]; then
            # ★ 자료가 없던 맥(처음 깐 맥) — 되돌릴 것은 없지만 반쯤 복사된 것을 앱이 읽지 않게 비킨다(검토 r58).
            if mv "$DIR" "$HOME/.Trash/${DATA_NAME}_복원실패_$(date +%Y%m%d_%H%M%S)" 2>/dev/null; then
                echo "    반쯤 복사된 것은 휴지통으로 옮겼습니다 — 이 맥의 자료는 바뀌지 않았습니다."
            fi
        fi
        return 1
    fi
    return 0
}

case "$MODE" in
    1) do_backup ;;
    2) do_restore ;;
    *) echo ""; echo "  그만두었습니다." ;;
esac

echo ""
echo "  창을 닫으셔도 됩니다."
echo ""
