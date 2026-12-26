"""화상 합성 판단 (화면과 무관한 순수 로직). 화면 조작은 bot/fusion_ui.py.

사용자 규칙 (2026-11-30):
  - 합성이 강화보다 먼저. 더 이상 합성할 수 없을 때 강화로 넘어감.
  - 최우선: '불꽃의 편린'(화상 IV). 조합식이 없는 기프트라 화상 키워드 합성을 4등급으로 돌려서 무작위로 얻음.
    화상 IV 무작위 결과는 사실상 '불꽃의 편린' / '업화 조각' 둘뿐 (나머지 IV는 조합식·테마팩 전용, 나무위키 목록)
    → 편린이 없으면 4등급 화상 합성을 노림. 업화가 먼저 나오면 다음 4등급 합성은 편린.
  - 편린이 나온 뒤에는: 3등급 화상 > 업화 조각(4등급) > 나머지(2, 1등급).
  - 화상 조합식이 지금 가능하면('합성 가능' 칸) 만듦.
  - 화상 키워드 합성 재료는 비화상 I~III만 사용. 배지를 놓친 IV도 보호.

게임 규칙 (실제 합성 창 + 위키):
  - 재료 칸은 3개. 게임이 '예상 결과' 등급을 보여줌 (재료 점수로 확정).
  - 재료 점수 I=3 / II=6 / III=10 / IV=15, 합 → 결과 등급  ≤10:I  11~16:II  17~24:III  ≥25:IV
  - 고른 키워드가 나올 확률: 재료 2개 60% / 3개 90%
  - 3칸이라 4등급(25점)은 III+III+II 이상이 있어야 함 → 없으면 잡동사니끼리 먼저 합성해서
    3등급 잡동사니를 만든 뒤(중간 단계, 화상 아닌 키워드) 4등급 화상 합성.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations_with_replacement

TIER_SCORE = {1: 3, 2: 6, 3: 10, 4: 15}
TIER_BAND = {1: (0, 10), 2: (11, 16), 3: (17, 24), 4: (25, 10 ** 9)}
SLOTS = 3                  # 합성 재료 칸 수 (실제 화면 확인)
MAX_MID_STEPS = 0          # 중간 합성(잡동사니 등급 올리기) 안 함 — 사용자 결정: 합성 키워드는 화상 하나만,
                           # 편린 재료는 잡동사니만. 대신 편린이 없으면 상점에서 3등급 기프트를 사서 재료로 씀

SHARD = "불꽃의 편린"      # 최우선 (필수)
HELLFIRE = "업화 조각"

# 화상 조합식 (결과 → 재료). 게임이 '합성 가능' 칸으로 알려 주므로 판단에는 안 쓰고, 강화에서 재료를 빼는 데만 씀.
BURN_RECIPES: dict[str, list[str]] = {
    "진혼": ["재에서 재로", "먼지에서 먼지로", "요리 비법 전서"],
    "훔쳐온 불꽃": ["타오르는 지성", "그을린 원반", "만년 화롯불"],
    "제식 복장 - 리우 협회": ["편광", "가장 낮은 별", "붉은색 넥타이"],
    "요리 비법 전서": ["융해된 파라핀", "만년 동안 끓는 솥"],
}
BURN_INGREDIENTS = {n for parts in BURN_RECIPES.values() for n in parts}

# 화상 기프트 전체 이름 (나무위키 'E.G.O 기프트' 키워드별 목차, 2026-11-30 확인). 상점에서는 이름으로 화상인지 판단
# (배지 모양만으로는 화상 0.88 / 파열 0.85로 구분이 안 됨)
BURN_GIFTS = {
    # I
    "융해된 파라핀", "재에서 재로", "타오르는 지성", "편광",
    # II
    "울화통", "일점타격논리회로", "작열우모", "지옥나비의 꿈", "만년 동안 끓는 솥", "만년 화롯불", "혈염도",
    # III
    "그을린 원반", "먼지에서 먼지로", "불빛꽃", "뜨거운 육즙 다리살", "로열 젤리 퍼퓸", "잔불", "재점화 플러그",
    "점화 장갑", "날개 모양 양초", "붉은색 넥타이", "시험 추출: 홍염살", "요리 비법 전서", "가장 낮은 별",
    # IV
    "불꽃의 편린", "업화 조각", "달궈진 놋쇠", "부화하지 않은 불씨", "불타는 운명", "진혼", "훔쳐온 불꽃",
    "제식 복장 - 리우 협회",
}
BURN_IV = {"불꽃의 편린", "업화 조각", "달궈진 놋쇠", "부화하지 않은 불씨", "불타는 운명", "진혼", "훔쳐온 불꽃",
           "제식 복장 - 리우 협회"}
_BURN_BY_NORM = {"".join(b.split()): b for b in BURN_GIFTS}


# Windows OCR이 늘 같은 모양으로 틀리는 이름 (2026-12-26 획득 창과 합성 결과에서 확인)
_OCR_ALIAS = {"-圈I꼬": "불빛꽃", "-월I꼬": "불빛꽃", "불및꽃": "불빛꽃", "물및꽃": "불빛꽃",
              "하오로는지성": "타오르는 지성", "라오료는지성": "타오르는 지성"}


def canonical_burn_name(name: str) -> str | None:
    """OCR로 읽은 이름을 표준 화상 기프트 이름으로 정규화. 아니면 None."""
    import difflib
    n = _norm(name)
    if len(n) < 2:
        return None
    if n in _OCR_ALIAS:
        return _OCR_ALIAS[n]
    if n in _BURN_BY_NORM:
        return _BURN_BY_NORM[n]
    m = difflib.get_close_matches(n, list(_BURN_BY_NORM), n=1, cutoff=0.70)
    return _BURN_BY_NORM[m[0]] if m else None


def is_burn_name(name: str) -> bool:
    """OCR로 읽은 이름이 화상 기프트인지 (띄어쓰기·글자 한두 개 틀려도)."""
    return canonical_burn_name(name) is not None


@dataclass
class Gift:
    slot: int               # 목록 번호 (fusion_ui가 읽은 순서)
    tier: int
    kw: str | None          # "burn" / "vibration" / None


@dataclass
class Plan:
    kind: str               # "recipe" / "burn" (화상 키워드 합성) / "mid" (잡동사니 등급 올리기)
    parts: list[Gift]
    why: str

    @property
    def score(self) -> int:
        return sum(TIER_SCORE.get(g.tier, 0) for g in self.parts)

    @property
    def target(self) -> str:
        if self.kind == "recipe":
            return f"조합식 {self.parts[0].tier}등급"
        labels = {"burn": "화상", "mid": "중간", "poise": "호흡", "sinking": "침잠", "charge": "충전"}
        return f"{labels.get(self.kind, self.kind)} {result_tier(self.score)}등급"


def result_tier(score: int) -> int:
    return next(t for t, (lo, hi) in TIER_BAND.items() if lo <= score <= hi)


def _norm(t: str) -> str:
    return "".join(t.split())


def has(names: set[str], name: str) -> bool:
    """이름 목록에 있는지 (OCR이 한두 글자 틀려도: '라성조각' ≈ '타성 조각')."""
    import difflib
    want = _norm(name)
    for n in names:
        if not n:
            continue
        m = _norm(n)
        if want in m or difflib.SequenceMatcher(None, want, m).ratio() >= 0.75:
            return True
    return False


def _pick(junk: list[Gift], tiers: tuple[int, ...]) -> list[Gift]:
    """등급 목록 → 실제 칸 (같은 등급이 여러 개면 앞쪽부터)."""
    pool = list(junk)
    out = []
    for t in tiers:
        g = next(g for g in pool if g.tier == t)
        pool.remove(g)
        out.append(g)
    return out


def _counts(junk: list[Gift]) -> tuple[int, int, int, int]:
    c = Counter(g.tier for g in junk)
    return c[1], c[2], c[3], c[4]


def _moves(counts: tuple[int, int, int, int], sizes=(3,)):
    have = {t: counts[t - 1] for t in (1, 2, 3, 4)}
    for n in sizes:
        for combo in combinations_with_replacement((1, 2, 3, 4), n):
            need = Counter(combo)
            if all(have[t] >= k for t, k in need.items()):
                yield combo


def _after(counts, combo, result: int | None):
    c = list(counts)
    for t in combo:
        c[t - 1] -= 1
    if result:
        c[result - 1] += 1
    return tuple(c)


@lru_cache(maxsize=4096)
def _steps_to_iv(counts: tuple[int, int, int, int], depth: int) -> tuple | None:
    """4등급 화상 합성(3칸, 25점 이상)까지 가는 가장 짧은 순서 → (첫 합성 등급들, 마지막이면 True). 못 가면 None."""
    finals = [c for c in _moves(counts) if sum(TIER_SCORE[t] for t in c) >= 25]
    if finals:
        best = min(finals, key=lambda c: sum(TIER_SCORE[t] for t in c))   # 재료 점수를 가장 적게
        return best, True, 0
    if depth == 0:
        return None
    best = None
    for combo in _moves(counts, sizes=(3, 2)):
        r = result_tier(sum(TIER_SCORE[t] for t in combo))
        if r <= max(combo):          # 등급이 안 오르는 합성은 의미 없음
            continue
        nxt = _steps_to_iv(_after(counts, combo, r), depth - 1)
        if nxt is None:
            continue
        cost = nxt[2] + 1
        if best is None or cost < best[2] or (cost == best[2] and sum(combo) < sum(best[0])):
            best = (combo, False, cost)
    return best


def plan_iv(junk: list[Gift], why: str) -> Plan | None:
    res = _steps_to_iv(_counts(junk), MAX_MID_STEPS)
    if res is None:
        return None
    combo, final, steps = res
    parts = _pick(junk, combo)
    if final:
        return Plan("burn", parts, why)
    return Plan("mid", parts, f"{why} — 4등급까지 {steps + 1}단계 남음, 잡동사니 등급 올리기")


def plan_direct(junk: list[Gift], tier: int, why: str, allow_four: bool = False) -> Plan | None:
    """재료 3개로 바로 화상 'tier'등급 (점수가 범위 안, 재료 점수 가장 적게)."""
    lo, hi = TIER_BAND[tier]
    best = None
    # 4등급 합성이 아직 남았으면 4등급 잡동사니는 3등급 이하 합성에 쓰지 않음
    if not allow_four:
        junk = [g for g in junk if g.tier < 4]
    for combo in _moves(_counts(junk)):
        sc = sum(TIER_SCORE[t] for t in combo)
        if lo <= sc <= hi and (best is None or sc < best[0]):
            best = (sc, combo)
    return Plan("burn", _pick(junk, best[1]), why) if best else None


def only_completable_recipe(owned_names: set[str]) -> str:
    """재료를 다 가졌고 아직 만들지 않은 화상 조합식이 하나뿐이면 그 결과 이름, 아니면 ""."""
    ready = [result for result, parts in BURN_RECIPES.items()
             if not has(owned_names, result) and all(has(owned_names, p) for p in parts)]
    return ready[0] if len(ready) == 1 else ""


def active_recipe_ingredients(owned_names: set[str]) -> set[str]:
    """아직 만들지 않은 화상 조합식의 재료 이름 집합 (강화 보호 대상)."""
    return {
        ing
        for result, parts in BURN_RECIPES.items()
        if not has(owned_names, result)
        for ing in parts
    }


def missing_recipe_ingredients(owned_names: set[str]) -> set[str]:
    """아직 만들지 않은 화상 조합식에서 부족한(미보유) 재료 이름 집합."""
    return {ing for ing in active_recipe_ingredients(owned_names) if not has(owned_names, ing)}


def reserve_for_shard(junk: list[Gift]) -> list[Gift]:
    """4등급 합성용으로 남겨 둘 잡동사니: 3등급 이상 두 개(높은 것부터) + 2등급 하나."""
    high = sorted([g for g in junk if g.tier >= 3], key=lambda g: -g.tier)[:2]
    two = [g for g in junk if g.tier == 2][:1]
    return high + two


def completing_iv_tiers(junk: list[Gift]) -> set[int]:
    """딱 1개만 더 사면 4등급 합성이 되는 잡동사니 등급. 2개 이상 모자라거나 이미 되면 빈 집합."""
    base = _counts([g for g in junk if burn_fodder(g.tier, g.kw)])
    if _steps_to_iv(base, MAX_MID_STEPS) is not None:
        return set()
    out = set()
    for t in (1, 2, 3):
        nxt = list(base)
        nxt[t - 1] += 1
        if _steps_to_iv(tuple(nxt), MAX_MID_STEPS) is not None:
            out.add(t)
    return out


def needed_iv_fodder_tiers(junk: list[Gift]) -> set[int]:
    """1개만 더 사면 4등급(25점 이상) 합성이 완성되는 잡동사니 등급 집합. 아니면 {3}. IV는 보호한다."""
    return completing_iv_tiers(junk) or {3}


def burn_fodder(tier: int, kw: str | None) -> bool:
    """화상 배지를 놓쳐도 편린과 업화 조각 등 IV는 재료로 쓰지 않는다."""
    return tier in (1, 2, 3) and kw != "burn"


def next_plan(owned: list[Gift], recipes: list[Gift], names: set[str],
              last_floor: bool = False, exhausted: set[int] | tuple[int, ...] = ()) -> Plan | None:
    """다음 합성 하나. 없으면 None (→ 강화로).

    규칙: 조합식 우선 → 화상 4등급 전부 제작 → 3등급 → 2등급 → 1등급 하강.
    해당 등급의 화상 기프트를 전부 보유(exhausted)했으면 다음 하위 등급으로 내려감.
    """
    if recipes:
        return Plan("recipe", [recipes[0]], "화상 조합식 재료가 다 있음")
    junk = [g for g in owned if burn_fodder(g.tier, g.kw)]
    exhausted_set = set(exhausted)
    reserve_iv = (4 not in exhausted_set) and not last_floor
    keep_slots = {g.slot for g in reserve_for_shard(junk)} if reserve_iv else set()
    spare = [g for g in junk if g.slot not in keep_slots] if reserve_iv else junk
    suffix = " (4등급 재료 III·III·II 보관)" if reserve_iv else ""

    for t in (4, 3, 2, 1):
        if t in exhausted_set:
            continue
        if t == 4:
            p = plan_iv(junk, "화상 4등급 우선 (4성 전부 제작)")
        else:
            pool = spare if reserve_iv else junk
            p = plan_direct(pool, t, f"화상 {t}등급 제작{suffix}")
        if p:
            return p
    return None


# ---------------- 구멍런 합성 · 기프트 목록 ----------------
HOLE_TARGET_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("poise", ("명경지수", "교만 조각")),
    ("sinking", ("잠식 조각", "미적 감각")),
    ("charge", ("마찰 조각",)),
)
HOLE_TARGETS_IV = {n for _, ns in HOLE_TARGET_GROUPS for n in ns}
HOLE_BUY_PRIORITY = HOLE_TARGETS_IV | {"블러디 가젯", "네뷸라이저", "트라우마 방지장"}
HOLE_UPGRADE_PRIORITY = ("명경지수", "미적 감각", "블러디 가젯", "물부리", "네뷸라이저")
BANDOLIER = "찢어진 밴돌리어"
DOUBLE_HOLE_BOSS_GIFTS = ("교만 조각", "명경지수", "잠식 조각", "미적 감각")
HOLE_KNOWN_GIFTS = HOLE_BUY_PRIORITY | {"물부리", "성대한 환대", "날카로운 실과 바늘", BANDOLIER}
_HOLE_BY_NORM = {"".join(g.split()): g for g in HOLE_KNOWN_GIFTS}


def canonical_hole_name(name: str) -> str | None:
    """OCR로 읽은 이름을 표준 구멍런 주요 기프트 이름으로 정규화. 아니면 None."""
    import difflib
    n = _norm(name)
    if len(n) < 2:
        return None
    if n in _HOLE_BY_NORM:
        return _HOLE_BY_NORM[n]
    m = difflib.get_close_matches(n, list(_HOLE_BY_NORM), n=1, cutoff=0.70)
    return _HOLE_BY_NORM[m[0]] if m else None


def hole_protected_names(floor: int | None) -> set[str]:
    """구멍런에서 합성·판매로 소모하면 안 되는 기프트 이름 집합.

    - 성대한 환대: 1~3층 보호, 4층 이상에서는 오만 자원이 충분해 재료로 활용 가능
    - 트라우마 방지장: 4층에서는 보호(보스전 정신력 방어), 5층에서는 재료로 활용 가능
    """
    keep = set(HOLE_TARGETS_IV) | {"물부리", "날카로운 실과 바늘", "블러디 가젯", "네뷸라이저"}
    if floor is None or floor < 4:
        keep.add("성대한 환대")
    if floor == 4:
        keep.add("트라우마 방지장")
    return keep


def next_hole_keyword(owned_names: set[str], exhausted_kw: set[str] | tuple[str, ...] = (),
                      *, groups=HOLE_TARGET_GROUPS) -> str | None:
    """구멍런에서 아직 목표 4등급 기프트가 남은 다음 키워드 ('poise' → 'sinking' → 'charge')."""
    done_kw = set(exhausted_kw)
    for kw, targets in groups:
        if kw in done_kw:
            continue
        if any(not has(owned_names, t) for t in targets):
            return kw
    return None


def next_hole_plan(owned: list[Gift], owned_names: set[str], floor: int | None = None,
                   exhausted_kw: set[str] | tuple[str, ...] = (), *, groups=HOLE_TARGET_GROUPS) -> Plan | None:
    """구멍런용 다음 4등급 합성 계획 (호흡 → 침잠 → 충전)."""
    kw = next_hole_keyword(owned_names, exhausted_kw, groups=groups)
    if kw is None:
        return None
    allow_four = not any(has(owned_names, t) for t in HOLE_TARGETS_IV)
    fodder = [g for g in owned if g.tier in (1, 2, 3) or (allow_four and g.tier == 4)]
    res = _steps_to_iv(_counts(fodder), 0)
    if res is None:
        return None
    combo, _, _ = res
    return Plan(kw, _pick(fodder, combo), f"구멍런 {kw} 4등급 제작")
