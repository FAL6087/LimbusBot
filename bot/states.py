"""거울 던전 화면 상태 정의 + 현재 상태 판별.

각 상태는 '이 화면에서만 보이는 고유한 UI 조각' 템플릿 하나로 식별합니다.
DETECT_ORDER 순서대로 검사하므로, 다른 화면 위에 겹쳐 뜨는 팝업일수록 앞에 둡니다.
(팝업 뒤로 원래 화면이 어둡게 비쳐 보이기 때문)
"""
from __future__ import annotations

from enum import Enum, auto

import numpy as np

from bot.screen import Screen


class State(Enum):
    UNKNOWN = auto()
    LOADING = auto()

    # ---- 입장 흐름 ----
    LOBBY = auto()                # 메인 로비 → 운전석
    DRIVER_SEAT = auto()          # 운전석 → 거울 던전
    MD_ENTRY = auto()             # 시지프의 거울 화면 → 쇠사슬 상자
    POPUP_MD_ENTER = auto()       # '입장하시겠습니까?' → 입장
    TEAM_SELECT = auto()          # 편성 → 확인
    POPUP_LOW_LEVEL = auto()      # '권장 레벨보다 낮습니다' → 확인
    STAR_BLESSING = auto()        # 별의 가호 → 1,3,10번 + 입장
    POPUP_STAR_CONFIRM = auto()   # '별의 가호 선택' → 확인
    EGO_KEYWORD = auto()          # 시작 E.G.O 기프트 → 화상 → 위에서 2개 → 선택
    EGO_OBSERVE = auto()          # 기프트 관측 선택 창 (성대한 환대, 날카로운 실과 바늘)
    POPUP_GIFT_ACQUIRED = auto()  # 'E.G.O 기프트를 획득했습니다' → 확인
    THEME_PACK = auto()           # 층 테마팩 선택
    THEME_OBSERVE = auto()        # 테마팩 관측 팝업 (스크롤해서 원하는 팩으로 교체)
    THEME_GIFT_CHOICE = auto()    # 테마팩 선택 후 기프트 3개 중 1개 고르기 (벼락가지)

    # ---- 던전 진행 ----
    MAP = auto()                  # 노드(층 지도) 선택
    NODE_PANEL = auto()           # 노드 클릭 후 오른쪽 패널 '입장'
    BATTLE_PREP = auto()          # 전투 - 스킬 배치 단계 (P + Enter)
    BATTLE_RUNNING = auto()       # 전투 연출 진행 중 (대기)
    EVENT = auto()
    SHOP = auto()
    REWARD_GIFT = auto()
    REWARD_CARD = auto()
    FLOOR_CLEAR = auto()
    RUN_COMPLETE = auto()
    DEFEAT = auto()
    POPUP_CONFIRM = auto()


# 상태 → 판별 템플릿 (templates/ 아래 경로, 확장자 제외). 이 순서대로 검사.
# 리스트면 그중 하나만 보여도 해당 상태.
STATE_TEMPLATES: dict[State, str | list[str]] = {
    # 팝업 (뒤 화면보다 먼저)
    State.POPUP_GIFT_ACQUIRED: "entry/popup_gift_acquired",
    State.POPUP_STAR_CONFIRM:  "entry/popup_star_confirm",
    State.POPUP_LOW_LEVEL:     "entry/popup_low_level",
    State.POPUP_MD_ENTER:      "entry/popup_enter_text",
    State.THEME_OBSERVE:       "theme/observe_popup_title",
    State.POPUP_CONFIRM:       "common/confirm_popup",
    State.LOADING:             "common/loading",
    # 던전 진행
    State.DEFEAT:              "result/defeat",
    State.RUN_COMPLETE:        ["result/run_complete", "result/reward_confirm_popup"],
    State.FLOOR_CLEAR:         "result/floor_clear",
    State.REWARD_GIFT:         "reward/gift_title",
    State.REWARD_CARD:         "reward/card_title",
    # 우하단 '승률' 버튼 (스킬 배치 단계에만 보임). 보스전 등에서는 버튼이 오른쪽(x≈1700)으로 밀려 있어서
    # 고정 자리에서 못 찾으면 같은 그림(_any, 요소 목록에 없음 → 화면 전체 검색)으로 한 번 더 찾음
    State.BATTLE_PREP:         ["battle/winrate_button", "battle/winrate_button_any", "battle/winrate_button_hover"],
    State.BATTLE_RUNNING:      "battle/running_indicator",
    State.NODE_PANEL:          "map/node_enter",          # 문 아이콘 '입장' 버튼
    State.EVENT:               ["event/skip_red", "event/skip_gray", "event/return",   # 이벤트 우하단 버튼
                                "event/next_right", "event/check_start_right"],      # '다음으로', '판정 시작'
    State.SHOP:                ["shop/shop_title", "shop/shop_title_special"],
    # 시지프의 거울 화면의 '탐사 중!' 글자가 지도의 '탐사 중'(map_marker)과 모양이 같음
    # (색만 다름, 밝기 비교로는 0.88) → 지도보다 먼저 검사
    State.MD_ENTRY:            "entry/md_status",
    State.MAP:                 "map/map_marker",
    # 입장 흐름
    State.THEME_GIFT_CHOICE:   "gift/choice_label",       # 카드 위 '획득 E.G.O 기프트' 표시
    State.THEME_PACK:          ["entry/theme_pack_title", "entry/theme_pack_title_normal"],  # HARD 노랑 / NORMAL 파랑
    State.EGO_OBSERVE:         "entry/ego_observe_title",
    State.EGO_KEYWORD:         "entry/ego_title",
    State.STAR_BLESSING:       "entry/star_title",
    State.DRIVER_SEAT:         ["entry/driver_md_label",          # 운전석 '거울 던전' (평소)
                                "entry/driver_md_label_event"],   # 이벤트 기간 배치 (위치·글자 모양이 다름)
    # 로비의 '수감자' 탭에도 SIN|COST(entry/team_sin_cost)가 함께 표시되므로 TEAM_SELECT보다 먼저 판별한다.
    State.LOBBY:               ["lobby/copy_button", "lobby/driver_seat_tab"],
    State.TEAM_SELECT:         "entry/team_sin_cost",
}

DETECT_ORDER: list[State] = list(STATE_TEMPLATES.keys())
# 다른 화면 위에 겹쳐 뜨는 것들. 처음 보는 팝업도 놓치면 안 되므로 위치를 몰라도 매번 전체 검색.
_OVERLAYS = set(DETECT_ORDER[:DETECT_ORDER.index(State.LOADING) + 1])
FULL_SCAN_EVERY = 0.4            # 위치를 모르는 템플릿 / 모르는 화면일 때 전체 검색 간격(초)
_last_full: dict[str, float] = {}


def reset_scan_cache() -> None:
    _last_full.clear()


def _names(st: State) -> list[str]:
    names = STATE_TEMPLATES.get(st, [])
    return [names] if isinstance(names, str) else list(names)


def detect_state(screen: Screen, frame: np.ndarray | None = None, hint: State | None = None) -> State:
    """지금 화면이 어떤 상태인지. 항상 DETECT_ORDER(우선순위) 순서로 검사.

    빠른 길: 위치를 기억한 템플릿은 그 자리만 확인 (템플릿 30여 개 전부 합쳐 몇 ms).
    위치를 아직 모르는 템플릿은 화면 전체 검색 — 팝업류는 매번, 나머지는 0.4초에 한 번.
    아무것도 안 맞으면 (UI 자리가 바뀌었을 수도 있으니) 0.4초에 한 번 전체를 다시 훑음.
    (hint는 예전 호출과의 호환용으로만 받음. 순서를 바꾸면 겹친 화면에서 잘못 판별됨)
    """
    import time
    frame = screen.grab() if frame is None else frame
    now = time.time()
    scanned = set()
    for st in DETECT_ORDER:
        for name in _names(st):
            if not screen.has_template(name):
                continue  # 아직 템플릿을 안 만든 상태는 건너뜀
            if st in _OVERLAYS:
                # 팝업은 캐시와 고정 영역을 벗어나도 배경보다 먼저 판별한다.
                if screen.quick_exists(name, frame, allow_moved=True):
                    return st
            elif screen.has_loc(name):
                if screen.quick_exists(name, frame, fast=True):
                    return st
            elif now - _last_full.get(name, 0.0) >= FULL_SCAN_EVERY:
                _last_full[name] = now
                scanned.add(name)
                if screen.quick_exists(name, frame):
                    return st
    if now - _last_full.get("*", 0.0) >= FULL_SCAN_EVERY:
        _last_full["*"] = now
        # 팝업과 위치 미등록 요소 중 이미 전체 검색한 것은 같은 프레임에서 반복하지 않는다.
        for st in DETECT_ORDER:
            if st in _OVERLAYS:
                continue
            for name in _names(st):
                if name not in scanned and screen.has_template(name) and screen.quick_exists(name, frame):
                    return st
    return State.UNKNOWN


def detect_state_full(screen: Screen, frame: np.ndarray | None = None) -> State:
    """위치 기억을 안 쓰고 전부 화면 전체 검색 (검증·복구용, 느림)."""
    frame = screen.grab() if frame is None else frame
    for st in DETECT_ORDER:
        if is_state(screen, st, frame):
            return st
    return State.UNKNOWN


def is_state(screen: Screen, st: State, frame: np.ndarray | None = None, fast: bool = False) -> bool:
    """fast=True: 위치를 기억한 템플릿은 그 자리만 확인 (화면이 넘어갔는지 기다릴 때)."""
    frame = screen.grab() if frame is None else frame
    for name in _names(st):
        if not screen.has_template(name):
            continue
        if screen.quick_exists(name, frame, fast=fast, allow_moved=st in _OVERLAYS):
            return True
    return False
