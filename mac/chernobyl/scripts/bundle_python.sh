#!/bin/bash
# Bundle standalone Python 3.14 + packages into the app bundle
# No system Python dependency — fully self-contained
# Usage: bundle_python.sh <APP_BUNDLE_PATH> [arm64|x86_64]
#   ★ 둘째 인자(아키텍처)는 인텔판(build-x86_64.sh → CMake HANISHIKI_PYTHON_ARCH=x86_64)만 넘긴다.
#     비우면 arm64 — 애플 실리콘판은 예전과 한 글자도 다르지 않게 돈다.

set -e

APP_BUNDLE="$1"
if [ -z "$APP_BUNDLE" ]; then
    echo "Usage: $0 <path/to/ABIWA.app>"
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RESOURCES="$APP_BUNDLE/Contents/Resources"
PYTHON_DIR="$RESOURCES/python_env"
MARKER="$PYTHON_DIR/.bundled_ok"

PY_ARCH="${2:-arm64}"

# Standalone Python tarball (auto-downloaded on first build)
TARBALL="$SCRIPT_DIR/python_standalone/cpython-3.14-aarch64-apple-darwin.tar.gz"
DOWNLOAD_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20260320/cpython-3.14.3%2B20260320-aarch64-apple-darwin-install_only.tar.gz"
case "$PY_ARCH" in
    arm64|aarch64) ;;
    x86_64)
        # ★ 인텔판 — 미리 받아 둔 x86_64 tarball(python-build-standalone 3.14.3+20260320, minos 10.15)을 쓴다.
        #   빌드 중에 받지 않는다: 없으면 멈추고 알린다(aarch64 주소로 받아 엉뚱한 아키텍처가 들어가지 않게).
        TARBALL="${HANISHIKI_PYTHON_TARBALL:-$SCRIPT_DIR/../assets-x86_64/python_standalone/cpython-3.14-x86_64-apple-darwin.tar.gz}"
        DOWNLOAD_URL=""
        ;;
    *)
        echo "[bundle_python] 모르는 아키텍처: $PY_ARCH (arm64 · x86_64)"
        exit 1
        ;;
esac

# ★ 인텔판 requirements — cryptography 49 부터 macOS x86_64 wheel 이 없어 인텔판만 48.0.1 로 묶어야 한다.
#   공용 requirements.txt 에 표지(; platform_machine ...) 줄을 넣으면 윈도우 앱의 고정판 읽기(SelfRepair)와
#   애플 실리콘 앱의 꾸러미 목록이 표지 글자까지 판으로 읽어 동작이 바뀐다(검토 A1·A2) — 그래서 공용 파일은 그대로 두고,
#   인텔판 번들에만 고친 사본을 Resources/requirements.txt 로 쓴다. 앱(런타임)도 이 사본의 48.0.1 을 읽는다.
#   CMake 는 인텔판일 때 공용 파일을 Resources 에 덮어 넣지 않는다. 이미 깔린 번들(아래 표지 확인으로 일찍 끝나는 길)에서도
#   사본은 늘 새로 쓴다.
if [ "$PY_ARCH" = "x86_64" ]; then
    REQ_SRC="$(cd "$SCRIPT_DIR/../../.." && pwd)/requirements.txt"
    if [ ! -f "$REQ_SRC" ]; then
        # ★ 인텔판은 고정 없이 깔지 않는다 — 고정이 없으면 cryptography 50(소스 빌드) · macOS 14+ wheel 이 들어온다(검토 A7)
        echo "[bundle_python] ❌ requirements.txt 가 없습니다: $REQ_SRC (인텔판은 고정 설치만 합니다)"
        exit 1
    fi
    INTEL_REQ="$RESOURCES/requirements.txt"
    mkdir -p "$RESOURCES"
    sed -E 's/^cryptography==[^;[:space:]]+/cryptography==48.0.1/' "$REQ_SRC" > "$INTEL_REQ.tmp"
    if ! grep -qx 'cryptography==48.0.1' "$INTEL_REQ.tmp"; then
        rm -f "$INTEL_REQ.tmp"
        echo "[bundle_python] ❌ requirements.txt 에서 'cryptography==<판>' 줄을 찾지 못했습니다 — 인텔판 사본을 못 만듭니다"
        exit 1
    fi
    mv -f "$INTEL_REQ.tmp" "$INTEL_REQ"
    echo "[bundle_python] 인텔판 requirements 사본(cryptography==48.0.1): $INTEL_REQ"
fi

# ★ pip 이 깐 실행 스크립트(yt-dlp · httpx · atproto …)의 첫 줄은 빌드한 맥의 절대 경로(#!/Users/<이름>/…/build/Hanishiki.app/…)다.
#   이름이 ハンイシキ.app 으로 바뀌면 어차피 틀린 자리이고, 공개 DMG 에 빌드한 사람의 홈 경로가 실려 나갔다(검토 r58).
#   pip 이 제 스크립트(pip · pip3)에 쓰는 것과 같은 '옮겨도 되는' 머리로 바꾼다 — sh 는 exec 로, 파이썬은 문자열로 읽는다.
RELOC_L2="'''exec' \"\$(dirname -- \"\$0\")/python3\" \"\$0\" \"\$@\""
RELOC_L3="' '''"
relocate_shebangs() {
    local f first n=0
    for f in "$PYTHON_DIR/bin"/*; do
        { [ -f "$f" ] && [ ! -L "$f" ]; } || continue
        first="$(head -n 1 "$f" 2>/dev/null)"
        case "$first" in
            "#!/"*"/python_env/bin/python"*)
                { printf '%s\n' '#!/bin/sh' "$RELOC_L2" "$RELOC_L3"
                  tail -n +2 "$f"; } > "$f.reloc" && cat "$f.reloc" > "$f"
                rm -f "$f.reloc"; n=$((n + 1)) ;;
        esac
    done
    echo "[bundle_python] 실행 스크립트 머리 ${n}개를 옮겨도 되는 꼴로(빌드 맥 경로 없음)"
}

# Check if already bundled and working
if [ -f "$MARKER" ] && [ "$PY_ARCH" = "x86_64" ] \
   && ! lipo -archs "$PYTHON_DIR/bin/python3" 2>/dev/null | grep -qw x86_64; then
    # ★ 인텔판 번들에 다른 아키텍처의 파이썬이 남아 있으면(폴더를 옮겨 쓴 경우 등) 표지가 있어도 새로 깐다.
    echo "[bundle_python] 번들 파이썬이 x86_64 가 아님 — 다시 깝니다"
    rm -rf "$PYTHON_DIR"
fi
if [ -f "$MARKER" ]; then
    BUNDLED_PY="$PYTHON_DIR/bin/python3"
    if "$BUNDLED_PY" -c "import twikit; import httpx; import atproto; import browser_cookie3; import yt_dlp" 2>/dev/null; then
        echo "[bundle_python] Already bundled and OK, skipping"
        relocate_shebangs
        exit 0
    fi
    echo "[bundle_python] Packages missing, rebuilding..."
    rm -rf "$PYTHON_DIR"
fi

# Download tarball if not cached
if [ ! -f "$TARBALL" ] && [ -z "$DOWNLOAD_URL" ]; then
    echo "[bundle_python] ❌ $PY_ARCH 파이썬 tarball 이 없습니다: $TARBALL"
    echo "   (인텔판은 빌드 중에 받지 않습니다 — assets-x86_64/python_standalone/ 에 미리 두십시오)"
    exit 1
fi
if [ ! -f "$TARBALL" ]; then
    echo "[bundle_python] Downloading standalone Python 3.14..."
    mkdir -p "$(dirname "$TARBALL")"
    curl -L -o "$TARBALL" "$DOWNLOAD_URL"
fi

# Extract standalone Python
echo "[bundle_python] Extracting standalone Python 3.14..."
mkdir -p "$PYTHON_DIR"
# The tarball extracts to a 'python/' directory
tar xzf "$TARBALL" -C "$PYTHON_DIR" --strip-components=1

BUNDLED_PY="$PYTHON_DIR/bin/python3"

# Verify extraction
if [ ! -x "$BUNDLED_PY" ]; then
    echo "[bundle_python] ERROR: Python binary not found after extraction"
    ls -la "$PYTHON_DIR/bin/" 2>/dev/null || echo "(bin dir missing)"
    exit 1
fi

echo "[bundle_python] Python: $("$BUNDLED_PY" --version)"

# Install packages
echo "[bundle_python] Installing twikit, httpx, atproto, browser_cookie3..."
# ★ 버전 고정 — repo 루트의 requirements.txt 사용.
#   예전엔 버전 없이 설치해서 같은 커밋을 나중에 빌드하면 다른 버전이 들어왔고,
#   빌드는 성공하는데 수집만 조용히 깨지는 사고로 이어졌다.
REQ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)/requirements.txt"
if [ -f "$REQ" ]; then
    echo "[bundle_python] requirements.txt 로 고정 설치: $REQ"
    if [ "$PY_ARCH" = "x86_64" ]; then
        # ★ 인텔판 — x86_64 파이썬을 로제타 아래에서 돌려 pip 이 x86_64 wheel 을 고르게 한다.
        #   requirements 는 위에서 만든 인텔판 사본($INTEL_REQ — cryptography 48.0.1)이다.
        #   ★ 그런데 pip 은 wheel 의 macOS 하한을 '빌드하는 맥' 의 판(27)으로 견준다 — 그대로 두면 macosx_14_0_x86_64 같은
        #     wheel 을 골라 Ventura(13) 에서 import 가 'built for macOS 14' 로 죽는다. pip 에는 --target 없이 이 판을 바꾸는
        #     옵션이 없어서, 이 한 번의 pip 실행에서만 platform.mac_ver() 가 13.0 · x86_64 를 돌려주게 한다.
        #     sdist 를 직접 지어야 하는 꾸러미도 13.0 · x86_64 로 짓게 한다(MACOSX_DEPLOYMENT_TARGET · ARCHFLAGS).
        #     그래도 넘는 것은 build-x86_64.sh 의 정적 게이트(arch_gate.sh — minos ≤ 13.0)가 목록을 찍고 빌드를 세운다.
        MACOSX_DEPLOYMENT_TARGET=13.0 ARCHFLAGS="-arch x86_64" \
        arch -x86_64 "$BUNDLED_PY" -c '
import platform, runpy, sys
_mv = platform.mac_ver
platform.mac_ver = lambda *a, **k: ("13.0", _mv()[1], "x86_64")
sys.argv = ["pip"] + sys.argv[1:]
runpy.run_module("pip", run_name="__main__", alter_sys=True)
' install --quiet --no-cache-dir -r "$INTEL_REQ" 2>&1 | tail -5
    else
    "$BUNDLED_PY" -m pip install --quiet --no-cache-dir -r "$REQ" 2>&1 | tail -5
    fi
else
    # ★ 인텔판은 여기 오지 않는다(위에서 이미 멈춘다) — 혹시 오더라도 심 · 고정 없는 pip 을 x86_64 에서 돌리지 않는다(검토 A7)
    if [ "$PY_ARCH" = "x86_64" ]; then
        echo "[bundle_python] ❌ 인텔판은 requirements.txt 없이 깔지 않습니다"
        exit 1
    fi
    echo "[bundle_python] ⚠ requirements.txt 없음 — 버전 미고정으로 설치(재현성 없음)"
    "$BUNDLED_PY" -m pip install --quiet --no-cache-dir twikit httpx atproto openpyxl Pillow browser_cookie3 yt-dlp 2>&1 | tail -5
fi

# Verify
echo "[bundle_python] Verifying..."
"$BUNDLED_PY" -c "
import twikit, httpx, atproto, openpyxl, PIL, bs4
print(f'twikit {twikit.__version__}')
print(f'httpx {httpx.__version__}')
print(f'Pillow {PIL.__version__}')
print(f'openpyxl {openpyxl.__version__}')
print(f'bs4 {bs4.__version__}')
print('atproto OK')
print('All packages verified!')
"

# Clean up to reduce size
echo "[bundle_python] Pre-compiling all .py files (prevent runtime .pyc generation)..."
"$BUNDLED_PY" -m compileall -q "$PYTHON_DIR/lib" 2>/dev/null || true

echo "[bundle_python] Cleaning up..."
find "$PYTHON_DIR" -name "tests" -type d -exec rm -rf {} + 2>/dev/null || true
find "$PYTHON_DIR" -name "test" -type d -exec rm -rf {} + 2>/dev/null || true
# Remove unnecessary large dirs
rm -rf "$PYTHON_DIR/share/man" 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/test" 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/unittest/test" 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/lib2to3" 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/idlelib" 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/tkinter" 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/turtledemo" 2>/dev/null || true
# ensurepip 유지 — pip 복구에 필요
rm -rf "$PYTHON_DIR/lib/python3.14/pydoc_data" 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/distutils" 2>/dev/null || true
rm -rf "$PYTHON_DIR/include" 2>/dev/null || true
rm -rf "$PYTHON_DIR/share" 2>/dev/null || true
# pip은 유지 — 앱 내 모듈 업데이트 기능에 필요
# setuptools는 삭제 가능
rm -rf "$PYTHON_DIR/lib/python3.14/site-packages/setuptools" 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/site-packages/setuptools-"* 2>/dev/null || true
rm -rf "$PYTHON_DIR/lib/python3.14/site-packages/_distutils_hack" 2>/dev/null || true
# .dist-info 유지 — importlib.metadata 로 버전 조회에 필요
# __pycache__ 정리 (이미 .pyc로 컴파일됨, 원본 .py 옆 캐시 불필요)
find "$PYTHON_DIR" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

relocate_shebangs

# Write marker
echo "standalone python 3.14 bundled $(date)" > "$MARKER"

SIZE=$(du -sh "$PYTHON_DIR" | cut -f1)
echo "[bundle_python] Done! Standalone Python 3.14 size: $SIZE"
