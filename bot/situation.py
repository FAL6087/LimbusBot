"""글자로 상황 파악 (템플릿이 하나도 안 맞는 화면용 대체 경로).

템플릿(그림) 판별은 빠르지만, 처음 보는 테마·바뀐 배경·템플릿을 아직 안 만든 화면에서는 실패할 수 있음.
그럴 때 화면의 글자를 읽어서(글자는 배경색과 무관) 어떤 화면인지 추론 → 그 화면의 핸들러를 그대로 실행.
그래도 모르는 화면이면, 위험한 낱말이 없는 '확인'류 버튼 하나만 조심스럽게 눌러 봄.

규칙은 저장된 스크린샷 163장의 OCR 결과(화면별로 항상 보이는 글자와 위치)를 보고 만듦.
OCR은 글자를 자주 틀리게 읽으므로(층→증/충, O→0 …) 짧고 튼튼한 낱말만 쓰고, 띄어쓰기는 무시.
"""
from __future__ import annotations

import logging
import re

import numpy as np

from bot import ocr, theme
from bot.screen import Screen
from bot.states import State

log = logging.getLogger("situation")

Line = tuple[str, float, float]      # (띄어쓰기 뺀 글자, 중심 x, 중심 y) — 1920x1080 기준

# '확인'류 버튼을 눌러도 되는지: 화면 어디든 이 낱말이 있으면 절대 누르지 않음 (재화 소모·되돌릴 수 없는 것)
DENY_WORDS = ["구매", "결제", "광기", "루나시", "유료", "포기", "삭제", "초기화", "종료", "환불", "소모", "사용하시겠",
              "탈퇴", "양도", "분해", "판매", "합성", "강화", "교체"]
BACK_BUTTONS = ["취소", "닫기"]                   # 줄 전체가 이 낱말일 때만 버튼으로 봄
VICTORY_BOX = (1100, 0, 1920, 400)
VICTORY_BUTTON_BOX = (1540, 800, 1840, 920)
SAFE_BUTTONS = ["확인", "계속", "다음"]


def read_lines(s: Screen, frame: np.ndarray) -> list[Line]:
    """화면 전체 글자 (약 0.3~0.5초)."""
    sc = s.scale
    lines = [(ocr.squash(l.text), l.cx / sc, l.cy / sc) for l in ocr.read(frame, None, upscale=1.0)]
    if _has(lines, "승리", box=VICTORY_BOX) and not any(t.endswith("확인") for t, _, _ in lines):
        # 마지막 전투 승리 화면은 버튼 글자만 빠질 때가 있다 → 버튼 자리만 크게 다시 읽음
        lines += [(ocr.squash(l.text), l.cx / sc, l.cy / sc)
                  for l in ocr.read(frame, [v * sc for v in VICTORY_BUTTON_BOX], upscale=1.5)]
    return lines


def _has(lines: list[Line], *words: str, box: tuple[float, float, float, float] | None = None) -> bool:
    """words가 전부, (box 안의) 어느 줄에든 들어 있나."""
    def ok(w: str) -> bool:
        for t, x, y in lines:
            if w in t and (box is None or (box[0] <= x <= box[2] and box[1] <= y <= box[3])):
                return True
        return False
    return all(ok(w) for w in words)


def _any(lines: list[Line], *words: str, box=None) -> bool:
    return any(_has(lines, w, box=box) for w in words)


def defeat_title(lines: list[Line]) -> bool:
    """패배 결과 문구. '합 패배 시 …' 같은 스킬·기프트 설명은 결과 화면이 아니다."""
    for t, _, _ in lines:
        if re.search(r"(전투|탐사)(에서)?(패배|실패)(?!시|한|할|하면)", t):
            return True
        if (t == "패배" or re.search(r"패배(했|하였)습니다", t)) and _any(lines, "확인", "포기", "보상", "돌아가기"):
            return True
    return False


def infer(s: Screen, frame: np.ndarray, lines: list[Line] | None = None) -> State | None:
    """글자로 추론한 상태. 모르면 None. (우선순위: 겹쳐 뜨는 팝업 → 화면)"""
    lines = read_lines(s, frame) if lines is None else lines
    if not lines:
        # 맵에서 전투로 넘어가는 검은 프레임. 모서리 FPS 표시를 제외한다.
        if isinstance(frame, np.ndarray) and frame.size and frame.ndim >= 2:
            h, w = frame.shape[:2]
            if h >= 100 and w >= 100 and frame[h//12:-h//12, w//12:-w//12].max() < 5:
                return State.LOADING
        return None

    # ---- 팝업 ----
    # 날리는 종이가 한쪽 글자를 가릴 수 있어 하나만 읽혀도 인정한다.
    if ((_has(lines, "우수사원", box=(0, 0, 880, 360)) or _has(lines, "승리", box=VICTORY_BOX))
            and (button := safe_button(lines)) and button[0] == "확인"):
        return State.POPUP_CONFIRM
    if pass_level_button(lines) or resume_button(lines):
        return State.POPUP_CONFIRM
    if _any(lines, "기프트를획득", "기프트획득완료") or _has(lines, "GIFT", "획득했습니다"):
        return State.POPUP_GIFT_ACQUIRED
    if _has(lines, "별의가호선택"):
        return State.POPUP_STAR_CONFIRM
    if _has(lines, "권장레벨"):
        return State.POPUP_LOW_LEVEL
    if _has(lines, "입장하시겠습"):
        return State.POPUP_MD_ENTER
    if _has(lines, "등장보스") and _any(lines, "취소", "확인"):
        return State.THEME_OBSERVE
    if _has(lines, "NOWLOADING"):
        return State.LOADING

    if defeat_title(lines):
        return State.DEFEAT

    # 판 끝 '탐사 완료' 결과 화면 (별의 가호 요약 페이지도 있어서 별의 가호보다 먼저 확인)
    if _any(lines, "층클리어", "층돌파완료", "층탐사완료") and _any(lines, "다음층", "계속", "확인"):
        return State.FLOOR_CLEAR
    if _any(lines, "탐사완료", "탐사왼료", "보상수령", "탐사종료보상", "수령하시겠"):
        return State.RUN_COMPLETE

    # 별의 가호 카드 설명에도 '보상 카드'라는 말이 나와서 보상 카드 화면보다 먼저 확인
    if _has(lines, "별의가호") and _any(lines, "사용가능", "시작의별"):
        return State.STAR_BLESSING

    # ---- 던전 진행 ----
    if _any(lines, "보상카드선택", "보상카드안내"):
        return State.REWARD_CARD
    if (_any(lines, "보상기프트선택", "기프트보상선택", "보상EGOGIFT선택")
            and not _any(lines, "관측", "시작기프트")):
        return State.REWARD_GIFT
    if (_any(lines, "알림", "안내", "하시겠습니까")
            and safe_button(lines) is not None):
        return State.POPUP_CONFIRM
    # 노드 패널: 오른쪽 아래 '입장' 버튼 (지도 위에 뜸)
    if _has(lines, "입장", box=(1540, 750, 1880, 880)):
        return State.NODE_PANEL
    if _has(lines, "탐사중", box=(0, 70, 550, 240)) and not _any(lines, "취소", "확인", "포기"):
        # 전체 화면 OCR에서 입장 아이콘과 문구가 합쳐지면 버튼만 확대한다.
        button = ocr.read(frame, [v * s.scale for v in (1580, 765, 1820, 856)], upscale=2)
        if any(ocr.squash(line.text).endswith("입장") for line in button):
            return State.NODE_PANEL
    if _any(lines, "SKIP", "다음으로", "돌아가기", "판정시작", box=(1500, 900, 1920, 1080)):
        return State.EVENT
    if _any(lines, "특별한상점", "다음층에서", "다음증에서", "다음충에서") or _has(lines, "회복", "편성", box=(150, 650, 700, 800)):
        return State.SHOP
    if _has(lines, "시지프의거울") and _any(lines, "탐사현황", "탐사전", "평행", "INFINITY"):
        return State.MD_ENTRY
    # 지도: 왼쪽 위 'N층 탐사 중' (전체 OCR로는 잘 안 읽혀서 그 자리만 크게 다시 읽음)
    if theme.ocr_floor(frame, theme.MAP_FLOOR_BOX, s.scale, quiet=True) is not None:
        return State.MAP

    # ---- 입장 흐름 ----
    if _any(lines, "획득EG") and _has(lines, "선택하지않음"):
        return State.THEME_GIFT_CHOICE
    if theme.ocr_floor(frame, theme.FLOOR_TITLE_BOX, s.scale, quiet=True) is not None:
        return State.THEME_PACK
    if (_any(lines, "기프트관측", "관측할")
            and _any(lines, "범용", "관측", "0/3", "1/3", "2/3")
            and not _has(lines, "활성화")):
        return State.EGO_OBSERVE
    if _has(lines, "선택하지않음") and _any(lines, "기프트관측", "선택한", "진동"):
        return State.EGO_KEYWORD
    if _any(lines, "SINICOST", "대기인원", "모든인격"):
        return State.TEAM_SELECT
    if _has(lines, "운전석", "상영관"):
        # 로비 배너에도 '거울던전'이 있어서 '미션 목록'으로만 운전석을 구분.
        # 헷갈려도 로비로 보면 '운전석' 탭을 누를 뿐이라 안전 (운전석에서 눌러도 그대로).
        return State.DRIVER_SEAT if _has(lines, "미션목록") else State.LOBBY
    if (_has(lines, "TURN", box=(0, 0, 260, 160))
            and _any(lines, "승률", "피해량", "피매량", box=(1250, 750, 1920, 1080))
            and not _any(lines, "확인", "취소", "보상", "설정", "포기")):
        return State.BATTLE_PREP
    # 일부 테마에서는 층 표기가 어둡거나 지도 칸에 가려 판독이 불가능하다.
    # 열차만 보고 판단하며, 덜 뚜렷하면 앞면까지 맞는지 본다 (2026-12-26 14:21 4층: 0.79라서 30초 정체).
    if s.has_template("map/train") is True and not _any(lines, "취소", "확인", "포기", "TURN"):
        from bot import mapgraph
        if mapgraph.find_train_in(s, mapgraph._bright(frame)):
            return State.MAP
    return None


def resume_button(lines: list[Line]) -> Line | None:
    """하다 만 판의 '던전 진행도' 창(탐사 재개/탐사 중단/취소)에서 '탐사 재개'만 허용."""
    if not _has(lines, "탐사중단", box=(780, 630, 1140, 705)):
        return None
    buttons = [(t, x, y) for t, x, y in lines
               if t == "탐사재개" and 780 <= x <= 1140 and 560 <= y <= 635]
    return buttons[0] if len(buttons) == 1 else None


def pass_level_button(lines: list[Line]) -> Line | None:
    """패스 레벨 상승 팝업의 확인만 허용. 장식이 '열'로 판독될 수 있다."""
    if not _has(lines, "패스레벨상승", box=(620, 240, 1300, 500)):
        return None
    if any(w in "".join(t for t, _, _ in lines) for w in DENY_WORDS):
        return None
    buttons = [(t, x, y) for t, x, y in lines if 800 <= x <= 1120 and 630 <= y <= 780
               and t.lstrip("I열Vv✓") == "확인"]
    return buttons[0] if len(buttons) == 1 else None


def safe_button(lines: list[Line]) -> tuple[str, float, float] | None:
    """모르는 창에서 눌러 볼 버튼 (글자, x, y). 없으면 None.

    1) '취소'/'닫기'가 있으면 그걸 누름 — 뭔가를 고르거나 확정하는 창이므로 빠져나오는 게 안전
       (예: 상점 합성 창에 갇힘 → 닫기)
    2) 버튼이 '확인'류 하나뿐인 안내 창이고 위험한 낱말(구매·포기·합성 …)이 없으면 그걸 누름
    """
    known = pass_level_button(lines) or resume_button(lines)
    if known:
        return known
    # 버튼 앞의 기호(X 취소, ✓ 확인)가 글자로 같이 읽힘 → 떼고 비교
    btns = [(t.lstrip("XxVv✓✕×"), x, y) for t, x, y in lines if y > 400]
    back = [b for b in btns if b[0] in BACK_BUTTONS]
    if back:
        return back[0]
    everything = "".join(t for t, _, _ in lines)
    if any(w in everything for w in DENY_WORDS):
        return None
    cands = [b for b in btns if b[0] in SAFE_BUTTONS]
    if len(cands) != 1:              # 확인류가 여러 개면 뭘 고르는 화면일 수 있음 → 안 누름
        return None
    return cands[0]


def describe(lines: list[Line], limit: int = 12) -> str:
    """로그용: 화면에 보이는 글자 요약."""
    words = [t for t, _, _ in lines if len(t) >= 2 and not re.fullmatch(r"[\dIl|]+", t)]
    return " / ".join(words[:limit])
