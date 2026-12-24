"""이번 판의 상황 기억 (층, 테마팩 보상으로 고른 필수 기프트)을 파일에 저장.

봇을 판 중간에 껐다 켜도 '지금 몇 층인지 / 뭘 갖고 있는지'를 이어서 알도록.
새 판이 시작되면(별의 가호 확정) 다른 모듈이 값을 초기화하고, 그게 그대로 저장됨.
화면에서 직접 읽은 값(지도의 'N층 탐사 중' 등)이 있으면 항상 그쪽이 우선.
"""
from __future__ import annotations

import json
import os
import logging
import time
from pathlib import Path

import config
from bot import codes, theme

log = logging.getLogger("memory")
MAX_AGE = 6 * 3600          # 이보다 오래된 기억은 버림 (다른 판일 가능성)
_last: dict | None = None


def _path() -> Path:
    return Path(config.DEBUG_DIR) / "run_state.json"


def _snapshot() -> dict:
    return {"floor": theme.run.floor, "owned": sorted(theme.run.owned), "packs": theme.run.packs.copy()}


def save_if_changed() -> None:
    global _last
    snap = _snapshot()
    if snap == _last:
        return
    path = _path()
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"time": time.time(), **snap}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        codes.report("SYS-201", "%s", exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return
    _last = snap


def restore() -> None:
    """모든 필드가 유효한 최근 기록만 한 번에 반영한다."""
    global _last
    if theme.run.floor is not None or theme.run.owned:
        return
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return
    if not isinstance(d, dict):
        return
    stamp, floor = d.get("time"), d.get("floor")
    owned, packs = d.get("owned", []), d.get("packs", {})
    if (type(stamp) not in (int, float) or not 0 <= stamp <= time.time()
            or time.time() - stamp > MAX_AGE or type(floor) is not int or not 1 <= floor <= 16
            or not isinstance(owned, list) or not all(isinstance(n, str) for n in owned)
            or not isinstance(packs, dict) or not all(
                key in {str(i) for i in range(1, 16)} and isinstance(pack, str)
                for key, pack in packs.items())):
        return
    theme.run.floor = floor
    theme.run.owned = set(owned)
    theme.run.packs = {int(k): v for k, v in packs.items()}
    _last = _snapshot()
    codes.report("SYS-102", "%d층까지 고름, 보유 기프트 %d개", floor - 1, len(owned))
