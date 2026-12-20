#!/usr/bin/env python3
"""钓鱼 / 遗迹探险的 Python 启停弹窗。

用 start-window.command 打开，它会挑一个带 Tk 8.6+ 的 Python（系统自带的 Tk 8.5 会显示空白）；
真正干活的脚本仍由项目的 .venv 运行。只用标准库。
"""
import json
import os
import plistlib
import signal
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / "bin" / "python3"
SCRIPTS = {"fishing": ROOT / "mumu_fishing_clicker.py", "ruins": ROOT / "ruins_explorer.py"}
NAMES = {"fishing": "钓鱼", "ruins": "遗迹探险"}
OCR_HELPER = ROOT / "dist" / "MuMu钓鱼助手.app" / "Contents" / "MacOS" / "FishingAssistantController"
SETTINGS_PATH = Path.home() / "Library" / "Application Support" / "MumuFishingAssistant" / "settings.json"
LOG_PATH = Path.home() / "Library" / "Logs" / "MumuFishingAssistant.log"
MULTIPLIERS = [("keep", "保持游戏当前倍率"), ("auto", "自动（按预算挑最大）")] + [
    (str(n), "×%d" % n) for n in (1, 2, 3, 5, 10, 20)]

# 名字：(默认值, 最小值, 最大值)；整数默认值表示只接受整数。
NUMBERS = {
    "rodBudget": (0, 0, 10**6), "luckMinValue": (0, 0, 8),
    "torchStopAt": (0, 0, 10**6), "goldMargin": (0, 0, 10**5),
    "purpleMargin": (300, 0, 10**5), "blueMargin": (100, 0, 10**5),
    "tapDelay": (1.0, 0, 60),
    "buttonJitter": (20, 0, 200), "bobberCooldown": (0.3, 0.01, 60), "bobberJitter": (0.05, 0, 60),
    "bobberTimeOffsetMs": (0.0, -5000, 5000), "noBobberInterval": (1.0, 0.1, 600),
    "noBobberJitter": (0.2, 0, 600), "buttonX": (540, 0, 10**4), "buttonY": (1580, 0, 10**4),
    "referenceWidth": (1080, 1, 10**4), "referenceHeight": (1920, 1, 10**4),
    "baitCheckInterval": (60.0, 0.1, 10**5), "baitMaxConsecutive": (4, 1, 20),
    "baitUseInterval": (3.0, 0.1, 600),
}
CHOICES = {"mode": "fishing", "rodMultiplier": "keep", "useBait": False, "waitBaitCooldown": False}
LABELS = {
    "rodBudget": "钓竿预算（0 = 不限）", "luckMinValue": "幸运值低于几就停（0 = 不管）",
    "torchStopAt": "火把剩到几支就停", "goldMargin": "金/红档：超过纪录多少撤离",
    "purpleMargin": "紫档：超过纪录多少撤离", "blueMargin": "蓝档及以下：超过纪录多少撤离",
    "tapDelay": "每次点击前随机多等（最多几秒）",
    "buttonJitter": "按钮位置随机偏移 ± 像素", "bobberCooldown": "浮标阶段最短冷却（秒）",
    "bobberJitter": "浮标阶段额外随机延时（秒）", "bobberTimeOffsetMs": "浮标时机偏移（ms，正延后负提前）",
    "noBobberInterval": "非浮标阶段间隔（秒）", "noBobberJitter": "非浮标阶段随机抖动（±秒）",
    "buttonX": "钓鱼按钮中心 X", "buttonY": "钓鱼按钮中心 Y",
    "referenceWidth": "参考画布宽度", "referenceHeight": "参考画布高度",
    "baitCheckInterval": "鱼饵检测冷却（秒）", "baitMaxConsecutive": "每轮最多连续打窝次数",
    "baitUseInterval": "连续打窝间隔（秒）",
}
MAIN_FISHING = ("rodBudget", "luckMinValue")
MAIN_RUINS = ("torchStopAt", "goldMargin", "purpleMargin", "blueMargin", "tapDelay")
ADVANCED = [key for key in NUMBERS if key not in MAIN_FISHING + MAIN_RUINS]


def load_settings():
    settings = {key: spec[0] for key, spec in NUMBERS.items()}
    settings.update(CHOICES)
    try:
        saved = json.loads(SETTINGS_PATH.read_text("utf-8"))
    except (OSError, ValueError):
        # 第一次打开：沿用旧悬浮窗里存过的设置。
        saved = {}
        result = subprocess.run(["defaults", "export", "local.mumu.fishing-assistant", "-"], capture_output=True)
        if result.returncode == 0:
            old = plistlib.loads(result.stdout)
            saved = {key[len("settings."):]: value for key, value in old.items() if key.startswith("settings.")}
    for key in settings:
        if key in saved:
            settings[key] = type(settings[key])(saved[key])
    return settings


def parse_number(key, text):
    default, low, high = NUMBERS[key]
    text = text.strip()
    try:
        value = type(default)(text) if text else type(default)(0)
    except ValueError:
        value = None
    if value is None or not low <= value <= high:
        kind = "整数" if isinstance(default, int) else "数字"
        raise ValueError("「%s」要填 %s 到 %s 的%s" % (LABELS[key], low, high, kind))
    return value


def build_command(mode, s):
    command = [str(PYTHON), "-u", str(SCRIPTS[mode])]
    if mode == "ruins":
        return command + ["--stop-at", str(s["torchStopAt"]), "--gold-margin", str(s["goldMargin"]),
                          "--purple-margin", str(s["purpleMargin"]), "--blue-margin", str(s["blueMargin"]),
                          "--tap-delay", str(s["tapDelay"]), "--ocr-helper", str(OCR_HELPER)]
    command += ["--start", "--no-bobber-interval", str(s["noBobberInterval"]),
                "--no-bobber-jitter", str(s["noBobberJitter"]),
                "--button", str(s["buttonX"]), str(s["buttonY"]),
                "--reference-size", str(s["referenceWidth"]), str(s["referenceHeight"]),
                "--button-jitter", str(s["buttonJitter"]),
                "--bobber-cooldown", str(s["bobberCooldown"]), "--bobber-jitter", str(s["bobberJitter"]),
                "--bobber-time-offset-ms", str(s["bobberTimeOffsetMs"]), "--seconds", "3600",
                "--rod-budget", str(s["rodBudget"]), "--rod-multiplier", s["rodMultiplier"]]
    if s["luckMinValue"] > 0:
        command += ["--luck-min-value", str(s["luckMinValue"]), "--ocr-helper", str(OCR_HELPER)]
    if s["useBait"]:
        command += ["--use-bait", "--bait-check-interval", str(s["baitCheckInterval"]),
                    "--bait-max-consecutive", str(s["baitMaxConsecutive"]),
                    "--bait-use-interval", str(s["baitUseInterval"])]
        if s["waitBaitCooldown"]:
            command.append("--wait-bait-cooldown")
    return command


def running_pids():
    """{模式: [pid]}，也包括从终端启动的脚本。"""
    listing = subprocess.run(["/bin/ps", "-axo", "pid=,command="], capture_output=True).stdout.decode("utf-8", "replace")
    found = {}
    for line in listing.splitlines():
        pid, _, command = line.strip().partition(" ")
        # 只认 Python 进程，免得把打开着脚本的编辑器也算进来。
        if "python" not in command.lower().split(".py")[0]:
            continue
        for mode, script in SCRIPTS.items():
            if script.name in command and pid.isdigit():
                found.setdefault(mode, []).append(int(pid))
    return found


class Window:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.process = None
        self.log_position = 0
        self.running = {}
        self.finishing = False
        self.advanced = None
        root.title("塔塔冒险队助手")
        root.attributes("-topmost", True)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)

        body = ttk.Frame(root, padding=14)
        body.pack(fill="both", expand=True)
        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill="x")
        self.entries = {}

        fishing = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(fishing, text="钓鱼")
        ttk.Label(fishing, text="钓竿倍率").grid(row=0, column=0, sticky="w", pady=4)
        self.multiplier = ttk.Combobox(fishing, state="readonly", width=20, values=[m[1] for m in MULTIPLIERS])
        self.multiplier.current(max(0, [m[0] for m in MULTIPLIERS].index(self.settings["rodMultiplier"])
                                    if self.settings["rodMultiplier"] in dict(MULTIPLIERS) else 0))
        self.multiplier.grid(row=0, column=1, sticky="e", pady=4)
        self.add_numbers(fishing, MAIN_FISHING, 1, self.entries)
        self.bait = tk.BooleanVar(value=self.settings["useBait"])
        ttk.Checkbutton(fishing, text="使用鱼饵", variable=self.bait).grid(row=3, column=0, sticky="w", pady=4)
        ttk.Button(fishing, text="高级设置…", command=self.show_advanced).grid(row=3, column=1, sticky="e", pady=4)

        ruins = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(ruins, text="遗迹探险")
        self.add_numbers(ruins, MAIN_RUINS, 0, self.entries)
        ttk.Label(ruins, text="门槛按加成后的最终分算（含点金、宝石）。\n停在遗迹探险大厅（1 倍场）或一轮中间都能启动。").grid(
            row=len(MAIN_RUINS), column=0, columnspan=2, sticky="w", pady=4)
        self.tabs.select(1 if self.settings["mode"] == "ruins" else 0)

        self.status = ttk.Label(body, text="已停止")
        self.status.pack(fill="x", pady=(12, 6))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        self.toggle_button = ttk.Button(buttons, text="启动", command=self.toggle)
        self.toggle_button.pack(side="left", fill="x", expand=True)
        self.finish_button = ttk.Button(buttons, text="打完这轮停", command=self.finish_round)
        self.finish_button.pack(side="left", padx=(8, 0))

        self.log = tk.Text(body, width=52, height=12, state="disabled", wrap="word",
                           background="#1e1e1e", foreground="#e6e6e6", highlightthickness=0, padx=8, pady=6)
        self.log.pack(fill="both", pady=(10, 0))
        self.tabs.bind("<<NotebookTabChanged>>", lambda _event: self.show_state())
        self.poll()

    @staticmethod
    def add_numbers_row(parent, key, row, value, entries):
        ttk.Label(parent, text=LABELS[key]).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 16))
        entry = ttk.Entry(parent, width=9, justify="right")
        entry.insert(0, str(value))
        entry.grid(row=row, column=1, sticky="e", pady=4)
        entries[key] = entry

    def add_numbers(self, parent, keys, first_row, entries):
        parent.columnconfigure(1, weight=1)
        for offset, key in enumerate(keys):
            self.add_numbers_row(parent, key, first_row + offset, self.settings[key], entries)

    def mode(self):
        return "ruins" if self.tabs.index("current") == 1 else "fishing"

    def save(self):
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), "utf-8")

    def collect(self):
        """读主窗口上的值并保存；填错时抛 ValueError。"""
        values = {key: parse_number(key, entry.get()) for key, entry in self.entries.items()}
        self.settings.update(values, mode=self.mode(), useBait=self.bait.get(),
                             rodMultiplier=MULTIPLIERS[self.multiplier.current()][0])
        self.save()

    def show_advanced(self):
        if self.advanced is not None and self.advanced.winfo_exists():
            self.advanced.lift()
            return
        window = self.advanced = tk.Toplevel(self.root)
        window.title("钓鱼高级设置")
        window.attributes("-topmost", True)
        window.resizable(False, False)
        body = ttk.Frame(window, padding=14)
        body.pack()
        entries = {}
        self.add_numbers(body, ADVANCED, 0, entries)
        wait = tk.BooleanVar(value=self.settings["waitBaitCooldown"])
        ttk.Checkbutton(body, text="等待冷却时间后再放鱼饵", variable=wait).grid(
            row=len(ADVANCED), column=0, columnspan=2, sticky="w", pady=4)

        def save():
            try:
                values = {key: parse_number(key, entry.get()) for key, entry in entries.items()}
                if values["noBobberJitter"] >= values["noBobberInterval"]:
                    raise ValueError("非浮标阶段的随机抖动要小于间隔")
                if values["buttonX"] >= values["referenceWidth"] or values["buttonY"] >= values["referenceHeight"]:
                    raise ValueError("钓鱼按钮中心要在参考画布范围内")
            except ValueError as error:
                messagebox.showerror("设置值无效", str(error), parent=window)
                return
            self.settings.update(values, waitBaitCooldown=wait.get())
            self.save()
            window.destroy()

        ttk.Button(body, text="保存（下次启动生效）", command=save).grid(
            row=len(ADVANCED) + 1, column=0, columnspan=2, sticky="e", pady=(8, 0))

    def toggle(self):
        if self.running:
            self.stop()
            return
        try:
            self.collect()
        except ValueError as error:
            messagebox.showerror("设置值无效", str(error), parent=self.root)
            return
        mode = self.mode()
        needs_ocr = mode == "ruins" or self.settings["luckMinValue"] > 0
        missing = PYTHON if not PYTHON.exists() else OCR_HELPER if needs_ocr and not OCR_HELPER.exists() else None
        if missing:
            messagebox.showerror("还没安装好", "找不到 %s\n请先运行 install.command" % missing, parent=self.root)
            return
        # 系统 Python 会留下这个变量，让 .venv 的 Python 找错环境。
        env = {key: value for key, value in os.environ.items() if key != "__PYVENV_LAUNCHER__"}
        self.clear_log()
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("wb") as log:
            self.process = subprocess.Popen(build_command(mode, self.settings), cwd=str(ROOT), env=env,
                                            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                            start_new_session=True)
        self.running = {mode: [self.process.pid]}
        self.finishing = False
        self.show_state()

    def send(self, pids, number):
        for pid in pids:
            try:
                os.kill(pid, number)
            except ProcessLookupError:
                pass

    def stop(self):
        for pids in running_pids().values():
            self.send(pids, signal.SIGTERM)

    def finish_round(self):
        pids = running_pids().get("ruins", [])
        self.send(pids, signal.SIGUSR1)
        self.finishing = bool(pids)
        self.show_state()

    def clear_log(self):
        self.log_position = 0
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def read_log(self):
        if self.process is None:
            return
        with LOG_PATH.open("rb") as log:
            log.seek(self.log_position)
            data = log.read()
        data = data[:data.rfind(b"\n") + 1]       # 半行留到下次再读
        self.log_position += len(data)
        lines = [line for line in data.decode("utf-8", "replace").splitlines() if not line.startswith("objc[")]
        if lines:
            self.log.configure(state="normal")
            self.log.insert("end", "\n".join(lines) + "\n")
            extra = int(self.log.index("end-1c").split(".")[0]) - 500
            if extra > 0:
                self.log.delete("1.0", "%d.0" % (extra + 1))
            self.log.see("end")
            self.log.configure(state="disabled")

    def show_state(self):
        active = next(iter(self.running), None)
        if active is None:
            self.status.configure(text="已停止")
            self.toggle_button.configure(text="启动" + NAMES[self.mode()])
        else:
            self.status.configure(text=NAMES[active] + ("：打完这轮就停…" if self.finishing else "：运行中"))
            self.toggle_button.configure(text="停止" + NAMES[active])
        can_finish = active == "ruins" and not self.finishing
        self.finish_button.state(["!disabled" if can_finish else "disabled"])

    def poll(self):
        if self.process is not None and self.process.poll() is not None:
            self.read_log()
            self.process = None
        self.running = running_pids()
        if self.process is not None and not self.running:
            self.running = {self.settings["mode"]: [self.process.pid]}
        if not self.running:
            self.finishing = False
        self.read_log()
        self.show_state()
        self.root.after(700, self.poll)

    def close(self):
        if self.process is not None and self.process.poll() is None:
            if not messagebox.askyesno("还在运行", "关闭窗口会立刻停止脚本，确定吗？", parent=self.root):
                return
            self.process.terminate()
        try:
            self.collect()
        except ValueError:
            pass
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    Window(window)
    window.mainloop()
