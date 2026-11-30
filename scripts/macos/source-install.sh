#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
ACTION="${1:-check}"
VENV="$ROOT/.venv"
APP="${STELLA_SOURCE_APP_DIR:-$HOME/Applications/Stella Source.app}"

fail() { printf '%s\n' "$*" >&2; exit 1; }
valid_python() { [[ -n "$1" ]] && "$1" -c 'import sys; assert sys.version_info[:2] == (3, 12)' 2>/dev/null; }
find_python() {
  local candidate
  # Finder-launched applications do not inherit a user's shell PATH. Include
  # the standard user, Homebrew and python.org locations, validating each one.
  for candidate in "$(command -v python3.12 || true)" "$HOME/.local/bin/python3.12" \
      /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 \
      /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12; do
    if valid_python "$candidate"; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 0
}
PYTHON="${STELLA_PYTHON:-$(find_python)}"
case "$ACTION" in
  check|install|diagnose|client|verify) ;;
  *) fail '使用方式：bash scripts/macos/source-install.sh check|install|diagnose|client|verify' ;;
esac
[[ "$(uname -s)" == Darwin ]] || fail '此流程仅适用于 macOS。'
[[ "$(uname -m)" == arm64 || "$(uname -m)" == x86_64 ]] || fail '需要 Apple 芯片或 Intel Mac。'
MACOS_VERSION="$(sw_vers -productVersion)"
MACOS_MAJOR="${MACOS_VERSION%%.*}"
[[ "$MACOS_MAJOR" =~ ^[0-9]+$ && "$MACOS_MAJOR" -ge 12 ]] || fail '需要 macOS 12 或更新版本。'
printf '源码目录：%s\n应用入口：%s\n' "$ROOT" "$APP"
if valid_python "$PYTHON"; then
  printf 'Python 3.12：%s\n' "$PYTHON"
else
  PYTHON=''
  printf '尚未找到 Python 3.12。\n'
fi
if [[ "$ACTION" == check ]]; then
  xcrun --find swiftc >/dev/null 2>&1 && printf 'Swift 编译工具可用。\n' || printf '尚未找到 Apple 命令行开发工具。\n'
  exit 0
fi
if [[ "$ACTION" == install ]]; then
  [[ -n "$PYTHON" ]] || fail '请先安装适合本机架构的 Python 3.12。'
  if [[ -e "$VENV" || -L "$VENV" ]]; then
    [[ ! -L "$VENV" && -f "$VENV/.stella-source-managed" && -x "$VENV/bin/python" ]] || fail '现有虚拟环境来源不明或不完整，已保留；请先检查。'
  else
    "$PYTHON" -m venv "$VENV"
    : > "$VENV/.stella-source-managed"
  fi
  "$VENV/bin/python" -c 'import sys; assert sys.version_info[:2] == (3, 12)' || fail '现有虚拟环境不是 Python 3.12。'
  PIP_CACHE_ARGS=(--no-cache-dir)
  if [[ -n "${STELLA_SOURCE_PIP_CACHE:-}" ]]; then
    mkdir -p "$STELLA_SOURCE_PIP_CACHE"
    PIP_CACHE_ARGS=(--cache-dir "$STELLA_SOURCE_PIP_CACHE")
  fi
  # Prefer compatible wheels to avoid expensive source builds on Intel Macs.
  # An update lock still requires the exact already-installed package versions.
  PIP_INSTALL_ARGS=(install --prefer-binary "${PIP_CACHE_ARGS[@]}" -r "$ROOT/scripts/macos/requirements-source.txt")
  if [[ -n "${STELLA_SOURCE_PIP_LOCK:-}" ]]; then
    [[ -f "$STELLA_SOURCE_PIP_LOCK" && ! -L "$STELLA_SOURCE_PIP_LOCK" ]] || fail '依赖版本记录无效，未继续安装。'
    PIP_INSTALL_ARGS+=(-r "$STELLA_SOURCE_PIP_LOCK")
  fi
  # Large wheels can stall mid-download. Reuse completed cached downloads and
  # retry only recognizable network errors, never dependency conflicts.
  export PIP_DEFAULT_TIMEOUT="${PIP_DEFAULT_TIMEOUT:-120}"
  PIP_ATTEMPT=1
  while :; do
    PIP_LOG="$(mktemp "${TMPDIR:-/tmp}/stella-pip.XXXXXXXX")"
    if "$VENV/bin/python" -m pip "${PIP_INSTALL_ARGS[@]}" 2>&1 | tee "$PIP_LOG"; then
      rm -f "$PIP_LOG"
      break
    fi
    if [[ "$PIP_ATTEMPT" -ge 3 ]] || ! grep -Eiq 'ReadTimeoutError|ConnectTimeout|ConnectionError|connection (reset|aborted|refused)|IncompleteRead|RemoteDisconnected|ChunkedEncodingError|Temporary failure|SSLEOFError' "$PIP_LOG"; then
      rm -f "$PIP_LOG"
      fail '依赖安装未完成；请查看上方错误或本地更新日志。'
    fi
    rm -f "$PIP_LOG"
    printf '依赖下载中断，正在重试（%s/3）；已完成的下载会继续复用。\n' "$((PIP_ATTEMPT + 1))" >&2
    PIP_ATTEMPT=$((PIP_ATTEMPT + 1))
    sleep 2
  done
  "$VENV/bin/python" -m pip check
  # Let Playwright register this environment in its shared-cache registry. If
  # cache cleanup fails, accept it only after testing both required browsers.
  if ! "$VENV/bin/python" -m playwright install chromium; then
    printf 'Playwright 安装或缓存清理失败；正在检查当前版本浏览器是否可用。\n' >&2
    if "$VENV/bin/python" "$ROOT/scripts/macos/check_source_chromium.py"; then
      printf '浏览器已可用；已保留共享缓存，安装继续。\n' >&2
    else
      fail 'Chromium 未通过验证；请检查网络、缓存权限及锁文件后重跑 install。'
    fi
  fi
  exit 0
fi
[[ -x "$VENV/bin/python" ]] || fail '请先执行 install。'
if [[ "$ACTION" == diagnose ]]; then
  "$VENV/bin/python" -m pip check
  "$VENV/bin/python" -c 'import fastapi,uvicorn,fitz,docx,openpyxl,playwright'
  exit 0
fi
if [[ "$ACTION" == verify ]]; then
  exec "$VENV/bin/python" "$ROOT/scripts/macos/source-verify.py" "$APP" "$ROOT"
fi
[[ ! -e "$APP" && ! -L "$APP" ]] || fail '目标应用已存在，未覆盖；请使用更新流程或检查该应用。'
xcrun --find swiftc >/dev/null 2>&1 || fail '请先安装 Apple 命令行开发工具。'
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/stella-source-build.XXXXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
BUNDLE="$STAGE/Stella Source.app"
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources" "$STAGE/AppIcon.iconset"
cp "$ROOT/native-shell/Info.plist" "$BUNDLE/Contents/Info.plist"
"$VENV/bin/python" - "$BUNDLE/Contents/Info.plist" "$ROOT" <<'PY'
import plistlib, sys
from pathlib import Path
path = Path(sys.argv[1])
info = plistlib.loads(path.read_bytes())
info.update(CFBundleIdentifier='com.stella.source.native', CFBundleName='Stella Source',
            CFBundleDisplayName='Stella Source', LegalKBFrontendPath=str(Path(sys.argv[2])/'frontend'),
            StellaSourceRoot=sys.argv[2], StellaManagedSourceUpdate=True, LSMinimumSystemVersion='12.0')
path.write_bytes(plistlib.dumps(info))
PY
ARCH="$(uname -m)"
xcrun swiftc -O -whole-module-optimization -D STELLA_SOURCE -target "$ARCH-apple-macosx12.0" \
  -framework Cocoa -framework WebKit -framework LocalAuthentication -framework EventKit -framework UserNotifications \
  "$ROOT/native-shell/Sources/main.swift" "$ROOT/native-shell/Sources/SourceDistribution.swift" \
  "$ROOT/native-shell/Sources/SourceApplicationUpdates.swift" -o "$BUNDLE/Contents/MacOS/Stella"
xcrun swiftc -O -target "$ARCH-apple-macosx12.0" -framework EventKit "$ROOT/backend/calendar_bridge.swift" -o "$BUNDLE/Contents/MacOS/APEXCalendarBridge"
xcrun swiftc -O -target "$ARCH-apple-macosx12.0" -framework Contacts "$ROOT/backend/contacts_bridge.swift" -o "$BUNDLE/Contents/MacOS/APEXContactsBridge"
xcrun swiftc -O -target "$ARCH-apple-macosx12.0" -framework Cocoa -framework Vision "$ROOT/backend/court_directory_vision_ocr.swift" -o "$BUNDLE/Contents/MacOS/APEXVisionOCR"
xcrun swiftc -O -target "$ARCH-apple-macosx12.0" -framework Cocoa "$ROOT/native-shell/Sources/SourceUpdateProgress.swift" "$ROOT/native-shell/Sources/SourceUpdateHelper.swift" -o "$BUNDLE/Contents/MacOS/SourceUpdateHelper"
cp "$ROOT/native-shell/StellaIcon.png" "$BUNDLE/Contents/Resources/StellaBrand.png"
xcrun swiftc "$ROOT/native-shell/create_stella_icon.swift" -o "$STAGE/create-stella-icon"
"$STAGE/create-stella-icon" "$ROOT/native-shell/StellaIcon.png" "$STAGE/icon.png"
for spec in '16 16x16' '32 16x16@2x' '32 32x32' '64 32x32@2x' '128 128x128' '256 128x128@2x' '256 256x256' '512 256x256@2x' '512 512x512'; do
  set -- $spec
  sips -z "$1" "$1" "$STAGE/icon.png" --out "$STAGE/AppIcon.iconset/icon_$2.png" >/dev/null
done
cp "$STAGE/icon.png" "$STAGE/AppIcon.iconset/icon_512x512@2x.png"
iconutil -c icns "$STAGE/AppIcon.iconset" -o "$BUNDLE/Contents/Resources/AppIcon.icns"
codesign --force --deep --sign - "$BUNDLE"
mkdir -p "$(dirname "$APP")"
[[ ! -e "$APP" && ! -L "$APP" ]] || fail '目标应用在构建期间出现，未覆盖。'
mv "$BUNDLE" "$APP"
printf '源码客户端已创建：%s\n' "$APP"
