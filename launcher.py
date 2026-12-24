"""Mirror Helper 실행기 및 Tk 상태 표시."""
from __future__ import annotations

import logging
import os
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

BASE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
if getattr(sys, "frozen", False):
    os.chdir(BASE)

import config
from bot import codes, diagnostics

if not getattr(sys, "frozen", False) or (BASE / "templates" / "elements.json").is_file():
    config.TEMPLATE_DIR = BASE / "templates"
if getattr(sys, "frozen", False):
    config.LEARNED_DIR = BASE / "learned_templates"
config.DEBUG_DIR = BASE / "debug"

BG, PANEL, BORDER = "#0A1219", "#0F1A22", "#294652"
EDGE, ACTIVE, FG, MUTED = "#54878A", "#1E3D42", "#E5E5E5", "#9BABAF"
GOLD, AMBER = "#7A5E2B", "#C49B4E"
COLORS = {"error": "#E06C65", "idle": "#E5B84B", "running": "#76C876"}
MODES = {
    "normal": ("노말 거던", "화상 편성으로 노말 테마팩을 진행합니다."),
    "hard": ("하드 거던", "화상 편성으로 하드 테마팩을 진행합니다."),
    "hole": ("구멍런", "파우스트 구멍으로 5층까지 진행합니다."),
    "double_hole": ("쌍구멍런", "파우스트와 뫼르소의 구멍으로 하드 5층을 진행합니다."),
}
FONT = "맑은 고딕"


def clipped(canvas, x, y, width, height, fill, outline, cut=9):
    return canvas.create_polygon(
        x + cut, y, x + width - cut, y, x + width, y + cut,
        x + width, y + height - cut, x + width - cut, y + height,
        x + cut, y + height, x, y + height - cut, x, y + cut,
        fill=fill, outline=outline,
    )


def panel(parent, **kwargs):
    canvas = tk.Canvas(parent, bg=BG, highlightthickness=0, **kwargs)

    def draw(event):
        canvas.delete("border")
        border = clipped(canvas, 1, 1, event.width - 3, event.height - 3, PANEL, EDGE, 14)
        canvas.addtag_withtag("border", border)
        canvas.tag_lower("border")

    canvas.bind("<Configure>", draw)
    return canvas


class Action(tk.Canvas):
    def __init__(self, parent, text, command, width, primary=False):
        super().__init__(parent, width=width, height=43, bg=PANEL, highlightthickness=0,
                         takefocus=True)
        self.text, self.command, self.primary = text, command, primary
        self.enabled = True
        self.hovered = False
        self.bind("<Configure>", lambda event: self.redraw())
        self.bind("<Enter>", lambda event: self.hover(True))
        self.bind("<Leave>", lambda event: self.hover(False))
        for event in ("<FocusIn>", "<FocusOut>"):
            self.bind(event, lambda _: self.redraw())
        for event in ("<Button-1>", "<Return>", "<space>"):
            self.bind(event, self.invoke)

    def invoke(self, event):
        if self.enabled:
            self.command()

    def hover(self, hovered):
        self.hovered = hovered
        self.redraw()

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.configure(takefocus=enabled, cursor="hand2" if enabled else "")
        self.redraw()

    def redraw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 20 or height < 20:
            return
        fill = GOLD if self.primary else BG
        outline = AMBER if self.primary else EDGE
        if not self.enabled:
            fill, outline = "#28302D" if self.primary else PANEL, BORDER
        elif self.hovered or self.focus_get() == self:
            fill = "#977238" if self.primary else ACTIVE
            outline = "#E5B84B" if self.primary else "#78B9B6"
        clipped(self, 1, 1, width - 3, height - 3, fill, outline)
        self.create_text(width / 2, height / 2, text=self.text, font=(FONT, 12, "bold"),
                         fill=FG if self.enabled else MUTED)


class QHandler(logging.Handler):
    def __init__(self, messages):
        super().__init__()
        self.messages = messages

    def emit(self, record):
        self.messages.put(("log", (record.levelno, self.format(record))))


class ScreenFormatter(logging.Formatter):
    """실행기 로그 창: 시각  [코드] 내용"""

    def format(self, record):
        code = getattr(record, "code", None)
        return (f"{time.strftime('%H:%M:%S', time.localtime(record.created))}  "
                + (f"[{code}] " if code else "") + record.getMessage())


def error_reason(exc):
    if isinstance(exc, codes.BotError):
        detail = f" ({exc.detail})" if exc.detail else ""
        return f"{exc.info.title}{detail}. {exc.info.guide}".strip() + f" [{exc.code}]"
    message = str(exc).strip()
    if "창을 찾을 수 없" in message:
        return "게임 창을 찾을 수 없어 실행을 중단했습니다."
    if isinstance(exc, ModuleNotFoundError):
        return f"실행 모듈을 불러올 수 없습니다. ({exc.name})"
    if isinstance(exc, KeyError) and exc.args and "템플릿" in str(exc.args[0]):
        return str(exc.args[0])
    return message or f"{type(exc).__name__} 예외로 실행을 중단했습니다."


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.runner = None
        self.thread = None
        self.cancel = threading.Event()
        self.messages = queue.Queue()
        self.mode = "normal"
        self.phase = "idle"
        self.reason = ""
        self.started = None
        self.elapsed = 0
        root.title("Mirror Helper")
        root.geometry("1152x768")
        root.minsize(1000, 620)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after_idle(self._dark_title_bar)
        self._layout()

        self.handler = QHandler(self.messages)
        self.handler.setFormatter(ScreenFormatter())
        self.file_handler = diagnostics.text_log(BASE / "bot.log")
        logger = logging.getLogger()
        self.previous_level = logger.level
        logger.setLevel(logging.INFO)
        logger.addHandler(self.handler)
        logger.addHandler(self.file_handler)
        self._append(logging.INFO, f"{time.strftime('%H:%M:%S')}  매크로 준비 완료")
        self._append(logging.INFO, f"{time.strftime('%H:%M:%S')}  실행 대기 중")
        self.render_status()
        self.poll()

    def _dark_title_bar(self):
        if sys.platform != "win32":
            return
        from ctypes import byref, c_int, sizeof, windll
        from ctypes.wintypes import HWND

        hwnd = HWND(int(self.root.frame(), 0))
        dark = c_int(1)
        windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, byref(dark), sizeof(dark))

    def _label(self, parent, text="", size=12, color=FG, bold=False, **kwargs):
        return tk.Label(parent, text=text, bg=PANEL, fg=color,
                        font=(FONT, size, "bold" if bold else "normal"), **kwargs)

    def _layout(self):
        banner = tk.Canvas(self.root, height=40, bg=BG, highlightthickness=0)
        banner.pack(fill="x", padx=8)
        banner.create_line(12, 27, 24, 27, 35, 14, 50, 14, fill=EDGE, width=2)
        for x, y in ((12, 27), (50, 14)):
            banner.create_oval(x-3, y-3, x+3, y+3, outline=EDGE)
        banner.create_text(64, 20, text="림버스 거던 매크로", anchor="w", fill=FG,
                           font=(FONT, 14, "bold"))
        banner.bind("<Configure>", lambda e: self._banner_line(banner, e.width))

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        side = panel(body, width=244)
        side.pack(side="left", fill="y", padx=(0, 9))
        main = panel(body)
        main.pack(side="left", fill="both", expand=True)
        left = tk.Frame(side, bg=PANEL)
        left.place(x=13, y=12, relwidth=1, width=-26, relheight=1, height=-24)
        right = tk.Frame(main, bg=PANEL)
        right.place(x=16, y=13, relwidth=1, width=-32, relheight=1, height=-26)

        self._label(left, "매크로", 23, bold=True).pack(anchor="w", padx=5)
        self._rule(left).pack(fill="x", pady=(4, 12))
        search_box = tk.Frame(left, bg=BG, highlightbackground=EDGE, highlightthickness=1)
        search_box.pack(fill="x", padx=3)
        tk.Label(search_box, text="⌕", font=(FONT, 16), bg=BG, fg=MUTED).pack(side="left", padx=8)
        self.search = tk.StringVar()
        self.search_entry = tk.Entry(search_box, textvariable=self.search, bg=BG, fg=MUTED,
                                     insertbackground=FG, relief="flat", font=(FONT, 11))
        self.search_entry.pack(side="left", fill="x", expand=True, padx=(0, 5), pady=7)
        self.search_entry.insert(0, "매크로 검색")
        self.search_entry.bind("<FocusIn>", self._clear_placeholder)
        self.search_entry.bind("<FocusOut>", self._restore_placeholder)
        self.mode_list = tk.Frame(left, bg=PANEL)
        self.mode_list.pack(fill="x", pady=10)
        self.search.trace_add("write", lambda *_: self._draw_modes())
        Action(left, "＋ 매크로 추가", self.show_presets, 210).pack(side="bottom", fill="x", pady=(0, 7))

        self.heading = self._label(right, "", 25, bold=True)
        self.heading.pack(anchor="w", padx=6)
        self._rule(right).pack(fill="x", pady=(5, 10))
        controls = tk.Frame(right, bg=PANEL)
        controls.pack(fill="x")
        self.start_button = Action(controls, "▶ 시작", self.start, 100, primary=True)
        self.pause_button = Action(controls, "Ⅱ 일시정지  F9", self.pause, 134)
        self.stop_button = Action(controls, "■ 정지  F10", self.stop, 109)
        for button in (self.start_button, self.pause_button, self.stop_button):
            button.pack(side="left", padx=(0, 6))
        self.status = tk.Canvas(controls, width=182, height=79, bg=PANEL, highlightthickness=0)
        self.status.pack(side="right")
        self.clock = tk.Canvas(controls, width=120, height=79, bg=PANEL, highlightthickness=0)
        self.clock.pack(side="right", padx=6)
        clipped(self.clock, 1, 1, 117, 76, BG, EDGE)
        self.clock.create_text(12, 17, anchor="w", text="소모 시간", font=(FONT, 10), fill=FG)
        self.clock_value = self.clock.create_text(60, 49, text="00:00:00", fill="#F0CAA1",
                                                  font=("Consolas", 18, "bold"))
        self.notice = self._label(right, "", 12, anchor="w")
        self.notice.pack(fill="x", padx=5, pady=(3, 0))
        self.notice.bind("<Configure>", lambda e: self.notice.configure(wraplength=e.width - 6))
        self.description = self._label(right, "", 9, MUTED, anchor="w")
        self.description.pack(fill="x", padx=5, pady=(2, 9))
        self._rule(right).pack(fill="x")
        self._label(right, "실행 로그", 19, bold=True).pack(anchor="w", padx=6, pady=(8, 0))
        self._rule(right).pack(fill="x", pady=(2, 8))
        log_frame = panel(right)
        log_frame.pack(fill="both", expand=True, pady=(0, 2))
        log_inner = tk.Frame(log_frame, bg=PANEL)
        log_inner.place(x=12, y=10, relwidth=1, width=-24, relheight=1, height=-20)
        self.logbox = tk.Text(log_inner, wrap="word", state="disabled", bg=PANEL, fg=FG,
                              font=(FONT, 11), bd=0, padx=8, pady=4, selectbackground=ACTIVE)
        self.logbox.pack(side="left", fill="both", expand=True)
        style = ttk.Style(log_inner)
        style.theme_use("clam")
        style.configure("Log.Vertical.TScrollbar", background=ACTIVE, troughcolor=BG,
                        bordercolor=PANEL, lightcolor=ACTIVE, darkcolor=ACTIVE,
                        arrowcolor=MUTED, arrowsize=9, width=9)
        scroll = ttk.Scrollbar(log_inner, style="Log.Vertical.TScrollbar", command=self.logbox.yview)
        scroll.pack(side="right", fill="y")
        self.logbox.configure(yscrollcommand=scroll.set)
        self.logbox.tag_configure("problem", foreground="#F48E85")
        self.select_mode(self.mode)

    @staticmethod
    def _banner_line(canvas, width):
        canvas.delete("rule")
        canvas.create_line(0, 37, int(width * .66), 37, int(width * .67), 30,
                           width, 30, fill=BORDER, tags="rule")

    @staticmethod
    def _rule(parent):
        line = tk.Canvas(parent, height=6, bg=PANEL, highlightthickness=0)
        line.bind("<Configure>", lambda e: (
            line.delete("all"),
            line.create_line(0, 4, 60, 4, 67, 1, e.width, 1, fill=EDGE),
            line.create_line(0, 4, 45, 4, fill=EDGE, width=3)))
        return line

    def _clear_placeholder(self, event):
        if self.search.get() == "매크로 검색":
            self.search.set("")
        self.search_entry.configure(fg=FG)

    def _restore_placeholder(self, event):
        if not self.search.get():
            self.search.set("매크로 검색")
            self.search_entry.configure(fg=MUTED)

    def _draw_modes(self):
        query = self.search.get().strip().casefold().replace(" ", "")
        if query == "매크로검색":
            query = ""
        for child in self.mode_list.winfo_children():
            child.destroy()
        for mode, (title, _) in MODES.items():
            if query not in title.replace(" ", "").casefold():
                continue
            selected = mode == self.mode
            item = tk.Button(self.mode_list, text=title, anchor="w", padx=12, pady=7,
                             font=(FONT, 14), bg=ACTIVE if selected else PANEL, fg=FG,
                             activebackground=ACTIVE, activeforeground=FG, bd=0,
                             highlightthickness=1, highlightbackground=EDGE if selected else PANEL,
                             command=lambda key=mode: self.select_mode(key))
            item.pack(fill="x", padx=3, pady=2)

    def select_mode(self, mode):
        if self.thread is not None:
            return
        self.mode = mode
        title, description = MODES[mode]
        self.heading.configure(text=title)
        self.description.configure(text=description)
        self._draw_modes()

    def show_presets(self):
        messagebox.showinfo("매크로 추가", "사용자 프리셋은 준비 중입니다. 왼쪽 목록에서 기본 매크로를 선택할 수 있습니다.",
                            parent=self.root)

    def render_status(self):
        phase = self.phase
        active = self.thread is not None
        self.start_button.set_enabled(not active)
        self.pause_button.text = "▶ 재개  F9" if phase == "paused" else "Ⅱ 일시정지  F9"
        self.pause_button.set_enabled(active and self.runner is not None and not self.cancel.is_set())
        self.stop_button.set_enabled(active and not self.cancel.is_set())
        title = MODES[self.mode][0]
        badges = {"idle": "대기 중", "starting": "시작 중", "running": "진행 중",
                  "paused": "일시정지", "stopping": "정지 중", "error": "오류 발생"}
        messages = {"idle": "게임을 켠 뒤 시작을 누르세요.", "starting": "게임 창과 템플릿을 확인하고 있습니다.",
                    "running": f"{title}을 실행 중입니다.", "paused": f"{title} 일시정지 중입니다.",
                    "stopping": "매크로를 정지하고 있습니다.", "error": self.reason}
        led = phase if phase in COLORS else "idle"
        self.notice.configure(text=messages[phase], fg=COLORS["error"] if phase == "error" else FG)
        self.status.delete("all")
        clipped(self.status, 1, 1, 179, 76, BG, EDGE)
        self.status.create_text(12, 15, text="실행 상태", anchor="w", fill=FG, font=(FONT, 10))
        for i, (key, label) in enumerate((("error", "오류"), ("idle", "대기"), ("running", "진행"))):
            x = 15 + i * 54
            color = COLORS[key] if key == led else "#37464A"
            self.status.create_oval(x-5, 31, x+5, 41, fill=color, outline="")
            self.status.create_text(x+10, 36, text=label, anchor="w", fill=color if key == led else MUTED,
                                    font=(FONT, 9))
        fill = {"error": "#3C292A", "idle": "#332E22", "running": "#1D362C"}[led]
        clipped(self.status, 8, 49, 165, 22, fill, BORDER, 5)
        self.status.create_text(90, 60, text=badges[phase], fill=COLORS[led], font=(FONT, 11, "bold"))

    def _append(self, level, line):
        if level >= logging.WARNING:
            stamp, message = line.split("  ", 1)
            label = "오류" if level >= logging.ERROR else "경고"
            line = f"{stamp}  [{label}] {message}"
        self.logbox.configure(state="normal")
        self.logbox.insert("end", line + "\n", "problem" if level >= logging.WARNING else ())
        if int(self.logbox.index("end-1c").split(".")[0]) > 2200:
            self.logbox.delete("1.0", "201.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def poll(self):
        for _ in range(250):
            try:
                kind, data = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self._append(*data)
            elif kind == "ready":
                if self.cancel.is_set():
                    data.stop()
                else:
                    self.runner = data
                    self.phase = "running"
                    # 캡처에 실행기 창이 들어가지 않도록 게임을 앞으로 보낸다.
                    self.root.iconify()
                self.ready.set()
                self.render_status()
            else:
                self._finish(data)
        if self.runner and self.phase in ("running", "paused"):
            phase = "paused" if self.runner.paused else "running"
            if self.phase != phase:
                self.phase = phase
                self.render_status()
            self._show_progress()
        elapsed = int(time.monotonic() - self.started) if self.started is not None else self.elapsed
        minutes, seconds = divmod(elapsed, 60)
        hours, minutes = divmod(minutes, 60)
        self.clock.itemconfigure(self.clock_value, text=f"{hours:02}:{minutes:02}:{seconds:02}")
        self.root.after(100, self.poll)

    def _show_progress(self):
        """설명 줄에 지금까지의 진행을 한 줄로 보여 준다."""
        info = diagnostics.status()
        if not info:
            return
        where = " ".join(p for p in (f"{info['floor']}층" if info["floor"] else "", info["stage"] or "") if p)
        parts = [f"완료 {info['runs_done']}판"]
        if info["defeats"]:
            parts.append(f"패배 {info['defeats']}판")
        parts += [where] if where else []
        parts += [f"경고 {info['warnings']}", f"오류 {info['errors']}"]
        text = "  ·  ".join(parts)
        if self.description.cget("text") != text:
            self.description.configure(text=text)

    def start(self):
        if self.thread is not None:
            return
        self.cancel.clear()
        self.ready = threading.Event()
        self.elapsed = 0
        self.started = time.monotonic()
        self.phase = "starting"
        self.thread = threading.Thread(target=self._run, args=(self.mode,), daemon=True)
        self.render_status()
        self.thread.start()

    def _run(self, mode):
        reason = ""
        runner = None
        try:
            diagnostics.start(mode)
            from bot import profiles
            from bot.runner import Runner
            profiles.use(mode)
            runner = Runner()
            self.messages.put(("ready", runner))
            self.ready.wait()
            if not self.cancel.is_set() and runner.running:
                logging.getLogger("app").info("%s 실행 시작", MODES[mode][0])
                runner.screen.focus()
                runner.loop()
        except Exception as exc:
            diagnostics.failure(exc, runner.screen if runner else None)
            reason = error_reason(exc)
            logging.getLogger("app").error("%s", reason)
            self.file_handler.handle(logging.LogRecord(
                "app", logging.ERROR, __file__, 0, "실행 실패 상세", (), sys.exc_info()))
        finally:
            if runner is not None:
                try:
                    runner.close()
                except Exception as exc:
                    if not reason:
                        diagnostics.failure(exc, runner.screen)
                        reason = error_reason(exc)
                        logging.getLogger("app").error("%s", reason)
            try:
                self.diagnostic_archive = diagnostics.finish()
            finally:
                self.messages.put(("done", reason))

    def _finish(self, reason):
        self.elapsed = int(time.monotonic() - self.started) if self.started is not None else self.elapsed
        self.started = None
        self.runner = self.thread = None
        self.phase = "error" if reason else "idle"
        self.reason = reason
        archive = getattr(self, "diagnostic_archive", None)
        if archive:
            self._append(logging.INFO, f"{time.strftime('%H:%M:%S')}  종료 보고서  debug/최근보고서.md")
            self._append(logging.INFO, f"{time.strftime('%H:%M:%S')}  진단 파일  debug/{archive}")
        self.root.deiconify()
        self.render_status()

    def pause(self):
        if self.runner and not self.cancel.is_set():
            self.runner.toggle_pause()

    def stop(self):
        if self.thread is None or self.cancel.is_set():
            return
        self.cancel.set()
        if self.runner and self.runner.running:
            self.runner.stop()
        self.phase = "stopping"
        self.render_status()

    def on_close(self):
        self.stop()
        if self.thread is not None:
            self.root.after(100, self.on_close)
            return
        from bot import ocr
        logger = logging.getLogger()
        for handler in (self.handler, self.file_handler):
            logger.removeHandler(handler)
            handler.close()
        logger.setLevel(self.previous_level)
        try:
            ocr._engine.close()
        finally:
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
