"""Local per-run diagnostics. No network access or extra desktop capture."""
from __future__ import annotations

from collections import Counter, deque
from datetime import datetime
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import traceback
import zipfile

import config

BUILD = "2026.12.19-r4"
_current = None


def text_log(path):
    handler = RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3,
                                  encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s.%(msecs)03d [%(name)s] %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    return handler


def _now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _atomic(path, data):
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def active():
    return _current is not None


def event(kind, **data):
    session = _current
    if session:
        session.record(kind, **data)


def evidence(tag, frame, *, category="", report=None):
    """Only rotate files created by this run. Older debug files stay untouched."""
    from bot.imgio import imwrite_unicode
    session = _current
    root = session.folder / "screens" if session else Path(config.DEBUG_DIR)
    path = root / category / f"{datetime.now():%Y%m%d_%H%M%S_%f}_{tag}.png"
    try:
        if not imwrite_unicode(path, frame):
            event("image_failed", tag=tag)
            return
        if session:
            session.images.append(path)
            while len(session.images) > 24:
                old = session.images.popleft()
                old.unlink(missing_ok=True)
                old.with_suffix(".txt").unlink(missing_ok=True)
            event("image", path=path.relative_to(session.folder).as_posix())
        if report:
            report(path.with_suffix(".txt"))
    except Exception as exc:
        event("image_failed", tag=tag, reason=str(exc))


class Session(logging.Handler):
    def __init__(self, mode):
        super().__init__(logging.INFO)
        self.root = Path(config.DEBUG_DIR)
        self.id = f"{datetime.now():%Y%m%d_%H%M%S_%f}_{os.getpid()}"
        self.folder = self.root / "sessions" / self.id
        self.folder.mkdir(parents=True)
        self.file = RotatingFileHandler(self.folder / "trace.jsonl", maxBytes=4_000_000,
                                        backupCount=2, encoding="utf-8")
        self.mode = mode
        self.started = _now()
        self.clock = self.changed = time.monotonic()
        self.context = dict(state="STARTING", runs_done=0, floor=None)
        self.last = deque(maxlen=300)
        self.images = deque()
        self.issues = deque(maxlen=12)
        self.counts = Counter()
        self.states = Counter()
        self.last_activity = None
        self.sequence = 0
        self.error = None
        self.status = "running"
        self.context["pid"] = os.getpid()
        self.quit = threading.Event()
        self.pulse = threading.Thread(target=self._heartbeat, daemon=True, name="diagnostics")

    def _heartbeat(self):
        while not self.quit.wait(15):
            self.record("heartbeat")

    def emit(self, record):
        try:
            self.record("log", level=record.levelname, source=record.name,
                        line=record.lineno, message=record.getMessage(),
                        **({"exception": logging.Formatter().formatException(record.exc_info)}
                           if record.exc_info else {}))
        except Exception:
            self.handleError(record)

    def record(self, kind, **data):
        with self.lock:
            if self.quit.is_set():
                return
            now = time.monotonic()
            if kind == "state":
                data["previous"] = self.context["state"]
                data["previous_seconds"] = round(now - self.changed, 2)
                self.changed = now
                self.states[data["state"]] += 1
            for k in ("state", "floor", "runs_done", "resolution", "origin", "paused", "detector", "stop_reason"):
                if k in data:
                    self.context[k] = data[k]
            self.sequence += 1
            row = dict(at=_now(), seq=self.sequence, kind=kind, state_seconds=round(now-self.changed, 2),
                       **self.context)
            row.update(data)
            if kind in ("state", "input", "progress", "completed", "recovery"):
                self.last_activity = row
            self.counts[kind] += 1
            level = data.get("level")
            if level in ("WARNING", "ERROR", "CRITICAL"):
                self.counts[level] += 1
                self.issues.append(row)
            line = json.dumps(row, ensure_ascii=False, default=str)
            self.last.append(line)
            self.file.emit(logging.LogRecord("trace", logging.INFO, "", 0, line, (), None))
            if (kind in ("start", "state", "heartbeat", "failure", "finish", "pause", "completed")
                    or level in ("ERROR", "CRITICAL")):
                self.snapshot(row["at"])

    def snapshot(self, stamp):
        info = dict(session=self.id, build=BUILD, mode=self.mode, started=self.started,
                    updated=stamp, seconds=round(time.monotonic()-self.clock, 1),
                    status=self.status, python=sys.version.split()[0], frozen=bool(getattr(sys, "frozen", False)),
                    **self.context, counts=dict(self.counts), error=self.error,
                    recent_issues=list(self.issues), last_sequence=self.sequence,
                    state_visits=dict(self.states), state_seconds=round(time.monotonic()-self.changed, 2),
                    last_activity=self.last_activity)
        try:
            _atomic(self.folder / "summary.json", info)
            _atomic(self.root / "latest.json", info)
        except OSError:
            pass  # the append-only trace remains available

    def failure(self, exc, screen=None):
        self.status = "error"
        self.error = dict(type=type(exc).__name__, message=str(exc),
                          traceback="".join(traceback.format_exception(exc)))
        self.record("failure", **self.error)
        frame = getattr(screen, "_last_frame", None)
        if config.DEBUG and frame is not None:
            evidence("error", frame)

    def finish(self):
        logging.getLogger().removeHandler(self)
        if self.status != "error":
            self.status = "stopped"
            self.context.setdefault("stop_reason", "normal_exit")
        else:
            self.context.setdefault("stop_reason", "exception")
        with self.lock:
            self.record("finish")
            self.quit.set()
            self.file.close()
        self.close()
        tmp = self.folder / "diagnostic.tmp"
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.write(self.folder / "summary.json", "summary.json")
            z.writestr("recent.jsonl", "\n".join(self.last) + "\n")
            # 여러 판의 경고를 상태별로 세려면 마지막 300건으로는 부족하다.
            for name in ("trace.jsonl.2", "trace.jsonl.1", "trace.jsonl"):
                if (self.folder / name).is_file():
                    z.write(self.folder / name, name)
            for path in list(self.images)[-4:]:
                for item in (path, path.with_suffix(".txt")):
                    if item.is_file():
                        z.write(item, item.relative_to(self.folder).as_posix())
        if self.error:
            copy = self.folder / "failure.tmp"
            shutil.copyfile(tmp, copy)
            copy.replace(self.root / "최근오류.zip")
        tmp.replace(self.root / "최근진단.zip")
        return "최근오류.zip" if self.error else "최근진단.zip"


def start(mode):
    global _current
    try:
        session = Session(mode)
        _current = session
        logging.getLogger().addHandler(session)
        session.record("start", build=BUILD, mode=mode, max_runs=config.MAX_RUNS)
        session.pulse.start()
        logging.getLogger("app").info("진단 시작 %s | %s | %s", session.id, mode, BUILD)
    except OSError as exc:
        logging.getLogger("app").warning("진단 기록 시작 실패: %s", exc)


def failure(exc, screen=None):
    if _current:
        _current.failure(exc, screen)


def finish():
    global _current
    session, _current = _current, None
    if session:
        try:
            return session.finish()
        except (OSError, zipfile.BadZipFile) as exc:
            logging.getLogger("app").warning("진단 묶음 저장 실패: %s", exc)
