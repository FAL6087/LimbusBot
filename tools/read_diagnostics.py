"""Read a diagnostic ZIP or a session directory without accessing the game."""
import argparse
import json
from pathlib import Path
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TRACES = ("trace.jsonl.2", "trace.jsonl.1", "trace.jsonl")      # 오래된 것부터
DEBUG = Path(__file__).resolve().parents[1] / "debug"


def load(path):
    if path.is_dir():
        summary = json.loads((path / "summary.json").read_text(encoding="utf-8"))
        chunks = [(path / name).read_bytes() for name in TRACES if (path / name).is_file()]
        lines = b"".join(chunks).splitlines()
    else:
        with ZipFile(path) as z:
            summary = json.loads(z.read("summary.json"))
            names = [n for n in TRACES if n in z.namelist()] or ["recent.jsonl"]    # r11까지는 마지막 300건만
            lines = b"".join(z.read(n) for n in names).splitlines()
    rows = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except (UnicodeDecodeError, ValueError):
            continue  # the final line can be incomplete after a power loss
    # 종료 이벤트가 없는 기록은 원본을 보존하고 열람 시에만 보정한다.
    if summary.get("status") == "running" and path.is_dir():
        pid = str(summary.get("pid") or summary.get("session", "").split("_")[-1])
        if pid.isdecimal() and not process_alive(int(pid)):
            summary.update(status="interrupted", stop_reason="process_gone_without_finish")
        if rows:
            summary.update({key: rows[-1][key] for key in ("state", "floor", "runs_done", "state_seconds")
                            if key in rows[-1]})
            summary["updated"] = rows[-1]["at"]
    return summary, rows


def process_alive(pid):
    # Windows에서 os.kill(pid, 0)은 종료를 유발할 수 있으므로 조회 전용 핸들을 쓴다.
    if sys.platform != "win32" or not 0 < pid < 2**32:
        return True
    import _winapi
    try:
        handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    except OSError as exc:
        return exc.winerror != 87
    try:
        return _winapi.WaitForSingleObject(handle, 0) != 0
    finally:
        _winapi.CloseHandle(handle)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", nargs="?", type=Path)
    ap.add_argument("--error", action="store_true", help="직전 오류 ZIP 읽기")
    ap.add_argument("--tail", type=int, default=25)
    ap.add_argument("--report", action="store_true", help="종료 보고서 형식으로 출력 (r11부터의 기록)")
    args = ap.parse_args()
    path = args.path
    if path is None:
        if args.error:
            path = DEBUG / "최근오류.zip"
        elif (DEBUG / "latest.json").exists():
            session = json.loads((DEBUG / "latest.json").read_text(encoding="utf-8"))["session"]
            path = DEBUG / "sessions" / session
        else:
            path = DEBUG / "최근진단.zip"
    if not path.exists():
        ap.error(f"진단 기록을 찾지 못했습니다. {path}")
    summary, rows = load(path)
    if args.report:
        from bot import report
        print(report.build(summary))
        return
    print(f"{summary['session']}  {summary['build']}  {summary['mode']}  {summary['status']}")
    print(f"{summary['started']} → {summary['updated']}  {summary['seconds']}초")
    print(f"{summary['runs_done']}회 완료  {summary['floor'] or '?'}층  {summary['state']} "
          f"({summary['state_seconds']}초)  {summary.get('stop_reason', '')}")
    print(json.dumps(summary["counts"], ensure_ascii=False))
    print("코드별 발생과 해결")
    for row in summary.get("codes", []):
        print(f"  {row['code']} {row['grade']} {row['title']}: {row['count']}번, 해결 {row['solved']}번")
    print("최근 경고와 오류")
    for row in summary["recent_issues"]:
        print(row["at"], row.get("code") or row["source"], row["message"])
    print("최근 동작")
    for row in rows[-max(1, args.tail):]:
        detail = {k: v for k, v in row.items() if k not in
                  ("at", "seq", "kind", "state", "runs_done", "resolution", "origin", "floor",
                   "detector", "paused", "traceback", "state_seconds")}
        print(row["at"], row["seq"], row["state"], row["kind"], json.dumps(detail, ensure_ascii=False))
    if summary["error"]:
        print(summary["error"]["traceback"])


if __name__ == "__main__":
    main()
