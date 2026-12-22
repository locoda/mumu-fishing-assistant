#!/bin/zsh
# 双击打开 Python 弹窗。Homebrew 的 Python 默认没有 tkinter，macOS 自带的 Tk 8.5
# 在新系统上会画成空白窗口，所以挑第一个带 Tk 8.6 以上的 Python 来开窗口。
ROOT="$(cd "$(dirname "$0")" && pwd)"
for PY in "$ROOT/.venv/bin/python3" \
          "$HOME"/.local/share/uv/python/cpython-3.*/bin/python3(N) \
          /opt/homebrew/bin/python3*(N) /usr/local/bin/python3*(N) \
          /Library/Frameworks/Python.framework/Versions/*/bin/python3(N); do
  if "$PY" -c 'import tkinter, sys; sys.exit(tkinter.TkVersion < 8.6)' 2>/dev/null; then
    exec "$PY" "$ROOT/assistant_window.py"
  fi
done
MESSAGE="没有找到带弹窗库（Tk 8.6+）的 Python。可以在终端运行：brew install python-tk"
echo "$MESSAGE"
# 从塔塔冒险助手 app 打开时没有终端，用对话框提示。
[[ -t 1 ]] || osascript -e "display alert \"$MESSAGE\"" >/dev/null 2>&1
exit 1
