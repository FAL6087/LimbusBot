"""진행 감시: 화면 이름이 아니라 '단계가 나아가는지'로 정체를 판단한다.

이전 방식은 화면이 바뀔 때마다 정체 시간이 0이 되어, 두 화면을 오가며 멈추면 끝내 알아채지 못했다.
여기서는 화면들을 단계로 묶고, 로딩·미인식처럼 스쳐 가는 화면은 단계 시간을 끊지 않는다.

제한 시간 근거 (2026-12-19~24, 10개 세션 약 9시간, 정상 구간의 최장 체류):
  지도 35초 / 이벤트 51초 / 보상 49초 / 팩 6초 / 상점 113초 / 전투 316초 / 정산 23초 / 미인식 14초 / 한 층 851초
  같은 기간의 실제 정체는 지도 573초, 시작 기프트 187초, 편성 188초였다.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from bot.states import State

ENTRY, PACK, MAP, BATTLE, EVENT, SHOP, REWARD, RESULT = (
    "입장", "테마팩", "지도", "전투", "이벤트", "상점", "보상", "정산")

STAGE: dict[State, str] = {
    **dict.fromkeys((State.LOBBY, State.DRIVER_SEAT, State.MD_ENTRY, State.POPUP_MD_ENTER, State.POPUP_LOW_LEVEL,
                     State.STAR_BLESSING, State.POPUP_STAR_CONFIRM, State.EGO_KEYWORD, State.EGO_OBSERVE), ENTRY),
    **dict.fromkeys((State.THEME_PACK, State.THEME_OBSERVE), PACK),
    **dict.fromkeys((State.MAP, State.NODE_PANEL), MAP),
    # 전투 직전 편성과 입장 편성이 같은 화면이라 전투로 본다. 화면별 제한이 따로 있다.
    **dict.fromkeys((State.TEAM_SELECT, State.BATTLE_PREP, State.BATTLE_RUNNING), BATTLE),
    State.EVENT: EVENT,
    State.SHOP: SHOP,
    **dict.fromkeys((State.THEME_GIFT_CHOICE, State.REWARD_GIFT, State.REWARD_CARD,
                     State.POPUP_GIFT_ACQUIRED), REWARD),
    **dict.fromkeys((State.FLOOR_CLEAR, State.RUN_COMPLETE, State.DEFEAT), RESULT),
}
PASSING = {State.UNKNOWN: 60, State.LOADING: 120, State.POPUP_CONFIRM: 60}      # 스쳐 가는 화면과 연속 제한(초)
STAGE_LIMIT = {ENTRY: 90, PACK: 120, MAP: 90, BATTLE: 1800, EVENT: 150, SHOP: 90, REWARD: 120, RESULT: 120}
STATE_LIMIT = {State.TEAM_SELECT: 60, State.BATTLE_PREP: 60, State.BATTLE_RUNNING: 300}
FLOOR_LIMIT = 45 * 60
FROZEN_AFTER = 30           # 화면이 이만큼 완전히 같으면 제한 시간을 기다리지 않는다
FROZEN_LIMIT = 45
STEP_GAP = 30               # 복구 단계 사이 간격
STEPS = 3                   # 재인식 → 안전 버튼 → ESC. 이만큼 해도 그대로면 멈춘다
PINGPONG = 16               # 전투 없이 두 단계만 이만큼 번갈아 나오면 왕복 정체


@dataclass(frozen=True)
class Alarm:
    code: str
    where: str              # 화면에 보여 줄 위치
    seconds: float
    step: int               # 0부터. STEPS 이상이면 복구 실패

    @property
    def exhausted(self) -> bool:
        return self.step >= STEPS


class Watchdog:
    def __init__(self, now: float) -> None:
        self.state: State | None = None
        self.stage: str | None = None
        self.solid: State | None = None
        self.passing_since: float | None = None
        self.stage_since = self.solid_since = self.floor_since = now
        self.steps = 0
        self.next_at = 0.0
        self.frozen = 0             # frame_watch가 채우는 동일 화면 지속 시간(초)
        self.history: deque[str] = deque(maxlen=PINGPONG)

    def observe(self, state: State, now: float) -> bool:
        """지금 화면을 알린다. 새 단계로 나아갔으면 True."""
        changed, self.state = state != self.state, state
        if state in PASSING:
            if changed:
                self.passing_since = now
            return False
        self.passing_since = None
        if state != self.solid:
            self.solid, self.solid_since = state, now
            self.frozen = 0
        stage = STAGE[state]
        if stage == self.stage:
            return False
        self.stage, self.stage_since = stage, now
        self.history.append(stage)
        if not self.pingpong:
            self.steps, self.next_at = 0, 0.0
        return True

    @property
    def pingpong(self) -> bool:
        return (len(self.history) == PINGPONG and len(set(self.history)) == 2
                and BATTLE not in self.history)

    def milestone(self, now: float) -> None:
        """층 이동, 새 판, 완료처럼 되돌아가지 않는 진행."""
        self.floor_since = now
        self.history.clear()

    def touch(self, now: float) -> None:
        """상점처럼 한 번에 오래 걸리는 작업이 끝난 시점부터 다시 잰다."""
        self.stage_since = self.solid_since = now

    def shift(self, seconds: float) -> None:
        """일시정지한 시간만큼 모든 기준을 뒤로 민다."""
        self.stage_since += seconds
        self.solid_since += seconds
        self.floor_since += seconds
        self.next_at += seconds
        if self.passing_since is not None:
            self.passing_since += seconds

    def _overdue(self, now: float) -> tuple[str, str, float] | None:
        if self.passing_since is not None and now - self.passing_since > PASSING[self.state]:
            return "WCH-202", self.state.name, now - self.passing_since
        if self.stage is None:
            return None
        here = f"{self.stage}({self.solid.name})"
        limit = STATE_LIMIT.get(self.solid)
        if limit and self.passing_since is None and now - self.solid_since > limit:
            return ("WCH-201" if self.solid == State.TEAM_SELECT else "WCH-204"), here, now - self.solid_since
        limit = STAGE_LIMIT[self.stage]
        if self.frozen >= FROZEN_AFTER and self.stage != BATTLE:
            limit = min(limit, FROZEN_LIMIT)
        if now - self.stage_since > limit:
            return "WCH-201", here, now - self.stage_since
        if self.pingpong:
            return "WCH-203", "↔".join(sorted(set(self.history))), now - self.stage_since
        if now - self.floor_since > FLOOR_LIMIT:
            return "WCH-205", here, now - self.floor_since
        return None

    def check(self, now: float) -> Alarm | None:
        """복구할 때가 됐으면 이번에 할 단계를 돌려준다."""
        if now < self.next_at:
            return None
        late = self._overdue(now)
        if late is None:
            return None
        alarm = Alarm(*late, self.steps)
        self.steps += 1
        self.next_at = now + STEP_GAP
        return alarm

    @property
    def esc_allowed(self) -> bool:
        """지도와 전투에서 ESC는 메뉴를 열어 상황을 더 꼬이게 한다."""
        return self.state != State.LOADING and self.stage not in (MAP, BATTLE)

    @property
    def button_allowed(self) -> bool:
        return self.state != State.LOADING and self.stage != BATTLE

    def plan(self, step: int) -> str:
        """이번 단계에서 실제로 할 일. 허용되지 않은 동작은 기록에도 남기지 않는다."""
        if step >= 2 and self.esc_allowed:
            return "재인식 후 안전 버튼 또는 ESC"
        if step >= 1 and self.button_allowed:
            return "재인식 후 안전 버튼"
        return "재인식"
