#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
ACTION="${1:-check}"
VENV="$ROOT/.venv"
PYTHON_CHECK="$ROOT/scripts/python_dependency_locks.py"
APP="${STELLA_SOURCE_APP_DIR:-$HOME/Applications/Stella Source.app}"
# Use the same interpreter environment as the updater, including when run
# from a shell with another project's virtual environment activated.
unset PYTHONHOME PYTHONPATH __PYVENV_LAUNCHER__ VIRTUAL_ENV

fail() { printf '%s\n' "$*" >&2; exit 1; }
checked_python() {
  local executable
  [[ -n "$1" ]] && executable="$("$1" -I -B "$PYTHON_CHECK" --check-python)" \
    && [[ -f "$executable" && -x "$executable" ]] && printf '%s\n' "$executable"
}
find_python() {
  local candidate
  if [[ -n "${STELLA_PYTHON:-}" ]]; then
    checked_python "$STELLA_PYTHON"
    return
  fi
  # Finder-launched applications do not inherit a user's shell PATH. Include
  # the standard user, Homebrew and python.org locations, validating each one.
  for candidate in "$(command -v python3.12 || true)" "$HOME/.local/bin/python3.12" \
      "$HOME/.local/stella-python312/bin/python3.12" \
      /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 \
      /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12; do
    if checked_python "$candidate" 2>/dev/null; then return 0; fi
  done
  return 1
}
check_venv() {
  local executable
  # Python 3.12 needs site initialization to detect the virtual environment.
  # Keep the venv executable path even if it is a symlink to the base Python.
  [[ ! -L "$VENV" && -x "$VENV/bin/python" ]] \
    && executable="$("$VENV/bin/python" -I -B "$PYTHON_CHECK" --check-venv)" \
    && [[ "$executable" == "$VENV/bin/python" ]] \
    || fail '当前源码的 .venv 未通过 64 位 CPython 3.12 虚拟环境检查。请保留原目录，在新的源码目录中重新安装。'
}
case "$ACTION" in
  quick)
    [[ ! -e "$APP" && ! -L "$APP" ]] || fail '已有应用，请从原入口检查更新。'
    xcrun --find swiftc >/dev/null 2>&1 || fail '请先安装 Apple 命令行开发工具。'
    git --version >/dev/null 2>&1 || fail '请先安装 Git。'
    [[ "$(sysctl -in sysctl.proc_translated 2>/dev/null || true)" != 1 ]] || fail '请在 Apple 芯片原生终端运行。'
    [[ -w "$ROOT" ]] || fail '当前源码目录不可写。'
    export STELLA_DOWNLOAD_REGION="${STELLA_DOWNLOAD_REGION:-cn}"
    started=$SECONDS
    for phase in check install diagnose client verify; do
      if [[ "$phase" == client ]]; then
        # Keep the final entry absent until the disposable-profile checks
        # pass. Failed attempts can reuse the managed environment on retry.
        parent="$(dirname "$APP")"
        mkdir -p "$parent"
        stage="$(mktemp -d "$parent/.stella-first.XXXXXXXX")"
        trap 'rm -rf "$stage"' EXIT
        export STELLA_SOURCE_APP_DIR="$stage/Stella Source.app"
      fi
      phase_start=$SECONDS
      echo "正在执行 $phase"
      bash "$0" "$phase"
      echo "$phase 完成，用时 $((SECONDS-phase_start)) 秒。"
    done
    "$VENV/bin/python" -I -B -S - "$STELLA_SOURCE_APP_DIR" "$APP" <<'PY'
import ctypes, errno, os, sys
candidate, destination = map(os.fsencode, sys.argv[1:])
if os.path.islink(candidate) or not os.path.isdir(candidate):
    raise SystemExit('待安装的应用已发生变化，请重试。')
# Darwin RENAME_EXCL protects even an empty directory created during verify.
# Plain mv could silently nest the app inside that directory.
rename = ctypes.CDLL(None, use_errno=True).renamex_np
if rename(candidate, destination, 0x4) != 0:
    if ctypes.get_errno() == errno.EEXIST:
        raise SystemExit('已保留同时出现的应用，请从原入口检查更新。')
    raise SystemExit('未能将应用放入目标文件夹，请检查可用空间和写入权限后重试。')
PY
    printf '已安装到：%s\n' "$APP"
    echo "空白资料验证完成，共 $((SECONDS-started)) 秒。请从实际入口打开并检查更新。"
    exit 0 ;;
  check|install|diagnose|client|verify) ;;
  *) fail '使用方式：bash scripts/macos/source-install.sh quick|check|install|diagnose|client|verify' ;;
esac
[[ "$(uname -s)" == Darwin ]] || fail '此流程仅适用于 macOS。'
[[ "$(uname -m)" == arm64 || "$(uname -m)" == x86_64 ]] || fail '需要 Apple 芯片或 Intel Mac。'
MACOS_VERSION="$(sw_vers -productVersion)"
MACOS_MAJOR="${MACOS_VERSION%%.*}"
[[ "$MACOS_MAJOR" =~ ^[0-9]+$ && "$MACOS_MAJOR" -ge 12 ]] || fail '需要 macOS 12 或更新版本。'
printf '源码目录：%s\n应用入口：%s\n' "$ROOT" "$APP"
if [[ "$ACTION" == check || "$ACTION" == install ]]; then
  PYTHON="$(find_python)" || fail '尚未找到 Python 3.12。请安装适合本机架构的 64 位 CPython 3.12，或用 STELLA_PYTHON 指定其路径。'
  printf 'Python 3.12：%s\n' "$PYTHON"
fi
if [[ -e "$VENV" || -L "$VENV" ]]; then
  if [[ "$ACTION" == install ]]; then
    [[ ! -L "$VENV" && -f "$VENV/.stella-source-managed" && ! -L "$VENV/.stella-source-managed" ]] \
      || fail '现有虚拟环境来源不明或不完整，已保留；请先检查。'
  fi
  check_venv
elif [[ "$ACTION" != check && "$ACTION" != install ]]; then
  fail '请先执行 install。'
fi
if [[ "$ACTION" == install ]]; then
  # Reject source archives before creating an environment or installing packages.
  "$PYTHON" -I -B -S - "$ROOT" "$APP" <<'PY'
import subprocess, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
from scripts.macos.source_check import checkout, CheckoutProblem
try:
    git, revision, _ = checkout(root, recover=False)
    if (root / '.git').is_file():
        from scripts.macos.source_candidate import isolate_staged_checkout
        isolate_staged_checkout(root, Path(sys.argv[2]), git, revision)
except CheckoutProblem as exc:
    raise SystemExit('无法安装可更新的源码版：' + str(exc))
except (OSError, subprocess.SubprocessError):
    raise SystemExit('无法独立保存候选源码的 Git 记录，未切换应用。')
print('已核实本地 Git 提交：' + revision)
PY
fi
if [[ "$ACTION" == install && ! -e "$VENV" ]]; then
  "$PYTHON" -I -B -m venv "$VENV"
  check_venv
  if [[ -n "${STELLA_SOURCE_PIP_LOCK:-}" ]]; then
    : > "$VENV/.stella-source-managed"
  else
    printf '%s\n' fresh-lock-v1 > "$VENV/.stella-source-managed"
  fi
fi
if [[ "$ACTION" == check ]]; then
  if (( MACOS_MAJOR < 14 )); then
    printf '当前系统的 Playwright 版本缺少浏览器下载地址。请先确认原有浏览器可通过检查，保留现有应用和资料。\n' >&2
  fi
  xcrun --find swiftc >/dev/null 2>&1 && printf 'Swift 编译工具可用。\n' || printf '尚未找到 Apple 命令行开发工具。\n'
  exit 0
fi
if [[ "$ACTION" == install ]]; then
  PIP_HELPER_ARGS=(--python "$VENV/bin/python")
  # Prefer compatible wheels to avoid expensive source builds on Intel Macs.
  # An update lock still requires the exact already-installed package versions.
  PIP_INSTALL_ARGS=(--prefer-binary -r "$ROOT/scripts/macos/requirements-source.txt")
  if [[ -n "${STELLA_SOURCE_PIP_LOCK:-}" ]]; then
    [[ -f "$STELLA_SOURCE_PIP_LOCK" && ! -L "$STELLA_SOURCE_PIP_LOCK" ]] || fail '依赖版本记录无效，未继续安装。'
    PIP_INSTALL_ARGS+=(-r "$STELLA_SOURCE_PIP_LOCK")
  elif [[ "$(< "$VENV/.stella-source-managed")" == fresh-lock-v1 ]]; then
    SOURCE_LOCK="$("$VENV/bin/python" "$ROOT/scripts/python_dependency_locks.py")" || fail '本机依赖锁不可用，未继续安装。'
    PIP_HELPER_ARGS+=(--prepare-resume)
    PIP_INSTALL_ARGS=(--require-hashes --only-binary=:all: --no-binary=jieba -r "$SOURCE_LOCK")
  fi
  "$PYTHON" "$ROOT/scripts/source_pip_install.py" "${PIP_HELPER_ARGS[@]}" -- "${PIP_INSTALL_ARGS[@]}" \
    || fail '依赖安装未完成；请查看上方错误或本地更新日志。'
  "$VENV/bin/python" -m pip check
  # Let Playwright register this environment in its shared-cache registry. If
  # cache cleanup fails, accept it only after testing both required browsers.
  browser_args=(-m playwright install chromium)
  if [[ "${STELLA_DOWNLOAD_REGION:-}" == cn ]]; then
    browser_args=(-I -B "$ROOT/scripts/source_browser_install.py")
    printf 'cn\n' > "$VENV/.stella-download-region"
  fi
  if ! "$VENV/bin/python" "${browser_args[@]}"; then
    printf 'Playwright 安装或缓存清理失败；正在检查当前版本浏览器是否可用。\n' >&2
    if "$VENV/bin/python" "$ROOT/scripts/macos/check_source_chromium.py"; then
      printf '浏览器已可用；已保留共享缓存，安装继续。\n' >&2
    else
      fail 'Chromium 未通过验证；请检查网络、缓存权限及锁文件后重跑 install。'
    fi
  elif [[ "${STELLA_DOWNLOAD_REGION:-}" == cn ]]; then
    "$VENV/bin/python" "$ROOT/scripts/macos/check_source_chromium.py" || fail '浏览器未通过运行检查。'
  fi
  exit 0
fi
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
cp "$ROOT/scripts/macos/source_check.py" "$BUNDLE/Contents/Resources/source_check.py"
cp "$ROOT/native-shell/Info.plist" "$BUNDLE/Contents/Info.plist"
"$VENV/bin/python" -I -B -S - "$BUNDLE/Contents/Info.plist" "$ROOT" <<'PY'
import hashlib, plistlib, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[2]) / 'scripts/macos'))
from source_check import checkout, CheckoutProblem, git_environment
try:
    git, revision, _ = checkout(sys.argv[2], recover=False)
except CheckoutProblem as exc:
    raise SystemExit('不能创建受管源码客户端：' + str(exc))
marker = Path(sys.argv[2]) / '.venv/.stella-source-managed'
if not marker.is_file() or marker.is_symlink() or marker.parent.is_symlink():
    raise SystemExit('依赖环境没有有效的受管标记。请保留现状，在新的完整克隆中用 install 准备环境。')
path = Path(sys.argv[1])
from source_repair import CATALOG, write_catalog
catalog = path.parent / 'Resources' / CATALOG
write_catalog(catalog, sys.argv[2], git, [revision], env=git_environment())
info = plistlib.loads(path.read_bytes())
info.update(CFBundleIdentifier='com.stella.source.native', CFBundleName='Stella Source',
            CFBundleDisplayName='Stella Source', LegalKBFrontendPath=str(Path(sys.argv[2])/'frontend'),
            StellaSourceRoot=sys.argv[2], StellaManagedSourceUpdate=True,
            StellaSourceRevision=revision, StellaSourceCatalogDigest=hashlib.sha256(catalog.read_bytes()).hexdigest(),
            LSMinimumSystemVersion='12.0')
path.write_bytes(plistlib.dumps(info))
PY
cp "$ROOT/scripts/macos/source_repair.py" "$BUNDLE/Contents/Resources/source_repair.py"
cp "$ROOT/scripts/source_routes.py" "$BUNDLE/Contents/Resources/"
if [[ -f "$ROOT/scripts/source-release.pub" ]]; then
  cp "$ROOT/scripts/source-release.pub" "$BUNDLE/Contents/Resources/"
fi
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
"$VENV/bin/python" -I -B -S - "$BUNDLE/Contents/Info.plist" "$ROOT" <<'PY'
import plistlib, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[2]) / 'scripts/macos'))
from source_check import checkout, CheckoutProblem, components_match
app = Path(sys.argv[1]).parents[1]
try:
    _, revision, _ = checkout(sys.argv[2], recover=False)
except CheckoutProblem as exc:
    raise SystemExit('构建期间源码检查失败：' + str(exc))
if not components_match(app, Path(sys.argv[2]), plistlib.loads(Path(sys.argv[1]).read_bytes()), revision):
    raise SystemExit('构建期间源码版本或更新组件发生变化，已停止安装。')
PY
mkdir -p "$(dirname "$APP")"
[[ ! -e "$APP" && ! -L "$APP" ]] || fail '目标应用在构建期间出现，未覆盖。'
mv "$BUNDLE" "$APP"
printf '源码客户端已创建：%s\n' "$APP"
