"""실행 한 번의 진단 기록. 게임 영역 화면만 저장하고 외부로 보내지 않는다.

  bot.log                       사람이 읽는 한 줄 기록: 시각 | 등급 | 코드 | 위치 | 내용
  debug/latest.json             지금 상태
  debug/sessions/<실행>/
    trace.jsonl                 모든 사건 (한 줄에 하나)
    summary.json                요약
    report.md                   종료 보고서 (단계별 시간, 코드별 발생과 해결)
    incidents/<순번>/           경고·오류의 직전·당시·직후 사진
  debug/최근보고서.md, 최근진단.zip, 최근오류.zip
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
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
from bot import codes

BUILD = "2026.12.26-r23"
TRACES = ("trace.jsonl.2", "trace.jsonl.1", "trace.jsonl")      # 오래된 것부터
SCHEMA = 2
ISSUE_LEVELS = ("WARNING", "ERROR", "CRITICAL")
INCIDENTS_PER_CODE = 8          # 한 가지 문제가 사진 보관 자리를 다 차지하지 않게
GRADE = {"DEBUG": "상세", "INFO": "정보", "NOTICE": "안내", "WARNING": "경고", "ERROR": "오류", "CRITICAL": "중단"}
_current = None


def location() -> str:
    """'2판 3층 지도' — 로그 한 줄만 봐도 어디서 생긴 일인지 알 수 있게."""
    session = _current
    if session is None:
        return "-"
    c = session.context
    return " ".join(p for p in (f"{c['runs_done'] + 1}판", f"{c['floor']}층" if c.get("floor") else "",
                                c.get("stage") or c["state"]) if p)


class LineFormatter(logging.Formatter):
    def format(self, record):
        stamp = datetime.fromtimestamp(record.created)
        head = (f"{stamp:%Y-%m-%d %H:%M:%S}.{int(record.msecs):03d} | {GRADE.get(record.levelname, record.levelname)} | "
                f"{getattr(record, 'code', None) or record.name:<10} | {location()}")
        text = f"{head} | {record.getMessage()}"
        if record.exc_info:
            text += "\n" + self.formatException(record.exc_info)
        return text


def text_log(path):
    handler = RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3, encoding="utf-8", delay=True)
    handler.setFormatter(LineFormatter())
    return handler


def _now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _atomic(path, data):
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def active():
    return _current is not None


def status() -> dict:
    """실행기 화면 표시용 현재 상태."""
    session = _current
    return session.brief() if session is not None else {}


def watch_game(runner):
    if _current is not None and _current.watch is None:
        from bot.frame_watch import FrameWatch
        watch = FrameWatch(runner, _current)
        _current.watch = watch
        watch.start()


def event(kind, **data):
    session = _current
    if session:
        session.record(kind, **data)


def evidence(tag, frame, *, category="", report=None):
    """이번 실행이 만든 파일만 순환 저장한다. 이전 디버그 파일은 건드리지 않는다."""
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


@dataclass
class CodeStat:
    """코드 하나의 발생과 해결. 해결 = 그 뒤에 다음 단계로 실제로 나아감."""
    count: int = 0
    solved: int = 0
    seconds: float = 0.0
    first: str = ""
    last: str = ""
    waiting: list[float] = field(default_factory=list)
    places: Counter = field(default_factory=Counter)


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
        self.clock = self.changed = self.stage_changed = time.monotonic()
        self.context = dict(state="STARTING", stage=None, runs_done=0, defeats=0, floor=None)
        self.last = deque(maxlen=300)
        self.images = deque()
        self.watch = None
        self.issues = deque(maxlen=12)
        self.counts = Counter()
        self.states = Counter()
        self.codes: defaultdict[str, CodeStat] = defaultdict(CodeStat)
        self.shots = Counter()
        self.stage_seconds = Counter()
        self.runs: list[dict] = []
        self.plans: list[dict] = []
        self.nodes = Counter()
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
            extra = {}
            if getattr(record, "code", None):
                extra["code"] = record.code
                if getattr(record, "data", None):
                    extra["data"] = record.data
            if record.exc_info:
                extra["exception"] = logging.Formatter().formatException(record.exc_info)
            self.record("log", level=record.levelname, source=record.name,
                        line=record.lineno, message=record.getMessage(), **extra)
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
            elif kind == "stage":
                self._advance(now, data)
            elif kind == "run":
                self._run(now, data)
            elif kind == "plan":
                self.plans.append({k: data.get(k) for k in ("floor", "nodes", "inferred", "events", "complete", "scan")})
            elif kind == "node":
                self.nodes["planned" if data.get("planned") else "adjacent"] += 1
            for k in ("state", "stage", "floor", "runs_done", "defeats", "resolution", "origin", "paused",
                      "detector", "stop_reason"):
                if k in data:
                    self.context[k] = data[k]
            self.sequence += 1
            row = dict(at=_now(), seq=self.sequence, kind=kind, state_seconds=round(now-self.changed, 2),
                       **self.context)
            row.update(data)
            if kind in ("state", "input", "progress", "completed", "recovery", "node"):
                self.last_activity = row
            self.counts[kind] += 1
            level = data.get("level")
            if level in ISSUE_LEVELS or level == "NOTICE":
                self.counts[level] += 1
            if data.get("code") and kind in ("log", "failure"):
                stat = self.codes[data["code"]]
                stat.count += 1
                stat.first, stat.last = stat.first or row["at"], row["at"]
                stat.waiting.append(now)
                stat.places[location()] += 1
            if level in ISSUE_LEVELS:
                self.issues.append(row)
            # 안내 등급이라도 data에 photo=True를 주면 전후 사진을 남긴다 (정상일 수도 있어 경고로 세지 않는 일).
            photo = kind == "log" and (data.get("data") or {}).get("photo")
            if self.watch and (level in ISSUE_LEVELS or kind == "failure" or photo):
                key = data.get("code") or data.get("source") or kind
                self.shots[key] += 1
                if self.shots[key] <= INCIDENTS_PER_CODE or kind == "failure":
                    row["incident"] = f"incidents/{self.sequence:08d}"
                    self.watch.request(now, row.copy())
            line = json.dumps(row, ensure_ascii=False, default=str)
            self.last.append(line)
            self.file.emit(logging.LogRecord("trace", logging.INFO, "", 0, line, (), None))
            if (kind in ("start", "state", "heartbeat", "failure", "finish", "pause", "completed")
                    or level in ("ERROR", "CRITICAL")):
                self.snapshot(row["at"])

    def _advance(self, now, data):
        """새 단계 진입 = 진행. 열려 있던 경고는 여기서 해결로 친다."""
        previous = self.context.get("stage")
        spent = now - self.stage_changed
        if previous:
            self.stage_seconds[previous] += spent
        self.stage_changed = now
        data["previous_stage"], data["previous_stage_seconds"] = previous, round(spent, 1)
        for stat in self.codes.values():
            stat.solved += len(stat.waiting)
            stat.seconds += sum(now - t for t in stat.waiting)
            stat.waiting.clear()

    def _run(self, now, data):
        what = data["what"]
        if what in ("start", "resume"):
            if self.runs and "result" not in self.runs[-1]:
                self.runs[-1].update(result="중단", seconds=round(now - self.runs[-1]["_t"], 1))
            self.runs.append(dict(_t=now, at=_now(), partial=what == "resume", floors=[]))
        elif self.runs and "result" not in self.runs[-1]:
            entry = self.runs[-1]
            if what == "floor":
                entry["floors"].append([data["floor"], round(now - entry["_t"], 1)])
            else:
                entry.update(result="완료" if what == "completed" else "패배", seconds=round(now - entry["_t"], 1))

    def code_table(self) -> list[dict]:
        order = {"9": 0, "3": 1, "2": 2, "1": 3}
        rows = []
        for code, s in self.codes.items():
            info = codes.CODES.get(code)
            rows.append(dict(code=code, title=info.title if info else "", grade=info.grade if info else "",
                             count=s.count, solved=s.solved, open=len(s.waiting),
                             average_seconds=round(s.seconds / s.solved, 1) if s.solved else None,
                             first=s.first, last=s.last, places=dict(s.places.most_common(3))))
        return sorted(rows, key=lambda r: (order.get(r["code"][4:5], 9), -r["count"], r["code"]))

    def stage_table(self) -> dict[str, float]:
        table = Counter(self.stage_seconds)
        if self.context.get("stage"):
            table[self.context["stage"]] += time.monotonic() - self.stage_changed
        return {k: round(v, 1) for k, v in table.most_common()}

    def run_table(self) -> list[dict]:
        return [{k: v for k, v in r.items() if k != "_t"} for r in self.runs]

    def brief(self) -> dict:
        with self.lock:
            return dict(runs_done=self.context["runs_done"], defeats=self.context["defeats"],
                        floor=self.context.get("floor"), stage=self.context.get("stage"),
                        warnings=self.counts["WARNING"], errors=self.counts["ERROR"] + self.counts["CRITICAL"])

    def snapshot(self, stamp):
        info = dict(schema=SCHEMA, session=self.id, build=BUILD, mode=self.mode, started=self.started,
                    updated=stamp, seconds=round(time.monotonic()-self.clock, 1),
                    status=self.status, python=sys.version.split()[0], frozen=bool(getattr(sys, "frozen", False)),
                    **self.context, counts=dict(self.counts), error=self.error,
                    codes=self.code_table(), stages=self.stage_table(), runs=self.run_table(),
                    plans=self.plans[-40:], nodes=dict(self.nodes),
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
        self.error = dict(code=getattr(exc, "code", None) or "SYS-999", type=type(exc).__name__, message=str(exc),
                          traceback="".join(traceback.format_exception(exc)))
        self.record("failure", **self.error)
        frame = getattr(screen, "_last_frame", None)
        if config.DEBUG and frame is not None:
            evidence("error", frame)

    def finish(self):
        logging.getLogger().removeHandler(self)
        if self.watch:
            self.watch.stop()
        if self.status != "error":
            self.status = "stopped"
            self.context.setdefault("stop_reason", "normal_exit")
        else:
            self.context["stop_reason"] = "exception"
        with self.lock:
            self.record("finish")
            self.quit.set()
            self.file.close()
        self.close()
        self._report()
        tmp = self.folder / "diagnostic.tmp"
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.write(self.folder / "summary.json", "summary.json")
            if (self.folder / "report.md").is_file():
                z.write(self.folder / "report.md", "report.md")
            z.writestr("recent.jsonl", "\n".join(self.last) + "\n")
            for name in TRACES:         # 마지막 300건으로는 여러 판의 경고를 셀 수 없다
                if (self.folder / name).is_file():
                    z.write(self.folder / name, name)
            for folder in sorted((self.folder / "incidents").glob("[0-9]*"))[-12:]:
                for item in folder.iterdir():
                    if item.is_file():
                        z.write(item, item.relative_to(self.folder).as_posix())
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

    def _report(self):
        from bot import report
        try:
            text = report.build(json.loads((self.folder / "summary.json").read_text(encoding="utf-8")))
            (self.folder / "report.md").write_text(text, encoding="utf-8")
            (self.root / "최근보고서.md").write_text(text, encoding="utf-8")
        except (OSError, ValueError, KeyError) as exc:
            logging.getLogger("app").info("종료 보고서 저장 실패: %s", exc)


def start(mode):
    global _current
    try:
        session = Session(mode)
        _current = session
        logging.getLogger().addHandler(session)
        session.record("start", schema=SCHEMA, build=BUILD, mode=mode, max_runs=config.MAX_RUNS)
        session.pulse.start()
        logging.getLogger("app").info("진단 시작 %s | %s | %s", session.id, mode, BUILD)
    except OSError as exc:
        codes.report("SYS-202", "%s", exc)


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
            codes.report("SYS-202", "진단 묶음: %s", exc)
