#!/bin/bash
# A source-only Finder entry. Deliver with independently authenticated helpers.
set -u
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
unset PYTHONHOME PYTHONPATH __PYVENV_LAUNCHER__ VIRTUAL_ENV
if [[ "$(sysctl -in sysctl.proc_translated 2>/dev/null)" == 1 && "$#" == 0 ]]; then
  exec arch -arm64 /bin/bash "$0" native
fi
cd -P "$(dirname "$0")" || exit 1

ask() {
  printf '\n%s\n' "$1"
  # Leave Apple's own installer in front until the user returns.
  answer="$(osascript - "$1" "$2" "${3:-}" "${4:-}" 2>/dev/null <<'APPLESCRIPT'
on run args
  if (item 4 of args) is not "waiting" then activate
  set actionName to item 2 of args
  set choices to {"取消", actionName}
  if (item 3 of args) is not "" then set choices to {"取消", item 3 of args, actionName}
  return button returned of (display dialog (item 1 of args) with title "安装 Stella" buttons choices default button actionName cancel button "取消")
end run
APPLESCRIPT
)"
}
stop() {
  printf '\n%s\n' "$1"
  osascript - "$1" >/dev/null 2>&1 <<'APPLESCRIPT'
on run args
  activate
  display dialog (item 1 of args) with title "安装 Stella" buttons {"知道了"} default button 1
end run
APPLESCRIPT
  exit 1
}
if [[ -x /usr/bin/lockf && "${1:-}" != locked ]]; then
  /usr/bin/lockf -s -t 0 "${TMPDIR:-/tmp}/stella-first-$(id -u).lock" /bin/bash "$PWD/$(basename "$0")" locked
  rc=$?
  if [[ "$rc" == 75 ]]; then
    stop '安装窗口已打开。请返回原来的窗口，按提示继续。'
  fi
  exit "$rc"
fi
echo "安装 Stella    无需输入命令。请跟随提示操作，并保留这个窗口。"
for app in "$HOME/Applications/Stella Source.app" "/Applications/Stella Source.app"; do
  if [[ -e "$app" || -L "$app" ]]; then
    ask '已经有同名应用。请从原来的 Stella 打开，在菜单里点“检查更新”。原应用和资料都会保留。' '在访达中显示' && open -R "$app"
    exit 0
  fi
done
profile="$HOME/Library/Application Support/StellaSource"
if [[ -e "$profile" || -L "$profile" ]]; then
  stop '发现以前的 Stella 资料，已停止新装。请从原来的图标打开并检查更新。若找不到原应用，请联系维护者恢复入口，保留原资料。'
fi
for part in scripts/macos/source_welcome.py scripts/source_routes.py scripts/source-release.pub scripts/python_dependency_locks.py; do
  [[ -f "$part" && ! -L "$part" ]] || stop '安装文件不完整。请双击下载的压缩包解压，再从解压后的文件夹打开“安装 Stella”。'
done
open_updates() {
  local pane=com.apple.Software-Update-Settings.extension
  if (( major < 13 )); then pane=com.apple.preferences.softwareupdate; fi
  open "x-apple.systempreferences:$pane" 2>/dev/null ||
    stop '未能打开“软件更新”。请点屏幕左上角的苹果菜单，在系统设置或系统偏好设置中搜索“软件更新”。更新后再双击“安装 Stella”。'
}
has_cached_browsers() {
  # Playwright 1.64.0. A hint only, never run cache contents here or skip the
  # actual check_source_chromium.py checks in the verified checkout.
  local cache="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/Library/Caches/ms-playwright}" arch full shell
  case "$(uname -m)" in
    arm64) (( minor >= 5 )) || return 1; arch=arm64 ;; # bundled Node requires 13.5
    x86_64) arch=x64 ;;
    *) return 1 ;;
  esac
  full="$cache/chromium-1248/chrome-mac-$arch/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
  shell="$cache/chromium_headless_shell-1248/chrome-headless-shell-mac-$arch/chrome-headless-shell"
  [[ "$cache" == /* && -f "$full" && -x "$full" && -f "$shell" && -x "$shell" ]]
}
while true; do
  version="$(sw_vers -productVersion)"
  [[ "$version" =~ ^([0-9]+)\.([0-9]+)(\.[0-9]+)*$ ]] || stop '暂时无法确认系统版本。请重新打开“安装 Stella”。'
  major="${BASH_REMATCH[1]}"
  minor="${BASH_REMATCH[2]}"
  (( major >= 14 )) && break
  if (( major == 13 )) && has_cached_browsers; then
    ask "当前系统为 macOS $version。所需浏览器支持 macOS 14 或更高版本。建议先备份并更新系统，再双击“安装 Stella”。本机发现已有浏览器组件，也可以尝试安装，组件未通过检查时会停止。" '打开软件更新' '尝试已有组件' || exit 0
    [[ "$answer" == 尝试已有组件 ]] && break
  else
    ask "当前系统为 macOS $version，无法下载 Stella 所需的浏览器。请先备份并更新到 macOS 14 或更高版本，重启后再双击“安装 Stella”。如果没有可用的升级，请取消安装并保留原来的应用和资料。" '打开软件更新' '重新检查' || exit 0
    [[ "$answer" == 重新检查 ]] && continue
  fi
  [[ "$answer" == 打开软件更新 ]] && open_updates
  exit 0
done
ask '将从国内下载并安装 Stella。若缺少 Apple 开发工具或 Python，稍后会请你点按钮确认。看到安装完成前，请保留这个窗口。' '开始安装' || exit 0
work="$(mktemp -d "${TMPDIR:-/tmp}/stella-entry.XXXXXXXX")" || stop '无法准备临时文件。请检查磁盘空间后重试。'
trap 'rm -f "$work/refs" "$work/Python.pkg"; rmdir "$work" 2>/dev/null' EXIT

# A negative hint before asking for tools. Never authorizes execution.
echo '正在确认国内下载服务。'
attempt=0
while true; do
  if curl -q -fsS --max-time 15 --max-filesize 65536 -H 'Cache-Control: no-cache' \
     'https://gitee.com/liuzongjin/stella-releases.git/info/refs?service=git-upload-pack' -o "$work/refs" 2>/dev/null; then
    if LC_ALL=C grep -aEq '0{40} capabilities\^\{\}' "$work/refs"; then
      stop '国内下载服务还没有提供可安装的版本。请等待官网更新，当前无需安装其他工具。'
    fi
    LC_ALL=C grep -aEq ' refs/heads/stella-releases([[:space:][:cntrl:]]|$)|version 2' "$work/refs" && break
  fi
  if (( attempt < 3 )); then
    attempt=$((attempt + 1))
    echo '暂时无法连接，正在自动重试，请保留安装窗口。'
    sleep $((2 * attempt))
    continue
  fi
  ask '暂时无法确认可安装的版本。请检查网络，稍后再试。' '重试' || exit 0
  attempt=0
done
tools_ready() {
  xcode-select -p >/dev/null 2>&1 && xcrun --find swiftc >/dev/null 2>&1 && xcrun --find git >/dev/null 2>&1
}
if ! tools_ready; then
  ask '这台 Mac 需要 Apple 开发工具。请在系统窗口点“安装”，跟随提示完成后返回这里，点“重新检查”。' '安装工具' || exit 0
  if xcode-select --install >/dev/null 2>&1; then
    notice='请等 Apple 工具安装完成后再点“重新检查”。如果没有出现安装窗口，请点“打开软件更新”。'
    focus=waiting
  else
    notice='系统没有新开安装窗口。若已在安装，请等待完成。否则请点“打开软件更新”，检查 Apple 开发工具更新。'
    focus=''
  fi
  until tools_ready; do
    ask "$notice" '重新检查' '打开软件更新' "$focus" || exit 0
    focus=''
    case "$answer" in
      打开软件更新) open_updates; focus=waiting ;;
      重新检查) ;;
      *) exit 0 ;;
    esac
    notice='还没有检测到可用的 Apple 开发工具。请等安装完成再点“重新检查”。如果取消了系统安装，请关闭此窗口并再次双击“安装 Stella”。'
  done
fi

find_python() {
  for candidate in "$HOME/.local/bin/python3.12" "$HOME/.local/stella-python312/bin/python3.12" \
      /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12 \
      /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12; do
    if [[ -x "$candidate" ]] && "$candidate" -I -B -S scripts/python_dependency_locks.py --check-python >/dev/null 2>&1 &&
       [[ "$("$candidate" -I -B -S -c 'import platform; print(platform.machine())')" == "$(uname -m)" ]]; then
      python="$candidate"
      return 0
    fi
  done
  return 1
}
matches_python_package() {
  [[ -f "$1" && ! -L "$1" && "$(shasum -a 256 "$1" 2>/dev/null | cut -d' ' -f1)" == 8373e58da4ea146b3eb1c1f9834f19a319440b6b679b06050b1f9ee3237aa8e4 ]]
}
python_package() {
  local pkg="$work/Python.pkg" url
  for url in https://mirrors.tuna.tsinghua.edu.cn/python https://mirrors.huaweicloud.com/python https://www.python.org/ftp/python; do
    echo '正在下载运行工具，连接过慢会自动切换线路。'
    curl -q -fL --proto '=https' --retry 2 --retry-delay 3 --retry-connrefused --retry-max-time 160 \
      --connect-timeout 8 --max-time 150 --speed-limit 65536 --speed-time 15 \
      --max-filesize 45720356 --progress-bar "$url/3.12.10/python-3.12.10-macos11.pkg" -o "$pkg" || continue
    matches_python_package "$pkg" || continue
    pkgutil --check-signature "$pkg" 2>/dev/null | grep -Fq 'Developer ID Installer: Python Software Foundation (BMM5U3QVKW)' &&
      spctl --assess --type install "$pkg" >/dev/null 2>&1 && return 0
  done
  return 1
}
if ! find_python; then
  ask '需要安装 Python 3.12 才能运行 Stella。将下载官方文件并核对签名，再由系统请你确认安装。' '下载运行工具' || exit 0
  until python_package; do
    ask '下载中断或系统未能核实安装文件。请检查网络和系统时间，不要关闭系统安全保护。' '重新下载' || exit 0
  done
  answer='打开安装器'
  while true; do
    notice='还没有检测到 Python 3.12。请等安装成功后再点“重新检查”。如果关掉了系统窗口，可再次打开安装器。'
    focus=''
    if [[ "$answer" == 打开安装器 ]]; then
      if open "$work/Python.pkg"; then
        notice='请在系统安装窗口点“继续”，按提示完成安装。看到安装成功后再回到这里点“重新检查”。'
        focus=waiting
      else
        notice='未能打开系统安装窗口。请再次点“打开安装器”。如果电脑限制安装，请取消并联系管理员。'
      fi
    fi
    ask "$notice" '重新检查' '打开安装器' "$focus" || exit 0
    [[ "$answer" == 重新检查 || "$answer" == 打开安装器 ]] || exit 0
    find_python && break
    if [[ "$answer" == 打开安装器 ]] && ! matches_python_package "$work/Python.pkg"; then
      stop '安装文件已被移动或更改。请重新双击“安装 Stella”，获取完整的安装文件。'
    fi
  done
fi
"$python" -I -B -S scripts/macos/source_welcome.py
