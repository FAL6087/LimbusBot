"""데스크톱 감시 실행기 — 사용자 데스크톱 세션에서 main.py를 띄우고 플래그 파일로 안전 재시작/종료.

사용법 (게임 창을 켠 상태에서 1회 실행):
    python tools/watch.py --mode normal --max-runs 2

신호 파일 (debug/ 아래):
    - restart.flag : 실행 중인 main.py를 stop.flag로 안전 종료 후 최신 코드로 재시작
    - halt.flag    : 실행 중인 main.py를 안전 종료 후 watch.py 자체도 종료
"""
from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402


class Watchdog:
    """main.py 자식 프로세스 생명주기 및 외부 재시작/종료 신호 관리."""

    def __init__(
        self,
        cmd: list[str],
        debug_dir: str | Path,
        log_path: str | Path | None = None,
        poll_interval: float = 0.5,
        stop_timeout: float = 6.0,
        cwd: str | Path | None = None,
    ) -> None:
        self.cmd = list(cmd)
        self.debug_dir = Path(debug_dir)
        self.log_path = Path(log_path) if log_path is not None else None
        self.poll_interval = poll_interval
        self.stop_timeout = stop_timeout
        self.cwd = str(cwd or ROOT)
        self.proc: subprocess.Popen | None = None

    @property
    def stop_flag(self) -> Path:
        return self.debug_dir / "stop.flag"

    @property
    def restart_flag(self) -> Path:
        return self.debug_dir / "restart.flag"

    @property
    def halt_flag(self) -> Path:
        return self.debug_dir / "halt.flag"

    def _log(self, msg: str) -> None:
        now = datetime.now()
        ts = f"{now:%H:%M:%S}.{now.microsecond // 1000:03d}"
        print(f"{now:%H:%M:%S} [watch] {msg}", flush=True)
        if self.log_path is not None:
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as f:
                    f.write(f"{ts} [watch] {msg}\n")
            except OSError:
                pass

    @staticmethod
    def _unlink(path: Path) -> None:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass

    def _clear_flags(self) -> None:
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        for p in (self.stop_flag, self.restart_flag, self.halt_flag):
            self._unlink(p)

    def start(self) -> None:
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        self._unlink(self.stop_flag)
        self.proc = subprocess.Popen(self.cmd, cwd=self.cwd)
        self._log(f"main.py 시작 (pid={self.proc.pid})")

    def stop_child(self) -> None:
        proc = self.proc
        if proc is None:
            self._unlink(self.stop_flag)
            return
        try:
            if proc.poll() is None:
                self.debug_dir.mkdir(parents=True, exist_ok=True)
                self.stop_flag.write_text(str(time.time()), encoding="utf-8")
                try:
                    proc.wait(timeout=self.stop_timeout)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
        finally:
            self.proc = None
            self._unlink(self.stop_flag)

    def step(self) -> bool:
        if self.halt_flag.exists():
            self._log("halt.flag 감지 → 종료")
            self.stop_child()
            self._unlink(self.halt_flag)
            return False

        if self.restart_flag.exists():
            self._log("restart.flag 감지 → 안전 종료 후 재시작")
            self.stop_child()
            self._unlink(self.restart_flag)
            self.start()
            return True

        if self.proc is not None:
            code = self.proc.poll()
            if code is not None:
                self.proc = None
                self._log(
                    f"main.py 종료 (code={code}) — 대기 중 "
                    "(debug/restart.flag 생성 시 재시작, Ctrl+C 종료)"
                )
        return True

    def run(self) -> None:
        self._clear_flags()
        self.start()
        try:
            while self.step():
                time.sleep(self.poll_interval)
        except KeyboardInterrupt:
            self._log("사용자 중단(Ctrl+C)")
        finally:
            self.stop_child()


def main() -> None:
    cmd = [sys.executable, str(ROOT / "main.py"), *sys.argv[1:]]
    Watchdog(cmd, debug_dir=config.DEBUG_DIR, log_path=ROOT / "bot.log", cwd=ROOT).run()


if __name__ == "__main__":
    main()
