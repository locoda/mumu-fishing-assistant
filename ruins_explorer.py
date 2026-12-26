#!/usr/bin/env python3
"""遗迹探险刷图鉴：看画面文字判断当前界面，按 SOP 前进、打怪、破纪录后撤离。

每个界面都靠按钮上的文字识别（macOS Vision，经由悬浮窗 app 的 --ocr-boxes），
不认识的画面一律不点；连续认不出就截图、停止并通知。
"""
from __future__ import annotations

import argparse
import difflib
import json
import random
import re
import signal
import subprocess
import struct
import sys
import tempfile
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
DEFAULT_OCR_HELPER = ROOT / "dist" / "MuMu钓鱼助手.app" / "Contents" / "MacOS" / "FishingAssistantController"
DEFAULT_SHOT_DIR = Path.home() / "Library" / "Logs" / "MumuRuinsExplorer"
# 上次读到的图鉴，和这一轮要保住的宝藏；跑图中途启动时靠它接着判断。
STATE_PATH = Path.home() / "Library" / "Application Support" / "MumuFishingAssistant" / "ruins-state.json"
STATE_MAX_AGE = 24 * 3600
REFERENCE_W, REFERENCE_H = 1080, 1920

# 图鉴档次 → 比纪录高多少才值得撤离（0 = 超过就算）。
GOLD, PURPLE, BLUE = "金", "紫", "蓝"
TREASURES = {
    **dict.fromkeys(("黄金圣权杖", "黄金圣甲虫", "图坦卡门金面", "荷鲁斯之眼", "璀璨之心",
                     "黑曜猫神像", "灵蛇宝镯"), GOLD),
    **dict.fromkeys(("守护陶罐", "喵乃伊", "神鸟摆件", "古代盛装", "古代印记石板", "宫廷臭水瓶"), PURPLE),
    **dict.fromkeys(("猫猫头沙漏", "神秘草药", "古币巧克力", "陶碗", "亡灵腌鱼", "莎草挂画",
                     "梅看见雕像"), BLUE),
}


@dataclass(frozen=True)
class Text:
    left: int
    top: int
    right: int
    bottom: int
    text: str

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2


@dataclass
class Screen:
    kind: str                       # lobby/dex/running/treasure/buff/monster/result/unknown
    texts: list[Text] = field(default_factory=list)

    def find(self, *needles: str) -> Text | None:
        return next((t for t in self.texts if any(n in t.text for n in needles)), None)


def run_command(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    """独立会话里运行，终端按 Ctrl-C 时不会把正在发送的点击或截图一起打断。"""
    return subprocess.run(command, capture_output=True, start_new_session=True, **kwargs)


class StopRun(Exception):
    """需要停下来（正常到线，或者拿不准要人看）。"""

    def __init__(self, message: str, needs_attention: bool = True):
        super().__init__(message)
        self.needs_attention = needs_attention


def parse_ocr(output: str) -> list[Text]:
    texts = []
    for line in output.splitlines():
        box, _, text = line.partition("\t")
        numbers = box.split()
        if len(numbers) == 4 and text.strip():
            texts.append(Text(*map(int, numbers), text.strip()))
    return texts


def classify(texts: list[Text]) -> Screen:
    screen = Screen("unknown", texts)
    has = lambda *needles: screen.find(*needles) is not None
    # 弹窗盖在跑图画面上，背景文字仍可能被读到，所以先判断弹窗。
    if has("任意位置"):
        screen.kind = "treasure"
    elif has("开心收下"):
        screen.kind = "buff"
    elif has("撤离") and has("战斗"):
        screen.kind = "monster"
    elif has("总收益") and has("收下"):
        screen.kind = "result"
    elif has("图鉴记录") or (has("总价值") and not has("去探险")):
        screen.kind = "dex"
    elif has("去探险") and has("图鉴"):
        screen.kind = "lobby"
    elif has("前进"):
        screen.kind = "running"
    return screen


def match_treasure(text: str) -> str | None:
    """把识别出来的文字对到已知宝藏名，容许错一两个字。"""
    cleaned = re.sub(r"[^\u4e00-\u9fff]", "", text)
    if len(cleaned) < 2:
        return None
    match = difflib.get_close_matches(cleaned, TREASURES, n=1, cutoff=0.6)
    return match[0] if match else None


def as_number(text: str) -> int | None:
    digits = re.sub(r"[,，.\s]", "", text)
    return int(digits) if re.fullmatch(r"\d{1,6}", digits) else None


def parse_dex(texts: list[Text]) -> dict[str, int]:
    """图鉴页：每个名字正下方的数字就是小队纪录。"""
    records = {}
    for name_text in texts:
        name = match_treasure(name_text.text)
        if name is None:
            continue
        x, _ = name_text.center
        for t in texts:
            value = as_number(t.text)
            if value is not None and abs(t.center[0] - x) < 70 and 0 < t.top - name_text.top < 120:
                records[name] = value
    return records


def write_png(rgb: np.ndarray, path: Path) -> None:
    chunk = lambda tag, body: (struct.pack(">I", len(body)) + tag + body
                               + struct.pack(">I", zlib.crc32(tag + body)))
    h, w = rgb.shape[:2]
    rows = b"".join(b"\0" + row.tobytes() for row in rgb)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def ocr(helper: str, mode: str, rgb: np.ndarray) -> str:
    h, w = rgb.shape[:2]
    result = run_command([helper, mode, str(w), str(h)], input=np.ascontiguousarray(rgb).tobytes(), timeout=30)
    if result.returncode != 0:
        raise StopRun(f"文字识别失败（代码 {result.returncode}），请重新运行 install.command")
    return result.stdout.decode("utf-8", "replace")


# 分数所在区域 (x0, y0, x1, y1)：普通弹窗是白字，「超稀有/传说」大弹窗是黄字。
SCORE_BOX = (520, 1115, 700, 1185)
SCORE_BOX_RARE = (520, 1140, 800, 1220)


def rare_digits(mask: np.ndarray, x0: int, centered: bool) -> np.ndarray | None:
    """大弹窗：只留数字色块，去掉伸进来的宝藏图案、背景和彩纸；有数字被挡住时返回 None。

    实测每个数字都是单独一块：顶边在裁切区第 19 行，高 40～41 px，宽 16～29 px。
    """
    height, width = mask.shape
    left = mask.copy()
    digits = np.zeros_like(mask)
    boxes = []
    for y, x in zip(*np.nonzero(mask)):
        if not left[y, x]:
            continue
        left[y, x] = False
        stack, block = [(y, x)], []
        while stack:
            cy, cx = stack.pop()
            block.append((cy, cx))
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < height and 0 <= nx < width and left[ny, nx]:
                    left[ny, nx] = False
                    stack.append((ny, nx))
        ys, xs = np.array(block).T
        if abs(ys.min() - 19) <= 2 and 38 <= np.ptp(ys) + 1 <= 43 and 12 <= np.ptp(xs) + 1 <= 34:
            digits[ys, xs] = True
            boxes.append((int(xs.min()), int(xs.max())))
    boxes.sort()
    if not boxes or any(b[0] - a[1] > 14 for a, b in zip(boxes, boxes[1:])):
        return None
    # 「图标 + 分数」整体居中，数字左右边之和固定在 1174 上下；少一位会差 25 以上。
    if centered and abs(2 * x0 + boxes[0][0] + boxes[-1][1] - 1174) > 10:
        return None
    return digits


def read_score(helper: str, rgb: np.ndarray, rare: bool, label: Text | None = None) -> int | None:
    """抠出数字颜色、变成黑白图再识别；两种放大倍数读数一致才算。

    直接识别带描边的黄字会丢尾数（实测 2981 读成 298 或 2987）。
    label：「好事成三」的弹窗在分数前多了「最高价值」，数字被挤到它右边。
    """
    x0, y0, x1, y1 = SCORE_BOX_RARE if rare else SCORE_BOX
    if label is not None:
        # 普通弹窗靠下面的高度过滤去掉金币图标；大弹窗没有这一步，直接跳过图标宽度。
        x0 = label.right + (100 if rare else 10)
        # 大弹窗右边的背景花纹会被认成字，只留够五位数的宽度。
        x1 = min(x0 + (180 if rare else 350), REFERENCE_W)
    crop = rgb[y0:y1, x0:x1].astype(np.int16)
    red, green, blue = crop[..., 0], crop[..., 1], crop[..., 2]
    mask = (red > 225) & (green > 200) & (blue < 140) if rare else crop.min(axis=2) > 200
    if rare:
        mask = rare_digits(mask, x0, centered=label is None)
        if mask is None:
            return None
    else:
        # 普通弹窗的数字都正好 40 px 高；左边金币图标的碎片不是，按列去掉。
        columns = np.flatnonzero(mask.any(axis=0))
        for group in np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1):
            if len(group) and not 38 <= np.ptp(np.flatnonzero(mask[:, group].any(axis=1))) + 1 <= 42:
                mask[:, group] = False
    values = set()
    for scale in (2, 3):
        big = np.repeat(np.repeat(mask, scale, axis=0), scale, axis=1)
        image = np.pad(np.where(big, 0, 255).astype(np.uint8), 40, constant_values=255)
        text = ocr(helper, "--ocr-rgb", np.repeat(image[:, :, None], 3, axis=2)).strip().strip("-·. \n")
        values.add(as_number(text))
    return values.pop() if len(values) == 1 else None


def parse_treasure(helper: str, rgb: np.ndarray, texts: list[Text]) -> tuple[str, int] | None:
    """宝藏弹窗：名字和最终分。名字在上半部分的是「超稀有/传说」大弹窗。"""
    found = next(((t, name) for t in texts if (name := match_treasure(t.text))), None)
    if found is None:
        return None
    rare = found[0].top < 800
    label = next((t for t in texts if "最高价值" in t.text), None)
    score = read_score(helper, rgb, rare, label)
    if rare and label is not None:
        # ×3 的大弹窗样本少，再和整屏识别对一遍；整屏结果常把图标读成括号，只比数字。
        row = [t.text for t in texts if abs(t.center[1] - label.center[1]) < 40]
        if str(score) not in re.findall(r"\d+", " ".join(row)):
            return None
    return (found[1], score) if score is not None else None


def is_record(name: str, score: int, records: dict[str, int], thresholds: dict[str, int]) -> bool:
    gain = score - records.get(name, 0)
    return gain > 0 and gain >= thresholds[TREASURES[name]]


def parse_torches(screen: Screen) -> int | None:
    if screen.kind == "lobby":
        area = [t for t in screen.texts if t.bottom < 130 and t.right < 270]
    elif screen.kind == "running":
        area = [t for t in screen.texts if t.top > 1680 and 450 < t.center[0] < 650]
    else:
        return None
    return next((n for t in area if (n := as_number(t.text)) is not None), None)


def parse_floor(screen: Screen) -> int | None:
    title = next((t for t in screen.texts if t.bottom < 130 and "第" in t.text), None)
    match = re.search(r"第\s*(\d+)", title.text) if title else None
    return int(match.group(1)) if match else None


class Explorer:
    def __init__(self, adb: str, serial: str, args: argparse.Namespace):
        self.adb, self.serial, self.args = adb, serial, args
        self.thresholds = {GOLD: args.gold_margin, PURPLE: args.purple_margin, BLUE: args.blue_margin}
        self.records: dict[str, int] = {}
        self.new_records: list[str] = []
        self.finish_round = False
        self.rounds = 0
        self.dead_taps = 0
        self.torches: int | None = None
        self.frame: np.ndarray | None = None
        self.dex_time = 0.0
        self.shot_dir = Path(args.shot_dir).expanduser()
        self.shot_dir.mkdir(parents=True, exist_ok=True)

    # ---- 设备 ----
    def screenshot(self) -> np.ndarray:
        for _ in range(3):
            try:
                raw = run_command([self.adb, "-s", self.serial, "exec-out", "screencap"], timeout=15).stdout
            except subprocess.TimeoutExpired:
                raw = b""
            if len(raw) > 16:
                w, h = struct.unpack("<II", raw[:8])
                if (w, h) != (REFERENCE_W, REFERENCE_H):
                    raise StopRun(f"模拟器分辨率是 {w}×{h}，需要 {REFERENCE_W}×{REFERENCE_H}")
                if len(raw) - w * h * 4 in (12, 16):      # 文件头长度随安卓版本不同
                    self.frame = np.frombuffer(raw[-w * h * 4:], np.uint8).reshape(h, w, 4)[:, :, :3]
                    return self.frame
            time.sleep(1)
        raise StopRun("截不到模拟器画面，请检查模拟器和 ADB")

    def look(self) -> Screen:
        return classify(parse_ocr(ocr(self.args.ocr_helper, "--ocr-boxes", self.screenshot())))

    def pause(self) -> None:
        time.sleep(random.uniform(0, self.args.tap_delay))

    def tap(self, x: int, y: int, jitter: int = 10) -> None:
        x += random.randint(-jitter, jitter)
        y += random.randint(-jitter, jitter)
        run_command([self.adb, "-s", self.serial, "shell", "input", "tap", str(x), str(y)], check=True, timeout=15)

    def save_shot(self, tag: str) -> Path:
        path = self.shot_dir / f"{time.strftime('%m%d-%H%M%S')}-{tag}.png"
        write_png(self.frame, path)
        return path

    # ---- 等待 ----
    def wait_for(self, *kinds: str, timeout: float = 12.0) -> Screen:
        """等到指定界面之一；超时就截图停止，绝不对着不认识的画面乱点。"""
        deadline = time.monotonic() + timeout
        while True:
            screen = self.look()
            if screen.kind in kinds:
                return screen
            if time.monotonic() >= deadline:
                seen = "、".join(t.text for t in screen.texts[:12]) or "没有文字"
                raise StopRun(f"等不到 {'/'.join(kinds)}，当前画面：{screen.kind}（{seen}）")
            time.sleep(0.4)

    def tap_until_gone(self, screen: Screen, x: int, y: int, *next_kinds: str,
                       settle: float = 1.0, timeout: float = 12.0, running_for: float = 0.0) -> Screen:
        """点一下并等到换了界面；还停在原界面 4 秒以上就当点空了，再点，最多 3 次。

        running_for：跑图画面要连续出现这么久才算数。战斗结算前会先露出几秒跑图画面。
        """
        for _ in range(3):
            self.pause()
            self.tap(x, y)
            time.sleep(settle)
            retry_at = time.monotonic() + 4.0
            deadline = time.monotonic() + timeout
            running_since = None
            while True:
                current = self.look()
                if current.kind != "running":
                    running_since = None
                elif running_since is None:
                    running_since = time.monotonic()
                if current.kind in next_kinds and (
                        running_since is None or time.monotonic() - running_since >= running_for):
                    return current
                if current.kind == screen.kind and time.monotonic() >= retry_at:
                    print("  点击没反应，重点一次", flush=True)
                    break
                if time.monotonic() >= deadline:
                    raise StopRun(f"点完以后等不到预期画面，当前：{current.kind}")
                time.sleep(0.4)
        raise StopRun(f"在 {screen.kind} 画面点了 3 次都没反应")

    # ---- 中途接手 ----
    def save_state(self, keep: dict[str, int], floor: int | None = None) -> None:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps({"records": self.records, "dex_time": self.dex_time, "keep": keep,
                                          "floor": floor, "saved": time.time()}, ensure_ascii=False), "utf-8")

    def resume_round(self, screen: Screen) -> Screen:
        """从一轮中间接着跑。跑图时打不开图鉴，用上次读到的纪录。"""
        try:
            state = json.loads(STATE_PATH.read_text("utf-8"))
            records = {name: int(score) for name, score in state["records"].items() if name in TREASURES}
            age = time.time() - float(state["dex_time"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            records, age = {}, 0.0
        if not records:
            raise StopRun("中途启动需要先读过一次图鉴；请打完这轮，回大厅再启动")
        if age > STATE_MAX_AGE:
            raise StopRun("上次读图鉴已超过 24 小时，可能换期了；请打完这轮，回大厅再启动")
        if any(re.search(r"([2-9]|\d\d)\s*倍场", t.text) for t in screen.texts):
            raise StopRun("这一轮不是 1 倍场，不接手")
        self.records, self.dex_time = records, float(state["dex_time"])
        floor = parse_floor(screen)
        keep: dict[str, int] = {}
        # 楼层没倒退、又是半小时内的记录，就当作还是脚本刚才跑的那一轮。
        if (state.get("keep") and floor is not None and floor >= (state.get("floor") or 0)
                and time.time() - float(state.get("saved", 0)) < 1800):
            keep = {name: int(score) for name, score in state["keep"].items() if name in TREASURES}
        self.rounds += 1
        print(f"从第 {floor or '?'} 层接着跑，图鉴用 {age / 60:.0f} 分钟前读到的", flush=True)
        if keep:
            print("  本轮要保住：" + "，".join(f"{n} {s}" for n, s in keep.items()) + "，下一只怪撤离", flush=True)
        else:
            print("  注意：接手前你自己拿到的宝藏不会检查，有破纪录的请先手动撤离", flush=True)
        return self.explore(screen, keep)

    # ---- 图鉴 ----
    def read_dex(self, lobby: Screen) -> Screen:
        button = lobby.find("图鉴")
        x, y = button.center
        dex = self.tap_until_gone(lobby, x, y - 50, "dex")
        time.sleep(0.8)
        records: dict[str, int] = {}
        locked = 0
        for _ in range(5):
            dex = self.wait_for("dex")
            page = parse_dex(dex.texts)
            fresh = set(page) - set(records)
            records.update(page)
            locked = max(locked, sum("？？" in t.text or "??" in t.text for t in dex.texts))
            if len(records) == len(TREASURES) or (records and not fresh):
                break
            run_command([self.adb, "-s", self.serial, "shell", "input", "swipe",
                         "540", "1400", "540", "700", "600"], check=True, timeout=15)
            time.sleep(1.2)
        total_label = dex.find("总价值")
        total = next((n for t in dex.texts if total_label and abs(t.center[1] - total_label.center[1]) < 40
                      and (n := as_number(t.text)) is not None), None)
        if total != sum(records.values()):
            raise StopRun(f"图鉴读数对不上：各项合计 {sum(records.values())}，页面总价值 {total}")
        missing = [n for n in TREASURES if n not in records]
        if len(missing) > locked:
            raise StopRun(f"图鉴没读全：缺 {'、'.join(missing)}，但只看到 {locked} 个未解锁格")
        for name, score in records.items():
            old = self.records.get(name)
            if old is not None and score > old:
                print(f"  图鉴更新：{name} {old} → {score}", flush=True)
        if not self.records:
            print("图鉴纪录：" + "，".join(f"{n} {s}" for n, s in records.items()), flush=True)
            if missing:
                print(f"未解锁（拿到就算破纪录）：{'、'.join(missing)}", flush=True)
        self.records, self.dex_time = records, time.time()
        self.save_state({})
        return self.tap_until_gone(dex, 540, 1848, "lobby")

    # ---- 一轮 ----
    def settled_treasure(self) -> tuple[str, int]:
        """分数可能有加成动画，连续两次读到同样结果才算数。"""
        previous = None
        for _ in range(10):
            screen = self.look()
            current = (parse_treasure(self.args.ocr_helper, self.frame, screen.texts)
                       if screen.kind == "treasure" else None)
            if current is not None and current == previous:
                return current
            previous = current
            time.sleep(0.5)
        raise StopRun("宝藏名字或分数读不准，请看一眼")

    def play_round(self, lobby: Screen) -> Screen:
        self.rounds += 1
        go = lobby.find("去探险")
        print(f"第 {self.rounds} 轮开始，火把 {self.torches}", flush=True)
        screen = self.tap_until_gone(lobby, *go.center, "running", "treasure", "buff", "monster", settle=2.0)
        return self.explore(screen, {})

    def explore(self, screen: Screen, keep: dict[str, int]) -> Screen:
        """跑到这一轮结束；keep 是本轮要保住的破纪录宝藏。"""
        floor = parse_floor(screen)
        while True:
            if screen.kind == "running":
                # 随机等完再看一眼，画面没变才点，免得点到刚弹出来的东西上。
                self.pause()
                screen = self.wait_for("running", "treasure", "buff", "monster", "result", "lobby")
                if screen.kind != "running":
                    continue
                floor, torches = parse_floor(screen), parse_torches(screen)
                self.torches = torches if torches is not None else self.torches
                if torches == 0:
                    raise StopRun(f"火把用完了，停在第 {floor} 层（没有点任何购买）")
                forward = screen.find("前进")
                self.tap(*forward.center)
                time.sleep(2.2)
                screen = self.after_forward(floor, torches)
            elif screen.kind == "treasure":
                name, score = self.settled_treasure()
                record = self.records.get(name, 0)
                hit = is_record(name, score, self.records, self.thresholds)
                print(f"  宝藏：{name} {score}（纪录 {record or '无'}）" + (" ★够门槛，下一只怪撤离" if hit else ""),
                      flush=True)
                if self.args.save_shots or hit:
                    self.save_shot(f"treasure-{score}")
                if hit:
                    keep[name] = max(score, keep.get(name, 0))
                    self.save_state(keep, floor)
                screen = self.tap_until_gone(Screen("treasure"), 540, 1090,
                                             "running", "buff", "monster", "result", settle=1.5)
            elif screen.kind == "buff":
                # 点金之触、宝石等加成也在这里收下；它们抬高后的最终分在宝藏弹窗上读。
                text = " ".join(t.text for t in screen.texts if t.top > 130 and "开心" not in t.text)[:60]
                print(f"  {'宝石' if '宝石' in text else 'buff'}：{text}", flush=True)
                self.save_shot("buff")
                screen = self.tap_until_gone(screen, *screen.find("开心收下").center,
                                             "running", "treasure", "monster")
            elif screen.kind == "monster":
                if self.args.save_shots:
                    self.save_shot("monster")
                rate = next((t.text for t in screen.texts if "%" in t.text), "胜率未读到")
                action = "撤离" if keep else "战斗"
                print(f"  怪物（{rate}）：{action}", flush=True)
                screen = self.tap_until_gone(screen, *screen.find(action).center,
                                             "running", "treasure", "buff", "result", "lobby",
                                             settle=2.5, timeout=25, running_for=5.0)
            elif screen.kind == "result":
                return self.finish(screen, keep)
            elif screen.kind == "lobby":
                print("  已经回到大厅，这一轮结束（没看到结束页）", flush=True)
                self.save_state({})
                return screen

    def after_forward(self, floor: int | None, torches: int | None) -> Screen:
        """前进后：等到弹窗，或楼层/火把变了的空层；都没变就回去重点一次。"""
        same_screen = 0
        for _ in range(25):
            screen = self.look()
            if screen.kind in ("treasure", "buff", "monster", "result", "lobby"):
                self.dead_taps = 0
                return screen
            if screen.kind == "running":
                moved = (parse_floor(screen), parse_torches(screen)) != (floor, torches)
                same_screen += 1
                # 点上了火把会立刻减 1；弹窗出现前还有几帧跑图画面，所以空层要多等一会儿。
                if same_screen >= (6 if moved else 3):
                    self.dead_taps = 0 if moved else self.dead_taps + 1
                    if self.dead_taps >= 3:
                        raise StopRun("点了 3 次前进都没反应")
                    print(f"  {'空层' if moved else '前进没反应，重点'}", flush=True)
                    return screen
            time.sleep(0.4)
        raise StopRun("前进以后一直认不出画面")

    def finish(self, screen: Screen, keep: dict[str, int]) -> Screen:
        time.sleep(1.0)
        screen = self.wait_for("result")
        self.save_shot("result")
        total = screen.find("总收益")
        amount = next((m.group() for t in screen.texts if abs(t.center[1] - total.center[1]) < 60
                       and (m := re.search(r"\d+", t.text))), "没读到")
        marked = sum("新纪录" in t.text for t in screen.texts)
        print(f"  结束：总收益 {amount}，新纪录标记 {marked} 个", flush=True)
        for name, score in keep.items():
            self.new_records.append(f"{name} {self.records.get(name, '无')} → {score}")
        self.save_state({})
        button = [t for t in screen.texts if "收下" in t.text][-1]
        return self.tap_until_gone(screen, *button.center, "lobby", settle=2.5, timeout=20)

    # ---- 主循环 ----
    def run(self) -> None:
        try:
            screen = self.wait_for("lobby", "running", "treasure", "buff", "monster", "result", timeout=6)
        except StopRun:
            raise StopRun("请停在遗迹探险大厅，或者一轮跑图的画面，再启动") from None
        if screen.kind != "lobby":
            screen = self.resume_round(screen)
        while True:
            self.torches = parse_torches(screen)
            if self.torches is None:
                raise StopRun("读不到火把数")
            if screen.find("1倍场") is None:
                raise StopRun("没看到「1倍场」，请先切回 1 倍")
            if self.torches <= self.args.stop_at:
                raise StopRun(f"火把剩 {self.torches}，到停止线 {self.args.stop_at}", needs_attention=False)
            if self.finish_round:
                raise StopRun("按要求打完这轮停止", needs_attention=False)
            if self.args.rounds and self.rounds >= self.args.rounds:
                raise StopRun(f"已打完 {self.rounds} 轮", needs_attention=False)
            screen = self.read_dex(screen)
            screen = self.play_round(screen)

    def request_finish(self, *_: object) -> None:
        if self.finish_round:
            raise KeyboardInterrupt
        self.finish_round = True
        print("收到：打完这轮就停（再按一次 Ctrl-C 立刻停）", flush=True)


def load_image(path: str) -> np.ndarray:
    """借 macOS 自带的 sips 把截图转成 BMP 再读，省掉一个图片库。"""
    with tempfile.TemporaryDirectory() as folder:
        bmp = Path(folder) / "shot.bmp"
        run_command(["sips", "-s", "format", "bmp", path, "--out", str(bmp)], check=True)
        data = bmp.read_bytes()
    offset, = struct.unpack("<I", data[10:14])
    w, h = struct.unpack("<ii", data[18:26])
    channels = struct.unpack("<H", data[28:30])[0] // 8
    stride = (w * channels + 3) // 4 * 4
    rows = np.frombuffer(data, np.uint8, stride * abs(h), offset).reshape(abs(h), stride)[:, :w * channels]
    rgb = rows.reshape(abs(h), w, channels)[:, :, 2::-1]
    return rgb[::-1] if h > 0 else rgb


def replay(helper: str, paths: list[str]) -> int:
    for path in paths:
        rgb = load_image(path)
        screen = classify(parse_ocr(ocr(helper, "--ocr-boxes", rgb)))
        detail: object = (parse_floor(screen), parse_torches(screen))
        if screen.kind == "dex":
            detail = parse_dex(screen.texts)
        elif screen.kind == "treasure":
            detail = parse_treasure(helper, rgb, screen.texts)
        print(Path(path).name, screen.kind, detail, flush=True)
    return 0


def notify(message: str) -> None:
    script = 'on run argv\ndisplay notification (item 1 of argv) with title "遗迹探险" sound name "Glass"\nend run'
    try:
        subprocess.run(["osascript", "-e", script, message], capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="遗迹探险刷图鉴（停在大厅或一轮中间都能启动）")
    parser.add_argument("--stop-at", type=int, default=None, help="火把剩到这个数就停（每轮打完回大厅时检查）")
    parser.add_argument("--rounds", type=int, default=0, help="最多打几轮；0 = 不限")
    parser.add_argument("--gold-margin", type=int, default=0, help="金/红档要超过纪录多少才撤离")
    parser.add_argument("--purple-margin", type=int, default=300, help="紫档要超过纪录多少才撤离")
    parser.add_argument("--blue-margin", type=int, default=100, help="蓝档及以下要超过纪录多少才撤离")
    parser.add_argument("--tap-delay", type=float, default=1.0,
                        help="每次点击前随机多等 0 到这么多秒；0 = 不等")
    parser.add_argument("--adb", default=None)
    parser.add_argument("--serial", default=None)
    parser.add_argument("--ocr-helper", default=str(DEFAULT_OCR_HELPER))
    parser.add_argument("--shot-dir", default=str(DEFAULT_SHOT_DIR), help="截图保存位置")
    parser.add_argument("--save-shots", action="store_true", help="每个宝藏/buff/怪物都留一张截图")
    parser.add_argument("--replay", nargs="+", metavar="PNG", help="只识别这些截图并打印结果，不连模拟器")
    args = parser.parse_args()

    if not Path(args.ocr_helper).is_file():
        print("找不到文字识别程序，请先运行 install.command", file=sys.stderr)
        return 2
    if args.replay:
        return replay(args.ocr_helper, args.replay)
    if args.stop_at is None:
        answer = input("火把剩多少停？（直接回车 = 用到 0）：").strip() if sys.stdin.isatty() else ""
        if answer and not answer.isdigit():
            print("请填整数", file=sys.stderr)
            return 2
        args.stop_at = int(answer or 0)
    if min(args.stop_at, args.rounds, args.gold_margin, args.purple_margin, args.blue_margin) < 0:
        parser.error("数值不能是负数")
    if not 0 <= args.tap_delay <= 60:
        parser.error("--tap-delay 要在 0 到 60 秒之间")

    from mumu_fishing_clicker import get_device, resolve_adb
    explorer = None
    try:
        adb = resolve_adb(args.adb)
        explorer = Explorer(adb, get_device(adb, args.serial), args)
        signal.signal(signal.SIGINT, explorer.request_finish)
        signal.signal(signal.SIGUSR1, explorer.request_finish)
        explorer.run()
    except StopRun as stop:
        print(f"停止：{stop}", flush=True)
        if stop.needs_attention and explorer is not None and explorer.frame is not None:
            print(f"截图：{explorer.save_shot('stopped')}", flush=True)
        notify(str(stop))
        code = 1 if stop.needs_attention else 0
    except KeyboardInterrupt:
        print("已立刻停止", flush=True)
        code = 0
    except Exception as exc:
        print(f"运行失败：{exc}", file=sys.stderr, flush=True)
        notify(f"运行失败：{exc}")
        code = 2
    if explorer is not None:
        print(f"共 {explorer.rounds} 轮，剩余火把 {explorer.torches}；撤离保住的纪录："
              + ("；".join(explorer.new_records) or "无"), flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
