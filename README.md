# MuMu Fishing Assistant

一个面向 macOS + MuMu 安卓模拟器的本地钓鱼小游戏识别助手。它通过 scrcpy 视频流逐帧识别进度条、黄色区间和红色浮标，并在浮标接近或进入目标区时发送触摸操作。识别在本机完成，不需要大模型、云服务或录屏软件。

> 当前项目针对这款钓鱼界面做了颜色和区域标定。它不是通用的安卓 UI 自动化框架；换游戏、换界面或改分辨率时需要重新校准。

## 功能

- MuMu Player Pro 自动读取运行实例的 ADB 端口；旧版 MuMu 兼容常见端口；也可以手动指定 ADB。
- scrcpy H.264 视频流，最高 60 FPS。
- NumPy 颜色阈值识别深蓝色轨道、黄色目标区和红色浮标。
- 按最近浮标轨迹预测进入黄色区的时间；短暂漏检时保留轨迹。
- 悬浮窗主界面可开启“使用鱼饵”；识别袋子图标后打开确认框，再识别绿色“打窝”按钮确认。
- 识别到游戏主页（底部五个标签栏）时，不再对着弹珠台 PUSH 乱点：在弹珠台页找到右侧的钓鱼活动图标并点进去；在其他标签就先点底部的「弹珠台」。可用 `--no-auto-enter` 关闭。
- 可设本轮钓竿预算和倍率（悬浮窗上直接选倍率、填预算；命令行用 `--rod-budget` / `--rod-multiplier`）：固定倍率时钓竿次数 = 预算 ÷ 倍率；选「自动」则每竿前挑不超过剩余预算的最大倍率（例如 37 → ×20、×10、×5、×2）。用完预算就停。不填预算就和以前一样，按游戏当前倍率钓一小时。
- 可设幸运值下限（齿轮设置「幸运值低于几就停」，0 = 不管）：在待抛竿画面每 10 秒读一次左下角幸运草上的数字（用 macOS 自带的文字识别，经悬浮窗程序读取），连续两次低于设定值就停；幸运草读到过之后又连续约 1 分钟不见了，也当作幸运值结束而停止。
- 浮标在目标区或预计即将入区时，点击冷却默认为 0.3 秒；无浮标时每次按 0.8–1.2 秒随机间隔兜底。
- macOS 置顶悬浮窗，可一键启停并查看运行状态。
- 点击坐标在按钮中心附近随机偏移（默认每轴 ±20 px），按住时长随机 50–120 ms；触摸通过后台线程发送，视频识别不会等待按住结束。

## 环境要求

- macOS（Apple Silicon 或 Intel）
- MuMu Player Pro 或旧版 MuMu，且安卓实例已启动
- Python 3.10 或更新版本
- Xcode Command Line Tools（用于本机编译悬浮窗）
- 网络连接（首次安装 Python 依赖时使用）

安装 Command Line Tools：

```bash
xcode-select --install
```

Python 可从 [python.org](https://www.python.org/downloads/macos/) 安装。安装后确认 `python3 --version` 显示 3.10 或更新版本。

## 安装和启动

1. 克隆项目并进入目录：

   ```bash
   git clone https://github.com/biabiu/mumu-fishing-assistant.git
   cd mumu-fishing-assistant
   ```

2. 运行安装器：

   ```bash
   ./install.command
   ```

   安装器会创建本地 `.venv`、安装 Python 依赖，并编译 `dist/MuMu钓鱼助手.app`。它也会在桌面创建一个指向该应用的快捷方式。

3. 启动 MuMu 安卓实例，并打开游戏的钓鱼界面。

4. 运行一次 `./install-shortcut.command`，之后用 Spotlight 搜 **塔塔冒险助手** 就能打开 Python 弹窗（也可以直接双击项目里的 `start-window.command`）。钓鱼和遗迹探险都在里面启停，日志直接显示在窗口下方。需要一个带 Tk 8.6 以上的 Python（uv 或 python.org 的都带；Homebrew 的要另装 `python-tk`）。

   也可以用原来的 Swift 悬浮窗（只有钓鱼）：双击桌面上的 **MuMu钓鱼助手.app**，在置顶窗口点“启动钓鱼助手”。再次点击即可停止。关闭悬浮窗只会隐藏窗口；从桌面重新打开应用即可恢复显示。

## 命令行运行

安装后也可以从终端运行，便于查看诊断日志：

```bash
.venv/bin/python3 mumu_fishing_clicker.py --start
```

需要自动使用鱼饵时，可添加 `--use-bait`。默认启动后立即检查一次；每轮最多确认打窝 4 次，两次之间等待 3 秒，未检测到鱼饵时结束本轮，之后每隔 60 秒重新检查。可用参数调整这些行为：

```bash
.venv/bin/python3 mumu_fishing_clicker.py --start --use-bait \
  --bait-check-interval 60 --bait-max-consecutive 4 --bait-use-interval 3
```

停止当前任务可按 `Ctrl-C`。也可查看参数：

```bash
.venv/bin/python3 mumu_fishing_clicker.py --help
```

悬浮窗启动时的日志位于：

```text
~/Library/Logs/MumuFishingAssistant.log
```

## 遗迹探险刷图鉴

先把游戏停在「遗迹探险」大厅（1 倍场），双击 `start-window.command` 打开 Python 弹窗，切到“遗迹探险”，填好火把剩多少就停，再点启动。“打完这轮停”会让当前这轮正常结束后再停。也可以在终端运行，不带参数时会问火把停止线：

```bash
.venv/bin/python3 ruins_explorer.py --stop-at 100
```

按一次 Ctrl-C = 打完这轮停，再按一次 = 立刻停。

- 每轮开始前自动读一遍小队图鉴，各项合计与页面「总价值」对不上就停。
- 也可以在一轮中间启动：图鉴用上次读到的（24 小时内），脚本自己中断前记下的破纪录宝藏会继续保住；但你手动拿到的宝藏不会检查。
- 一路前进，遇怪就打；拿到够门槛的破纪录宝藏后，遇到下一只怪就撤离。门槛默认：金/红档超过就算，紫档 +300，蓝档及以下 +100，在弹窗里可以直接改，命令行用 `--gold-margin` / `--purple-margin` / `--blue-margin`。分数按加成后的最终分算，点金、宝石等加成都正常收下。
- 每次点击前随机多等 0–1 秒，上限可在弹窗里改，或用 `--tap-delay`；点击位置也有 ±10 px 随机偏移。
- 火把只在每轮打完回大厅时对照停止线，所以最后一轮可能多用十几支。
- 遇到不认识的画面或读不准的分数，不点击，截图到 `~/Library/Logs/MumuRuinsExplorer/` 并弹通知后停止。
- 仅 macOS，画布需为 1080×1920。钓鱼和遗迹探险不能同时运行。

## MuMu 与 ADB 连接

脚本默认按以下顺序查找 ADB：

1. `--adb /path/to/adb`
2. `MUMU_ADB` 环境变量
3. MuMu Player Pro 自带 ADB
4. 旧版 MuMu 自带 ADB
5. `PATH` 中的 `adb`

MuMu Player Pro 的实例端口会动态变化。脚本通过 `mumutool info all` 获取正在运行实例的端口并连接，不需要手工填写端口。旧版 MuMu 会尝试常见的 `127.0.0.1:16384` 和 `127.0.0.1:5555`。若使用其他模拟器或单独安装的 Android Platform Tools，可设置：

```bash
export MUMU_ADB="/absolute/path/to/adb"
```

如有多个安卓设备，可先列出设备，再显式选一个：

```bash
adb devices -l
.venv/bin/python3 mumu_fishing_clicker.py --serial 127.0.0.1:PORT
```

## 校准按钮与识别区域

当前参考画布为 **1080×1920**，启动钓鱼按钮默认中心为 `(540, 1580)`。坐标是安卓画布坐标，不是 Mac 桌面坐标；移动或缩放 MuMu 窗口不会改变坐标。视频流分辨率会自动映射到参考画布。

桌面悬浮控制器主界面提供“使用鱼饵”开关；齿轮设置可调整按钮随机偏移、浮标阶段最短冷却和额外随机延时、浮标点击时机偏移、无浮标阶段基准间隔和对称抖动、参考画布尺寸和按钮中心坐标，以及鱼饵检查间隔、每轮打窝次数、连续打窝间隔和首次是否等待冷却。浮标时机偏移以毫秒填写，正值延后、负值提前，默认 0 ms。鱼饵与绿色确认按钮使用项目内模板和 NumPy 检测，不需额外视觉库。开关会立即保存，运行中的进程在下次启动时读取新状态。

如果按钮位置不同，可传入新的中心坐标：

```bash
.venv/bin/python3 mumu_fishing_clicker.py --button 540 1580
```

首次运行建议先不带 `--start`，观察视频流、日志和按钮映射；确认位置正确后再使用 `--start`。进度条 ROI 和颜色阈值位于 `mumu_fishing_clicker.py` 的 `detect_gauge()` 中。游戏界面变更时，应基于本机截图调整这些阈值。

## 当前默认行为

| 项目 | 默认值 |
|---|---:|
| 视频帧率上限 | 60 FPS |
| 浮标合格点击的最小间隔 | 0.3 秒 |
| 无浮标兜底点击间隔 | 每次随机 0.8–1.2 秒 |
| 浮标漏检宽限 | 0.25 秒 |
| 预测输入延迟 | 0.045 秒 |
| 浮标点击时机偏移 | 0 ms（正值延后，负值提前） |
| 按住时长 | 随机 50–120 ms |
| 按钮位置偏移 | 参考画布每轴 ±20 px |

目标位置、方向和预计入区时间每个视频帧都会重新计算。触摸在后台串行发送，点击冷却只限制触摸发送，不会暂停视觉识别，也不会堆积尚未发送的触摸任务。

浮标阶段可通过 `--bobber-time-offset-ms` 微调触发时机，范围为 -5000 到 5000 ms。例如 `--bobber-time-offset-ms 25` 表示比默认时机延后 25 ms，`--bobber-time-offset-ms -25` 表示提前 25 ms。设置支持毫秒输入；画面检测仍受视频帧率影响。

> 位置随机范围以安卓参考画布像素计。不同模拟器分辨率会按比例缩放；如按钮较小，可用 `--button-jitter` 调低范围。触摸时长是输入事件的按住时间，不代表模拟器或游戏识别的真实响应延时。

## 故障排查

### 找不到 ADB 或设备

- 确认 MuMu 安卓实例已经启动并完成开机。
- 运行 `adb devices -l`；设备状态应为 `device`。
- MuMu Pro 可以运行 `mumutool info all`，确认实例状态为 `running`。
- 用 `--adb` 或 `MUMU_ADB` 指向当前版本自带的 ADB。

### 视频流启动失败

- 确认设备已启动且 ADB 可用；再试一次启动。
- 更新 MuMu 后，确认其内置 ADB 与实例版本匹配。
- 检查 `~/Library/Logs/MumuFishingAssistant.log` 或终端错误信息。

### 画面能打开，但没有黄色区间或浮标日志

- 确认游戏当前处于钓鱼进度条界面，而不是大厅或结果页面。
- 检查模拟器方向和游戏布局是否仍对应 1080×1920 参考画布。
- 游戏更新、皮肤或特效改变后，重新校准 `detect_gauge()` 的颜色阈值和 ROI。

### macOS 阻止打开本机编译的应用

先从项目目录运行 `./install.command`。如 Finder 首次打开时提示来源限制，可在系统设置的“隐私与安全性”中允许本机编译的应用，或通过终端运行安装器和生成的 app。

## 技术文档

- [技术方案与识别细节](TECHNICAL_DESIGN.zh-CN.md)
- [第三方组件与许可](THIRD_PARTY_NOTICES.md)

## Windows 实验版本

GitHub 仓库的 [`windows/`](windows/README.zh-CN.md) 目录包含 Windows 启动器和试验性控制器。它是在 macOS 环境开发，尚未在 Windows + MuMu 上验证，**不保证可用性**；遇到安装、ADB 或视频流问题时，可把错误日志和环境信息交给 AI 辅助 debug。请勿附带账号、个人信息或游戏外的敏感画面。

## 模拟器安装包

安装包和教程放在夸克网盘，不直接提交到 Git：

- [下载链接](https://pan.quark.cn/s/b3fb3d886e39)
- 提取码：`SL57`
- 使用方法：**仅需安装国际版可直接使用。**

## 许可

本项目采用 MIT License。第三方库按各自许可单独提供；项目不打包 MuMu、ADB 或 scrcpy 的二进制文件。
