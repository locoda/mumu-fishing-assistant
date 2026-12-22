#!/bin/zsh
# 生成「塔塔冒险助手.app」放进个人的「应用程序」文件夹；打开它就是 Python 弹窗，不经过终端。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Applications/塔塔冒险助手.app"
mkdir -p "$APP/Contents/MacOS"
cat > "$APP/Contents/MacOS/launch" <<EOF
#!/bin/zsh
exec ${(q)ROOT}/start-window.command
EOF
chmod +x "$APP/Contents/MacOS/launch"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>launch</string>
<key>CFBundleIdentifier</key><string>local.tata.adventure-assistant</string>
<key>CFBundleName</key><string>塔塔冒险助手</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF
echo "好了：用 Spotlight（⌘ 空格）搜「塔塔」就能打开。"
