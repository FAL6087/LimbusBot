"""화면이 넘어가거나 멈출 때까지 기다리는 공용 함수."""
from __future__ import annotations

import time

from bot.screen import WAIT_POLL, Screen, change
from bot.states import State, is_state


def wait_gone(s: Screen, st: State, timeout: float = 3.0) -> bool:
    """화면이 st에서 다른 화면으로 넘어갈 때까지 짧은 간격으로 확인 (넘어가면 바로 반환).

    고정 대기 대신 이걸 써서: 빨리 넘어가면 바로 다음 동작, 아직 안 넘어갔으면 중복 클릭 안 함.
    """
    end = time.time() + timeout
    while time.time() < end:
        if not is_state(s, st, fast=True):      # 기억한 자리만 확인 (약 1ms) → 넘어가자마자 알아챔
            return True
        time.sleep(WAIT_POLL)
    return False


def wait_still(s: Screen, max_wait: float = 3.0):
    """카드가 날아 들어오는 등 화면이 움직이는 동안 기다렸다가 멈춘 화면을 돌려줌.
    (움직이는 중에 카드를 누르면 선택이 안 되고, 그 상태로 확인을 누르면 '선택해주세요' 경고가 뜸)"""
    frame = s.grab()
    end = time.time() + max_wait
    while time.time() < end:
        time.sleep(0.25)
        nxt = s.grab()
        if change(frame, nxt) < 1.0:
            return nxt
        frame = nxt
    return frame
