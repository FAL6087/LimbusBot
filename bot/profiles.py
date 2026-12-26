"""거던 설정: 노말 / 하드.

둘의 차이는 테마팩 난이도뿐 (노말 = 전부 NORMAL 팩, 하드 = 전부 HARD 팩). 팩은 종류 상관없이 가장 왼쪽.
나머지(편성, 별의 가호, 시작 기프트, 테마팩 보상 기프트, 이벤트 규칙, 상점)는 같음.
전투는 전부 P + Enter.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

Box = tuple[int, int, int, int]   # (중심 x, 중심 y, 너비, 높이) — 1920x1080 기준


@dataclass
class EventRules:
    """이벤트 선택지 규칙 (EVENT_RULES.md). 문구는 OCR로 읽은 선택지 글자와 '포함' 비교.

    각 항목은 '이 단어들이 모두 들어 있으면' (리스트 = AND).
    """
    # 예외: 꼭 고를 선택지 문구 → 확률이 낮거나 대가가 있어도 고름 (전투 선택지는 제외). 지금은 비어 있음
    rupture: list[list[str]] = field(default_factory=list)
    # 전투로 이어지는 선택지 (설명 줄에 '전투'가 없어도 위키 기준으로 아는 것)
    battle: list[list[str]] = field(default_factory=list)
    # 판정 실패 시 전투가 날 수 있는 선택지 → 전투로 취급 (기본안 4)
    # (이 선택지 문구, 같은 화면의 다른 선택지에 있는 문구) — 흔한 문구라 이벤트를 구분하려고 둘 다 봄
    battle_risk: list[tuple[list[str], list[str]]] = field(default_factory=list)
    # 특정 이벤트에서 고정으로 고를 선택지 (기본안 2·3: 저주 기프트 거절, 룰렛 그만, 기묘한 기계 코스트)
    fixed: list[list[str]] = field(default_factory=list)
    # 저주 기프트를 주는 선택지 → 보상으로 치지 않음 (기본안 2)
    cursed: list[list[str]] = field(default_factory=list)


@dataclass
class Profile:
    name: str
    # ---- 편성 ----
    team_title: str                   # 편성 이름 완전 일치 조건 (선택 사항)
    team_keywords: list[str]          # 왼쪽 편성 목록에서 찾을 단어 (OCR, 모두 포함)
    # ---- 별의 가호 ----
    star_cards: list[Box]             # 카드 본체(제목 줄) 클릭 = 기본 가호
    # ---- 시작 E.G.O 기프트 ----
    ego_keyword: Box                  # 키워드 상자 (예: 화상)
    ego_keyword_word: str             # 키워드 연 뒤 오른쪽 첫 기프트 설명에 보일 글자 (열렸는지 확인)
    ego_gifts: list[Box]              # 오른쪽 목록에서 고를 기프트 줄
    # ---- 테마팩 ----
    difficulty: str                   # "normal" / "hard" — 모든 층에서 이 난이도의 가장 왼쪽 팩
    gift_keywords: list[str]          # 모든 기프트 보상에서 고를 키워드 순서 (설명 글자로 판단)
    # ---- 이벤트 ----
    events: EventRules
    max_floor: int = 5
    use_weekly_bonus: bool = False    # 탐사 종료 보상에서 주간 추가 보상 소모 여부 (노말=False, 하드=True)
    strategy: str = "burn"
    start_gift_name: str = ""
    observe_gifts: list[str] = field(default_factory=list)
    floor_difficulties: dict[int, str] = field(default_factory=dict)
    floor_packs: dict[int, list[str]] = field(default_factory=dict)
    avoid_packs: list[str] = field(default_factory=list)   # 다른 팩이 있으면 고르지 않을 팩 (띄어쓰기를 뺀 이름의 정규식)

    @property
    def uses_hole(self) -> bool:
        return self.strategy in ("hole", "double_hole")

    def floor_difficulty(self, floor: int | None) -> str:
        """이 층의 난이도 ('normal' / 'hard'). 층별 지정이 없으면 기본 difficulty."""
        if floor is not None and floor in self.floor_difficulties:
            return self.floor_difficulties[floor]
        return self.difficulty


NORMAL = Profile(
    name="노말",
    difficulty="normal",
    # 편성: '화상·진동 #1' (편성 목록 맨 위) — 선택·확인은 handlers.select_team / team_ok (제목 글자로 확인)
    team_title="",
    team_keywords=["화상", "진동"],
    # 별의 가호: 1번 시작의 별 · 3번 성간여행 · 10번 완전한 가능성 (기본 가호만)
    star_cards=[(343, 295, 200, 45), (940, 295, 200, 45), (1535, 655, 200, 45)],
    ego_keyword=(321, 365, 200, 280),               # 화상 (키워드 상자 맨 왼쪽 위)
    ego_keyword_word="화상",
    ego_gifts=[(1460, 395, 580, 135),               # 화상 목록 위에서 1번째
               (1460, 555, 580, 135)],              # 화상 목록 위에서 2번째
    # 마지막 전투가 4~5분으로 다른 팩(약 1분 50초)보다 길다 (2026-12-26 노말 16판)
    # '호박색 어스름의 시련'은 '박스4 어즈害의 시련', '박색 어즈害의 시련', '박,택허즈害의 시련'으로 읽힌다.
    # 색만 다른 시련까지 피하지 않도록 '박'은 꼭 있어야 한다.
    avoid_packs=[r"박.{0,2}[어허][스즈].{1,2}의시", "심야청소"],
    gift_keywords=["화상"],                         # 테마팩 보상·전투 보상·이벤트 기프트: 화상만 (진동은 무시)
    events=EventRules(
        rupture=[],                    # (예전 파열 예외는 폐기 — 키워드 기프트는 events.score에서 화상 우선)
        battle=[
            ["바보"],                  # kqe-1j-23
            ["녹색", "던"],            # 걷는 진주
            ["붙잡"],                  # 경멸의 나선
            ["가만히"],                # 길 잃은 승객
            ["나도", "손짓"], ["물", "마신"], ["모든", "부적"], ["우산", "가져"],
            ["초", "모으"], ["쳐낸"], ["안아"], ["귀", "막"], ["넘어뜨"],
            ["연타"], ["빨리", "옮"], ["아지랑이"], ["모른다"], ["편이", "아니"],
            ["형광등", "뽑"], ["전봇대", "전부"], ["주머니", "터"], ["던진다"],
            ["우산", "안"],            # 키다리 요정
        ],
        battle_risk=[
            (["다가간다"], ["손짓"]),  # 머금은 목화: 다가간다(판정, 3번 이상 실패 시 전투) / 나도 손짓 한다 / 무시한다
        ],
        fixed=[
            ["그만"],                  # 되풀이되는 믿음과 약속: 1단계에서 그만둠
            ["동전만"],                # 기묘한 기계: 코스트 100 확정
            ["가져가지", "않"], ["사용하지", "않"], ["자리를", "떠"],   # 저주 기프트 거절
        ],
        cursed=[["검을", "가져"], ["장치", "사용"], ["녹음", "듣"]],
    ),
)


# 하드: 별의 가호 1 시작의 별 · 4 쏟아지는 유성우 · 7 성운의 종애 · 8 별빛의 인도 (모두 기본, +/++ 아님)
# 카드 배치: 5칸 × 2줄, 칸 간격 ≈297 (1번 343 / 3번 940 / 10번 1535 실측에서 맞춤)
HARD = replace(NORMAL, name="하드", difficulty="hard", use_weekly_bonus=True, avoid_packs=[],
               star_cards=[(343, 295, 200, 45), (1237, 295, 200, 45), (640, 655, 200, 45), (938, 655, 200, 45)])

# 구멍런: 1~4층 노말 → 5층 하드 전환, 별의 가호 1·3번(기본), 호흡 '물부리' + 관측('성대한 환대', '날카로운 실과 바늘')
HOLE = Profile(
    name="구멍런",
    strategy="hole",
    difficulty="normal",
    team_title="",
    team_keywords=["구멍", "파우", "관통"],
    star_cards=[(343, 295, 200, 45), (940, 295, 200, 45)],
    ego_keyword=(541, 665, 200, 280),              # 호흡 (키워드 그리드 2행 2열)
    ego_keyword_word="호흡",
    ego_gifts=[(1460, 395, 580, 135),               # 호흡 목록 위에서 1번째 (물부리)
               (1460, 555, 580, 135)],
    observe_gifts=["성대한 환대", "날카로운 실과 바늘"],
    floor_difficulties={1: "normal", 2: "normal", 3: "normal", 4: "normal", 5: "hard"},
    floor_packs={
        1: ["theme/pack_casino_poor"],
        2: ["theme/pack_hell_chicken"],
        3: ["theme/pack_emotion_entranced", "theme/pack_pierce_through"],
        4: ["theme/pack_hate_despair"],
        5: ["theme/pack_line2"],
    },
    gift_keywords=["호흡", "침잠", "충전"],
    events=replace(NORMAL.events, rupture=[["트라우마"]]),
    max_floor=5,
    use_weekly_bonus=False,
)

DOUBLE_HOLE = replace(
    HOLE,
    name="쌍구멍런",
    strategy="double_hole",
    team_title="거울 던전",
    team_keywords=["쌍구멍", "더블홀"],
    difficulty="hard",
    floor_difficulties={},
    ego_keyword=(318, 765, 170, 90),
    ego_keyword_word="관통",
    ego_gifts=[],
    start_gift_name="찢어진 밴돌리어",
    gift_keywords=["관통", "호흡", "침잠", "충전"],
    floor_packs={
        1: ["theme/pack_casino_poor"],
        2: ["theme/pack_hell_chicken", "theme/pack_emotion_entranced"],
        3: ["theme/pack_umi_da", "theme/pack_hate_despair"],
        4: ["theme/pack_hate_despair", "theme/pack_line2"],
        5: ["theme/pack_line2", "theme/pack_line4_sec4", "theme/pack_line4_sec3",
            "theme/pack_bokgak", "theme/pack_line1", "theme/pack_wedge"],
    },
)

PROFILES = {"normal": NORMAL, "hard": HARD, "hole": HOLE, "double_hole": DOUBLE_HOLE}
_active: Profile = NORMAL


def use(mode: str) -> Profile:
    global _active
    _active = PROFILES[mode]
    return _active


def current() -> Profile:
    return _active
