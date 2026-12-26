"""상점 (노말·하드 공통). 사용자 규칙 2026-11-30.

1) 구매: 코스트가 200 이상인 동안 화상 기프트 구매 (편린이 없으면 3등급 재료도 구매). 높은 등급부터.
2) 새로고침: 코스트가 200 이상이면 새로고침 (무료 일반 새로고침이 있으면 그것 먼저, 그다음 화상 키워드 새로고침) → 1)
   코스트가 200 밑이면 멈춤 (남은 돈은 보관).
3) 합성: 더 이상 합성할 수 없을 때까지 (bot/fusion.py: 불꽃의 편린 최우선 → 조합식 → 3등급 → 업화 → 2·1등급)
4) 강화: 4층부터만. 화상 4등급 → 3등급 순으로 ++ (조합식 재료는 강화 안 함)
5) 나가기 → 확인

기프트 종류(화상/진동)와 등급은 아이콘의 배지·로마 숫자로 읽음 (bot/gifticon.py, 밝기 비교).
강화 창에서는 이름이 안 읽혀서, 상점에서 살 때 저장한 아이콘 그림으로 '어떤 기프트인지' 알아냄.
"""
from __future__ import annotations

import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field

from bot.imgio import crop_box
import cv2
import numpy as np

import config
from bot import diagnostics
from bot import codes, controls, fusion, gifticon, ocr
from bot.screen import Screen

log = logging.getLogger("shop")

# ---------------- 화면 위치 (1920x1080 기준) ----------------
SLOT_X = [935, 1167, 1397, 1627]
SLOT_ICON_Y = [397, 627]                  # 진열 아이콘 중심 (위 줄 / 아래 줄)
SLOT_NAME_DY = 115                        # 아이콘 중심 → 이름 줄
SLOT_PRICE = (-13, 66, 52, 95)            # 아이콘 중심 → 가격 숫자 (저장된 진열 474칸에서 모두 숫자가 읽힘)
TIER_PRICE_MAX = {1: 158, 2: 216, 3: 271, 4: 400}    # 실제로 낸 가격의 최댓값 (구매 219건)
IV_PRICE = 300                            # 이보다 비싸면 4등급. 실측: 3등급 최대 271 / 4등급 379 이상 (8을 0으로 읽어도 301)
COST_BOX = (855, 175, 940, 235)           # 보유 코스트 숫자
BTN = {
    "buy_ok":      (1120, 725, 240, 55),  # 구매 팝업 '구매'
    "buy_cancel":  (787, 725, 240, 55),   # 구매 팝업 '취소'
    "gift_ok":     (960, 797, 300, 65),   # '기프트를 획득했습니다' 확인
    "refresh":     (1495, 183, 180, 55),  # 일반 새로고침
    "kw_refresh":  (1710, 183, 180, 55),  # 키워드 새로고침
    "kw_burn":     (499, 440, 150, 180),  # 키워드 선택 창 '화상' (합성 키워드 창과 같은 배치로 가정)
    "kw_ok":       (1176, 837, 340, 50),  # 키워드 선택 창 '새로고침' (162509 실측: 990..1361, 807..866)
    "upgrade":     (238, 587, 150, 55),   # '기프트 강화'
    "upg_go":      (1183, 878, 360, 60),  # 강화 창 '강화'
    "upg_pp":      (1545, 767, 160, 45),  # 강화 단계 '++'
    "upg_ok":      (1185, 875, 360, 60),  # 강화 확인
    "upg_cancel":  (737, 875, 360, 60),   # 강화 확인 창 '취소'
    "close":       (737, 878, 360, 60),   # 강화 창 '닫기'
    "party":       (529, 705, 160, 65),   # 상점 편성 (ref/69.png)
    "heal":        (295, 705, 160, 65),   # '수감자 회복'
    "heal_leave":  (1709, 961, 240, 80),  # 수감자 회복 패널 '나가기'
    "leave":       (1695, 958, 260, 90),  # 나가기
    "leave_ok":    (1146, 740, 290, 50),  # '상점에서 나가시겠습니까?' 확인
}
UPG_SLOTS = [(1025 + 138 * c, 385 + 140 * r) for r in range(3) for c in range(5)]   # 강화 창 보유 기프트 칸



def wanted_keywords() -> list[str]:
    """지금 층에서 살 키워드. theme.run.floor = 다음에 고를 테마팩 층 = 지금 층 + 1 (모르면 화상만)."""
    # 사용자 결정 (2026-11-30): 진동은 무시, 모든 층에서 화상에만 투자
    return ["burn"]
BUY_BURN_MIN = 100                        # 화상 기프트 구매 최소 코스트 (1코스트 화상도 놓치지 않고 구매)
BUY_MIN = 200                             # 새로고침·편린 재료(비화상 3등급) 구매 최소 코스트
MAX_REFRESH = 10                          # 안전장치
MAX_PAID_REFRESH = 2                      # 코스트를 쓰는 새로고침은 상점마다 최대 2번 (사용자 결정 2026-11-30)
UPGRADE_FROM_FLOOR = 4                    # 강화는 4층부터
SHARD_UPGRADE_COST = 300                  # 4층부터 편린 '++' 비용을 남기고 산다 (사용자 결정 2026-12-25)
UPGRADE_TIERS = (4, 3)                    # 화상 4등급 → 3등급 순으로 강화

# 화상 조합식 재료 — 강화하지 않음 (조합식 목록은 bot/fusion.py)
BURN_INGREDIENTS = fusion.BURN_INGREDIENTS
KO = {"burn": "화상", "vibration": "진동", "poise": "호흡", "sinking": "침잠", "charge": "충전"}


@dataclass
class Bought:
    name: str
    kw: str
    tier: int
    icon: np.ndarray


@dataclass
class RunShop:
    bought: list[Bought] = field(default_factory=list)       # 이번 판에 산 기프트 (아이콘 포함)
    upgraded: list[np.ndarray] = field(default_factory=list)  # 이번 판에 ++ 강화한 기프트 (강화 창 아이콘)
    last_junk_tiers: list[int] = field(default_factory=list)  # 직전 합성 후 남은 잡동사니 등급
    exhausted: set[int] = field(default_factory=set)          # 이번 판에 화상 기프트를 다 가진 등급 (합성해도 화상이 안 나옴)
    shard_done: bool = False                                  # 이번 판에 편린을 ++ 했음
    paid: int = 0                                             # 이번 상점에서 쓴 유료 새로고침 횟수

    def reset(self) -> None:
        self.bought.clear()
        self.upgraded.clear()
        self.last_junk_tiers.clear()
        self.exhausted.clear()
        self.shard_done = False
        self.paid = 0


run = RunShop()


def reset() -> None:
    run.reset()


def new_visit() -> None:
    """새 상점에 들어갈 준비. 같은 상점에서 오류로 다시 시작할 때는 부르지 않는다."""
    run.paid = 0


# ---------------- 도우미 ----------------
def _at(s: Screen, key: str, delay: float = 0.35) -> None:
    controls.click_at(s.region, *BTN[key], delay=delay)


def cost(s: Screen, frame=None) -> int | None:
    """보유 코스트. OCR은 이 글꼴의 4·9를 못 읽어서(974 → 37) 숫자 모양 비교로 읽음 (bot/digits.py)."""
    from bot import digits
    frame = s.grab() if frame is None else frame
    return digits.read(frame, [v * s.scale for v in COST_BOX], s.scale)


@dataclass
class Item:
    slot: int
    name: str
    kw: str | None
    tier: int
    cx: int          # 아이콘 중심 (프레임 픽셀)
    cy: int
    price: int | None = None

    @property
    def key(self) -> tuple:
        """진열이 다시 정렬돼도 같은 기프트를 알아보는 값."""
        return self.name, self.tier, self.price

    @property
    def price_cap(self) -> int:
        """아무리 비싸도 이 값. 가격의 8을 0으로 읽어 싸게 보는 일이 있어(약 6%) 등급별 최댓값과 함께 본다."""
        top = TIER_PRICE_MAX.get(self.tier, 400)
        return top if self.price is None else min(int(str(self.price).replace("0", "8")), max(top, self.price))


SOLD_DY = -54                             # 아이콘 중심 → 위에 뜨는 '구매 완료' 글자


def _sold(s: Screen, frame, x: int, y: int) -> bool:
    """'구매 완료' 칸 (노란-주황 배너 픽셀로 즉시 판별, 애매할 때만 OCR)."""
    sc = s.scale
    patch = crop_box(frame, (int((x - 75) * sc), int((y - 78) * sc), int((x + 75) * sc), int((y - 34) * sc)))
    if patch.size:
        b, g, r = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        px = int(np.count_nonzero((r > 190) & (g > 110) & (b < 80)))
        unit = sc * sc
        if px >= int(250 * unit):
            return True
        if px < int(80 * unit):
            return False
    box = [v * sc for v in (x - 87, y + SOLD_DY - 27, x + 88, y + SOLD_DY + 27)]
    t = ocr.squash(" ".join(l.text for l in ocr.read(frame, box)))   # 실측: 원본 '구매완료' / 밝기 변환은 깨짐
    return "구매" in t or "완료" in t


def _text(s, box):
    return ocr.squash(" ".join(l.text for l in ocr.read(s.grab(), [v * s.scale for v in box])))


def close_popup(s: Screen) -> bool:
    """'E.G.O 기프트 정보' / '획득' 창이 떠 있으면 '확인'으로 닫음 (다른 버튼 클릭을 막음)."""
    frame = s.grab()
    t = ocr.squash(" ".join(l.text for l in ocr.read(frame, [v * s.scale for v in (640, 240, 1290, 310)])))
    if "정보" in t or "획득" in t:
        log.info("상점: 떠 있는 창 닫기 (%s)", t[:20])
        _at(s, "gift_ok", 0.6)
        return True
    return False


def read_items(s: Screen, frame, skip_slots: set[int] | tuple[int, ...] = ()) -> list[Item]:
    """진열칸 8개: 이름(OCR) + 키워드 배지 + 등급. 등급 0·'구매 완료'·스킬 교체 칸은 뺌."""
    from bot import digits
    sc = s.scale
    skip = set(skip_slots)
    out = []
    for r, y in enumerate(SLOT_ICON_Y):
        for c, x in enumerate(SLOT_X):
            slot = r * 4 + c
            if slot in skip:
                continue
            cx, cy = int(x * sc), int(y * sc)
            t = gifticon.tier(frame, cx, cy, sc)
            if t == 0 or _sold(s, frame, x, y):
                continue
            dx1, dy1, dx2, dy2 = SLOT_PRICE
            price = digits.read(frame, [v * sc for v in (x + dx1, y + dy1, x + dx2, y + dy2)], sc,
                                shapes_only=True)
            if price is not None and IV_PRICE <= price < 1000:
                t = 4                           # 4등급 표시를 2등급으로 읽는 일이 있음 (2026-12-25 14:35 진짜 편린 379)
            ny = y + SLOT_NAME_DY
            box = [v * sc for v in (x - 110, ny - 22, x + 110, ny + 22)]
            # 1차 OCR(1.5배)에서 바로 화상 이름이 나오면 2.5배 생략 (속도 ↑); 모호할 때만 2.5배 재시도
            n1 = " ".join(l.text for l in ocr.read(frame, box, upscale=1.5)).strip()
            canon = fusion.canonical_burn_name(n1)
            raw_name = n1
            kw_raw = None
            if canon is None:
                kw_raw = gifticon.keyword(frame, cx, cy, sc)
                if kw_raw == "burn" or len("".join(n1.split())) <= 3:
                    n2 = " ".join(l.text for l in ocr.read(frame, box, upscale=2.5)).strip()
                    canon = fusion.canonical_burn_name(n2)
                    raw_name = n2 if canon else max((n1, n2), key=len)
            if canon in fusion.BURN_IV and price is not None and price < IV_PRICE:
                log.info("상점: '%s'를 %s(으)로 읽었지만 가격이 %d이라 다른 기프트로 봄", raw_name, canon, price)
                canon, raw_name = None, ""      # 비슷한 이름이 남으면 나중에 그 기프트를 가진 것으로 셀 수 있음
            burn_name = canon
            name = burn_name or raw_name
            # 화상은 이름으로 판단 (배지 모양은 화상/파열 구분이 안 됨). 배지는 진동 표시 정도로만
            kw = "burn" if burn_name else kw_raw
            if kw == "burn" and not burn_name:
                kw = None                       # 배지만 화상처럼 보이는 경우(파열 등)는 믿지 않음
            out.append(Item(slot, name, kw, t, cx, cy, price))
    return out


def _same_price(paid: int, shown: int) -> bool:
    """낸 값과 진열 가격이 같은지. 진열 가격은 8을 0으로 읽는 일이 있어 둘을 같게 본다."""
    return str(paid).replace("8", "0") == str(shown).replace("8", "0")


def _buy(s: Screen, it: Item, frame) -> bool:
    """칸 클릭 → 구매 → 획득 확인. 코스트가 줄었는지로 성공 확인 (가격 글꼴은 OCR이 잘 틀려서)."""
    before = cost(s, frame)
    icon = gifticon.shop_icon(frame, it.cx, it.cy, s.scale)
    r, c = divmod(it.slot, 4)
    controls.click_at(s.region, SLOT_X[c], SLOT_ICON_Y[r], 100, 90, delay=0.5)
    _at(s, "buy_ok", 0.7)
    after = cost(s)
    if after is None:
        time.sleep(0.25)
        after = cost(s)
    cheaper = before is not None and after is not None and after < before
    if not cheaper and not (s.exists("entry/popup_gift_acquired") or "획득" in _text(s, (640, 240, 1290, 310))):
        log.info("상점: %s 못 삼 (코스트 부족?) → 취소", it.name)
        _at(s, "buy_cancel", 0.4)
        close_popup(s)                    # 구매 창 대신 '기프트 정보' 창이 떴을 수 있음
        return False
    from bot import fusion_ui, theme
    name = it.name
    if cheaper and it.price is not None and not _same_price(before - after, it.price):
        got = fusion_ui.read_result_name(s, s.grab()).strip()
        codes.report("SHP-204", "%s %d을 골랐는데 %d을 냄, 획득 창 이름 %s", it.name, it.price, before - after, got or "못 읽음")
        name = got                        # 다른 기프트를 산 것이므로 고른 이름으로 기록하지 않는다
    _at(s, "gift_ok", 0.5)
    owned_name = fusion.canonical_burn_name(name) or fusion.canonical_hole_name(name) or name
    if owned_name:
        theme.run.owned.add(owned_name)
    run.bought.append(Bought(owned_name, it.kw or "", it.tier, icon))
    log.info("상점: %s 구매 (%s %d등급, 진열 가격 %s, 코스트 %s → %s)", owned_name, KO.get(it.kw, "?"), it.tier,
             "못 읽음" if it.price is None else it.price, before, after)
    return True


SLOT_AREA = (820, 320, 1750, 780)          # 진열칸 영역 (커서가 있으면 설명창이 떠서 가림)


def _clean_frame(s: Screen):
    """떠 있는 창을 닫고, 커서를 진열칸 밖으로 뺀 뒤 화면이 멈추면 찍음."""
    close_popup(s)
    controls.park(s.region, avoid=[SLOT_AREA])
    prev = s.grab()
    for _ in range(5):
        time.sleep(0.10)
        cur = s.grab()
        if float(np.mean(cv2.absdiff(prev, cur))) < 1.0:
            return cur
        prev = cur
    return prev


def burn_left(s: Screen) -> list[Item]:
    """지금 진열에 남은(안 산) 화상 기프트."""
    return [i for i in read_items(s, _clean_frame(s)) if i.kw == "burn"]


def buy_priority(s: Screen, allow_shard: bool = True,
                 needed_tiers: set[int] | tuple[int, ...] = (3,), reserve: int = 0) -> set[int]:
    """화상 기프트 우선 구매(>= 100). 부족한 조합식 재료를 최우선으로, 편린 재료는 allow_shard=True이고 코스트 >= 200일 때만.

    reserve: 사고 난 뒤 이만큼 남지 않으면 사지 않는다."""
    from bot import theme
    done: set[tuple] = set()              # 이번 진열에서 산 것 / 비싸서 못 산 것 (새로고침하면 새로 시작)
    failed: set[int] = set()              # 코스트 부족 등으로 못 산 칸 → 같은 진열에서 재시도 방지
    kws = wanted_keywords()
    tier_set = set(needed_tiers) & {1, 2, 3}
    # 하나를 사면 남은 기프트의 자리가 바뀐다 → 살 때마다 다시 읽는다 (2026-12-26 3층: '재에서 재로' 148 자리를
    # 눌렀는데 '먼지에서 먼지로' 231을 삼). 못 샀으면 그대로라 다시 읽지 않는다.
    shelf: list[Item] | None = None

    for _ in range(8):
        frame = _clean_frame(s)
        c = cost(s, frame)
        if c is None:
            return failed
        if c < BUY_BURN_MIN:
            log.info("상점: 코스트 %d < %d → 구매 멈춤 (보관)", c, BUY_BURN_MIN)
            return failed
        if shelf is None:
            shelf = read_items(s, frame)
            if not shelf:
                time.sleep(0.3)
                frame = _clean_frame(s)
                shelf = read_items(s, frame)
        owned_names = set(theme.run.owned)
        missing_ings = fusion.missing_recipe_ingredients(owned_names)
        need_shard = (allow_shard and c >= BUY_MIN
                      and not fusion.has(owned_names, fusion.SHARD))
        cands = [
            i for i in shelf
            if i.key not in done and (i.kw in kws or (need_shard and i.tier in tier_set))
            and (not reserve or c - i.price_cap >= reserve or i.name == fusion.SHARD)    # 진짜 편린은 남길 돈보다 먼저
        ]
        if not cands:
            return failed

        def _rank(item: Item) -> tuple[int, int]:
            if item.name == fusion.SHARD:
                return (-1, 0)
            if item.kw in kws:
                is_missing_ing = bool(item.name and any(fusion.has({item.name}, ing) for ing in missing_ings))
                return (0 if is_missing_ing else 1, -item.tier)
            return (2, -item.tier)

        cands.sort(key=_rank)
        it = cands[0]
        if it.kw not in kws:
            log.info("상점: 편린 재료로 %d등급 %s 구매 시도", it.tier, it.name)
        done.add(it.key)                  # 샀으면 '구매 완료', 못 샀으면 비쌈 → 다음 후보 (더 싼 게 있을 수 있음)
        if _buy(s, it, frame):
            shelf = None
        else:
            failed.add(it.slot)
    return failed


def buy_last_fodder(s: Screen) -> bool:
    """하나만 더 사면 편린 합성이 될 때, 진열에서 그 재료를 가장 싼 것으로 하나 산다."""
    needed = fusion.completing_iv_tiers([fusion.Gift(i, t, None) for i, t in enumerate(run.last_junk_tiers)])
    if not needed:
        return False
    frame = _clean_frame(s)
    c = cost(s, frame)
    shelf = read_items(s, frame)
    if c is not None and any(i.name == fusion.SHARD and c >= i.price_cap for i in shelf):
        return False                       # 진짜 편린을 살 수 있으면 재료는 필요 없다
    items = [i for i in shelf if i.kw != "burn" and i.tier in needed]
    for it in sorted(items, key=lambda i: i.price_cap):
        if c is None or c < it.price_cap:
            break
        log.info("상점: 편린 재료로 %d등급 %s 구매 시도", it.tier, it.name)
        if _buy(s, it, frame):
            run.last_junk_tiers.append(it.tier)
            return True
    return False


def _shot(s: Screen, tag: str) -> None:
    """키워드 새로고침 단계별 화면 저장 (debug/shop_kw/HHMMSS_순서_단계.png) — 코스트가 얼마나 빠지는지 확인용."""
    if not config.DEBUG:
        return
    try:
        diagnostics.evidence(tag, s.grab(), category="shop_kw")
    except Exception as e:  # noqa: BLE001  (저장 실패해도 진행)
        log.debug("상점 화면 저장 실패: %s", e)


def _refresh_display(s: Screen, key: str, previous, balance=None):
    """기존 진열이 바뀌고 새 진열과 코스트가 안정된 경우만 2초 대기를 단축한다."""
    from bot.states import State, is_state
    box = [v * s.scale for v in SLOT_AREA]
    def sample(frame):
        return cv2.resize(crop_box(frame, box), (160, 80), interpolation=cv2.INTER_AREA)

    old = sample(previous)
    _at(s, key, 0.05)
    start = time.monotonic()
    last = last_cost = None
    stable = 0
    for target in (0.70, 0.85, 1.0, 1.15, 1.30, 1.45, 1.60, 1.75, 1.90):
        time.sleep(max(0, target - (time.monotonic() - start)))
        frame = s.grab()
        view = sample(frame)
        current = cost(s, frame)
        ready = (current is not None and (key == "refresh" or (balance is not None and current < balance))
                 and cv2.absdiff(view, old).mean() >= 5
                 and last is not None and last_cost == current and cv2.absdiff(view, last).mean() < 1)
        stable = stable + 1 if ready else 0
        if stable >= 2 and is_state(s, State.SHOP, frame, fast=True):
            diagnostics.event("refresh_wait", button=key, elapsed=round(time.monotonic()-start, 3), stable=True)
            return
        last, last_cost = view, current
    time.sleep(max(0, 2.0 - (time.monotonic() - start)))
    diagnostics.event("refresh_wait", button=key, elapsed=round(time.monotonic()-start, 3), stable=False)


def keyword_refresh(s: Screen, kw: str = "burn") -> bool:
    from bot import fusion_ui
    previous = s.grab()
    before = cost(s, previous)
    _shot(s, "1_before")
    _at(s, "kw_refresh", 0.8)
    _shot(s, "2_popup")                   # 키워드 선택 창 (가격 표시 확인)
    title = _text(s, (560, 140, 1140, 220))
    if "키워드" not in title and "새로고침" not in title:
        codes.report("SHP-201", "읽은 제목 %s", title[:20] or "없음")
        return False
    pos = fusion_ui.KW_POS.get(kw, BTN["kw_burn"][:2])
    controls.click_at(s.region, *pos, 150, 180, delay=0.3)
    _shot(s, "3_burn_selected")
    _refresh_display(s, "kw_ok", previous, before)
    _shot(s, "4_after")
    after = cost(s)
    if after is None:
        time.sleep(0.25)
        after = cost(s)
    ok = (before is not None and after is not None and after < before) or (
        "키워드" not in _text(s, (560, 140, 1140, 220))
    )
    log.info("상점: 키워드 새로고침(%s) %s (코스트 %s → %s)", KO.get(kw, kw), "완료" if ok else "실패", before, after)
    return ok


def keyword_refresh_burn(s: Screen) -> bool:
    return keyword_refresh(s, "burn")


# ---------------- 합성 ----------------
MAX_FUSIONS = 12                          # 한 상점에서 합성 최대 횟수 (안전장치)


def fuse_all(s: Screen, last_floor: bool = False) -> None:
    """더 이상 합성할 수 없을 때까지 합성 (판단: bot/fusion.py, 화면: bot/fusion_ui.py)."""
    from bot import fusion_ui, theme
    if not fusion_ui.is_open(s) and not fusion_ui.open_window(s):
        codes.report("FUS-205")
        return
    try:
        # 키워드를 고르기 전에는 목록 위에 '키워드를 선택해주세요' 안내가 덮여 있어서 목록을 못 읽음 → 화상부터 고름
        fusion_ui.select_keyword(s, "burn")
        exhausted = run.exhausted          # 다음 상점에서도 기억해 같은 시도와 취소를 되풀이하지 않는다
        if not fusion.has(set(theme.run.owned), fusion.SHARD):
            exhausted.discard(4)           # 꼭 필요한 편린이 없으면 상점마다 한 번은 다시 확인
        cached: tuple[list, list] | None = None
        slot_retry = False
        bad_recipes = 0                    # 실패한 조합식 수. 하나가 안 돼도 나머지 합성은 계속한다
        fused = 0
        for _ in range(MAX_FUSIONS + 4):
            if fused >= MAX_FUSIONS:
                break
            reused = cached is not None
            items, recipes = cached if cached is not None else fusion_ui.read_inventory(s, bad_recipes)
            cached = None
            owned = [fusion.Gift(i, it.tier, it.kw) for i, it in enumerate(items)]
            recs = [fusion.Gift(i, it.tier, "burn") for i, it in enumerate(recipes)]
            names = set(theme.run.owned)
            clipped = [i for i, it in enumerate(items) if not fusion_ui.badge_visible(it.y)]
            if clipped and not recipes:
                codes.report("FUS-101", "%s", [(items[i].view, items[i].x, items[i].y, items[i].tier) for i in clipped])
                owned = [g for g in owned if g.slot not in clipped]
            owned = [g for g in owned if not items[g.slot].unsure]     # 합성 직후 빛이 남은 칸 (FUS-103)
            junk = [g for g in owned if fusion.burn_fodder(g.tier, g.kw)]
            protected = [(it.view, it.x, it.y, it.kw) for it in items if it.tier == 4]
            if protected:
                log.info("합성: IV 재료 제외 (화면, x, y, 배지) %s", protected)
            log.info("합성: 보유 %d개 (화상 %d, 잡동사니 %d: %s), 합성 가능 조합식 %d개, 편린 %s",
                     len(owned), sum(g.kw == "burn" for g in owned), len(junk),
                     "".join(f"{'I' * g.tier if g.tier < 4 else 'IV'} " for g in sorted(junk, key=lambda g: -g.tier)).strip(),
                     len(recs), "있음" if fusion.has(names, fusion.SHARD) else "없음")
            plan = fusion.next_plan(owned, recs, names, last_floor, exhausted=exhausted)
            if plan is None:
                run.last_junk_tiers = [g.tier for g in junk]
                log.info("합성: 더 할 합성 없음 → 강화로")
                break
            log.info("합성 %d: %s ← 재료 %s (%d점) — %s", fused + 1, plan.target,
                     [f"{'I' * g.tier if g.tier < 4 else 'IV'}" for g in plan.parts], plan.score, plan.why)
            name = fusion_ui.run_plan(s, plan, items, recipes)
            if name == fusion_ui.EXHAUSTED:
                exhausted.add(fusion.result_tier(plan.score))
                # 재료를 빼면 목록이 그대로라고 보고 다시 쓴다. 달라졌으면 누르기 전 아이콘 확인에서 걸려 다시 읽는다.
                if any(it.view > 0 for it in items):
                    fusion_ui.reset_view()
                cached = (items, recipes)
                continue
            if name == fusion_ui.STALE_SLOT and reused and fusion_ui.is_open(s):
                log.info("합성: 읽어 둔 목록과 달라짐 → 목록을 다시 읽음")
                fusion_ui.reset_view()
                continue
            if name == fusion_ui.STALE_SLOT:
                run.last_junk_tiers = [g.tier for g in junk]
                if slot_retry or not fusion_ui.is_open(s):
                    break
                slot_retry = True
                # 부분 선택은 예상 등급 0으로도 남아 있을 수 있어 창을 다시 연다.
                fusion_ui._at(s, "close", 0.7)
                if fusion_ui.is_open(s) or not fusion_ui.open_window(s):
                    break
                fusion_ui.select_keyword(s, "burn")
                codes.report("FUS-102")
                continue
            if name is None and plan.kind == "recipe" and fusion_ui.is_open(s):
                bad_recipes += 1
                log.info("합성: 조합식 실패 → 이 조합식을 빼고 계속 (%d개째)", bad_recipes)
                fusion_ui.reset_view()
                continue
            if name is None:
                run.last_junk_tiers = [g.tier for g in junk]
                break
            fused += 1
            if plan.kind == "recipe":
                exhausted.clear()          # 재료로 쓴 화상 기프트는 다시 얻을 수 있다
            canon = fusion.canonical_burn_name(name) or name
            log.info("합성 결과: %s", canon or "(이름 못 읽음)")
            if canon:
                theme.run.owned.add(canon)
            if plan.kind == "burn":
                used_slots = {g.slot for g in plan.parts}
                rem_junk = [g for g in junk if g.slot not in used_slots]
                run.last_junk_tiers = [g.tier for g in rem_junk]
                next_names = names | ({canon} if canon else set())
                more_burn = fusion.next_plan(rem_junk, [], next_names, last_floor, exhausted=exhausted) is not None
                maybe_ing = (not canon) or any(fusion.has({canon}, ing) for ing in fusion.BURN_INGREDIENTS)
                if not more_burn and not maybe_ing:
                    log.info("합성: 남은 잡동사니 %d개로 추가 합성 불가 → 재스캔 생략 후 종료", len(rem_junk))
                    break
    finally:
        # 합성 창은 '닫기'만 누르면 재료 슬롯이 자동 해제되며 닫힘 (빈 슬롯 3칸 클릭 불필요)
        if fusion_ui.is_open(s):
            controls.click_at(s.region, *fusion_ui.BTN["close"], delay=0.8)


# ---------------- 강화 ----------------
UPG_COIN = (5, 25)                        # 강화 창 코스트 칸 왼쪽에 걸린 동전 조각의 최소 (폭, 높이). 실측: '4' 옆 높이 40 넘음, '90' 옆 7x35
UPG_COST_BOX = (1522, 128, 1645, 182)     # 강화 창 오른쪽 위 코스트 (상점 코스트 칸은 가려짐)
                                          # 1535부터면 '302'의 3이 잘림 (2026-12-26 사진 181장 중 150장 → 1522는 모두 읽음)
UPG_NAME_BOX = (455, 262, 840, 405)       # 강화 창 왼쪽: 고른 기프트 이름 칸
UPG_DIM = 30                              # 아이콘이 이보다 어두우면 강화 못 하는 칸 (실측: 어두운 칸 8~23 / 보통 40~70)


UPG_PICKED_EDGE = 110                     # 칸 위쪽 테두리 밝기. 실측: 선택되거나 커서가 올라간 칸 128~171 / 보통 13~81
UPG_PICKED_BURN = 0.87                    # 테두리를 가린 화상 배지 점수. 실측: 화상 0.90~0.91 / 다른 배지 최대 0.84
UPG_PICKED_MAYBE = 0.78                   # 그림이 밝은 화상 기프트는 0.80까지 내려감 → 이 구간은 왼쪽 이름까지 맞아야 화상
UPG_PAY_BOX = (300, 725, 820, 800)        # 확인 창 '코스트 300을(를) 소모하여 강화를 …'
UPG_PLUS_EDGE = (1335, 744, 1455, 754)    # 확인 창 '+' 버튼 위 테두리
UPG_PP_EDGE = (1490, 744, 1605, 754)      # 확인 창 '++' 버튼 위 테두리
UPG_NOTICE_BOX = (1480, 50, 1920, 190)    # 오른쪽 위 '강화에 필요한 코스트가 부족합니다' 안내


def _upg_dialog(s: Screen) -> tuple[bool, bool, int | None]:
    """강화 확인 창의 (열렸는지, ++가 골라졌는지, 소모할 코스트).

    코스트가 모자라면 '++'를 눌러도 '+'가 골라진 채 안내만 뜬다 (2026-12-25 15:06: 291로 300짜리를 눌러 +만 됨).
    고른 버튼은 위 테두리가 밝다. 실측: ++ 고름 = + 29 / ++ 52~60, + 고름 = + 61 / ++ 40."""
    frame, sc = s.grab(), s.scale
    text = ocr.squash(" ".join(l.text for l in ocr.read(frame, [v * sc for v in UPG_PAY_BOX])))
    if "소모하여" not in text:
        return False, False, None

    def edge(box) -> float:
        crop = crop_box(frame, [int(v * sc) for v in box])
        return float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).mean(axis=1).max()) if crop.size else 0.0
    plus, pp = edge(UPG_PLUS_EDGE), edge(UPG_PP_EDGE)
    notice = ocr.squash(" ".join(l.text for l in ocr.read(frame, [v * sc for v in UPG_NOTICE_BOX])))
    pay = re.search(r"(\d{2,4})을", text)
    chosen = pp > plus + 10 and plus < 45 and "필요한코스트" not in notice and "부족" not in notice
    return True, chosen, int(pay.group(1)) if pay else None


def _upgrade_pp(s: Screen, budget: int, allow_plus: bool = False) -> int | None:
    """고른 기프트를 ++ 강화하고 쓴 코스트를 돌려준다. 0 = 강화하지 않음, None = 눌렀지만 결과를 확인하지 못함.

    allow_plus: ++ 비용이 모자라면 +라도 한다 (마지막 상점에서만. 남겨도 쓸 곳이 없다)."""
    _at(s, "upg_go", 0.6)
    _at(s, "upg_pp", 0.3)
    opened = chosen = False
    pay = None
    for attempt in range(2):
        if attempt:
            time.sleep(0.3)
        opened, chosen, pay = _upg_dialog(s)
        if chosen and pay:
            break
    plus = False
    if allow_plus and opened and not chosen and pay and pay <= budget:
        # 클릭이 빠져 +가 골라진 것일 수 있다 → ++를 한 번 더 눌러 보고, 그래도 +이고 비용이 같을 때만 +로 한다
        _at(s, "upg_pp", 0.5)
        first = pay
        opened, chosen, pay = _upg_dialog(s)
        plus = opened and not chosen and pay == first
    if not ((chosen or plus) and pay and pay <= budget):
        codes.report("UPG-102", "코스트 %d, 확인 창 %s, 표시 비용 %s",
                     budget, "열림" if opened else "안 열림", pay, photo=True)
        time.sleep(0.3)                    # 취소하기 전에 '당시' 사진이 찍힐 시간
        if opened:                         # 창이 안 열렸을 때 이 자리는 강화 창의 '닫기'라서 누르면 안 됨
            _at(s, "upg_cancel", 0.5)
        return 0
    if plus:
        log.info("강화: ++ 비용이 모자라 +로 강화 (비용 %d)", pay)
    _at(s, "upg_ok", 0.9)
    for attempt in range(4):
        if attempt:
            time.sleep(0.4)
        if _upg_cost(s) == budget - pay:
            return pay
    return None


def _upg_cost(s: Screen) -> int | None:
    from bot import digits
    frame, box = s.grab(), [v * s.scale for v in UPG_COST_BOX]
    value = digits.read(frame, box, s.scale, shapes_only=True)
    if value is None:
        # 한두 자리 코스트는 가운데로 모여 왼쪽 동전 그림이 칸에 걸린다 → 동전을 빼고 다시 읽음 (2026-12-26 16:20 '4')
        coin = digits.left_icon_width(crop_box(frame, box), *(v * s.scale for v in UPG_COIN))
        if coin:
            value = digits.read(frame, [box[0] + coin, *box[1:]], s.scale, shapes_only=True)
    return digits.read(frame, box, s.scale) if value is None else value


def _upg_picked(frame, x, y, sc) -> bool:
    """주황 테두리(선택됨 또는 커서가 올라감)가 있는 칸인지 밝기로 판단."""
    crop = crop_box(frame, [int(v * sc) for v in (x - 30, y - 58, x + 45, y - 50)])
    return bool(crop.size) and float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).mean(axis=1).max()) > UPG_PICKED_EDGE


def _picked_burn_score(frame, x, y, sc) -> float:
    """테두리가 지나가는 자리를 빼고 비교한 화상 배지 모양 점수 (0~1).

    선택된 칸은 테두리가 배지에 겹쳐 fusion_ui._keyword 가 읽지 못한다."""
    crop = crop_box(frame, [int(v * sc) for v in (x + 10, y + 15, x + 75, y + 75)])
    tpl = gifticon._kw_tpl("burn")
    if not crop.size or tpl is None:
        return 0.0
    border = np.zeros(crop.shape[:2], np.uint8)
    line = [(int(a * sc), int(b * sc)) for a, b in ((44, -30), (44, 23), (26, 41), (-30, 41))]
    cv2.polylines(border, [np.int32(line)], False, 255, max(1, round(9 * sc)))
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray[border > 0] = 0
    shape, free = gifticon._shape(gray), border == 0
    best = 0.0
    for k in (1.2, 1.3, 1.4):
        t = cv2.resize(tpl, None, fx=k * sc, fy=k * sc, interpolation=cv2.INTER_NEAREST)
        h, w = t.shape
        for top in range(int(5 * sc), min(int(20 * sc), shape.shape[0] - h + 1)):
            for left in range(int(9 * sc), min(int(21 * sc), shape.shape[1] - w + 1)):
                ok = free[top:top + h, left:left + w]
                a, b = shape[top:top + h, left:left + w][ok].astype(float), t[ok].astype(float)
                if a.size < 2:
                    continue
                a, b = a - a.mean(), b - b.mean()
                norm = float(np.sqrt((a * a).sum() * (b * b).sum()))
                if norm:
                    best = max(best, float((a * b).sum()) / norm)
    return best


def _picked_is_burn(s: Screen, frame, x, y, alone: bool) -> bool:
    """테두리가 있는 칸이 화상 기프트인지. 배지 모양이 애매하면 왼쪽 이름이 화상 기프트일 때만 인정한다.

    테두리가 둘 이상이면(선택된 칸 + 커서) 왼쪽 이름이 어느 칸 것인지 알 수 없어 이름을 쓰지 않는다."""
    from bot import fusion_ui
    score = _picked_burn_score(frame, x, y, s.scale)
    if score >= UPG_PICKED_BURN:
        return True
    if score < UPG_PICKED_MAYBE or not alone:
        return False
    name = fusion_ui.read_result_name(s, frame, UPG_NAME_BOX).strip().rstrip("+")
    return "".join(name.split()) in {"".join(n.split()) for n in fusion.BURN_GIFTS}


def _upgrade_candidates(s: Screen, frame, skipped: Counter | None = None) -> list[tuple[int, int, int]]:
    """강화 창 목록(등급 순 정렬)에서 강화할 화상 기프트 [(칸 x, 칸 y, 등급)] — 4등급 → 3등급.
    아이콘은 합성 창과 같은 크기(상점의 약 1.32배)라 그 배율로 등급·배지를 읽음. 어두운 칸(강화 불가)은 뺌.
    skipped를 주면 3·4등급인데 뺀 칸을 이유별로 센다."""
    skipped = Counter() if skipped is None else skipped
    from bot import fusion_ui
    sc = s.scale
    out = []
    picked = [p for p in UPG_SLOTS if _upg_picked(frame, *p, sc)]
    for x, y in UPG_SLOTS:
        cx, cy = int(x * sc), int(y * sc)
        t = gifticon.tier(frame, cx, cy, fusion_ui.ICON_SCALE * sc)
        if t not in UPGRADE_TIERS:
            continue
        if (fusion_ui._keyword(frame, x, y, sc) != "burn"
                and not ((x, y) in picked and _picked_is_burn(s, frame, x, y, len(picked) == 1))):
            skipped["화상 아님"] += 1
            continue
        h = int(35 * sc)
        patch = crop_box(frame, (cx - h, cy - h, cx + h, cy + h))
        if not patch.size or float(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).mean()) < UPG_DIM:
            skipped["어두움"] += 1
            continue
        if any(_same_upg(u, frame, cx, cy, sc) for u in run.upgraded):
            skipped["이미 강화"] += 1
            continue
        out.append((x, y, t))
    out.sort(key=lambda v: UPGRADE_TIERS.index(v[2]))
    return out


def _upg_icon(frame, cx, cy, sc) -> np.ndarray:
    h = int(40 * sc)
    patch = crop_box(frame, (cx - h, cy - h, cx + h, cy + h))
    return gifticon._eq(patch) if patch.size else np.empty((0, 0), np.uint8)


def _same_upg(saved, frame, cx, cy, sc) -> bool:
    if not saved.size:
        return False
    h = int(62 * sc)
    patch = crop_box(frame, (cx - h, cy - h, cx + h, cy + h))
    if not patch.size:
        return False
    c = gifticon._eq(patch)
    if saved.shape[0] > c.shape[0] or saved.shape[1] > c.shape[1]:
        return False
    return float(cv2.matchTemplate(c, saved, cv2.TM_CCOEFF_NORMED).max()) >= 0.85


def upgrade_burn(s: Screen, last_floor: bool = False) -> None:
    # 강화할 수 있는 기프트를 고르면 코스트 칸이 '404 ▸ 304'로 바뀌어 잘못 읽힌다 → 열기 전에 읽고 쓴 만큼 뺀다
    budget = cost(s)
    _at(s, "upgrade", 0.8)
    title = _text(s, (650, 100, 1270, 210))
    if "강화" not in title and _upg_cost(s) is None:
        codes.report("UPG-201", "읽은 제목 %s", title[:20] or "없음")
        return
    from bot import fusion_ui, theme
    pages = 0
    attempted = set()
    tried = []                             # 앞 화면에서 이미 눌러 본 기프트. 목록이 거의 안 움직여도 다시 누르지 않게
    found, skipped = False, []             # skipped: 화면별 집계 (같은 칸이 여러 화면에 보일 수 있어 더하지 않음)
    while True:
        frame = s.grab()
        seen = Counter()
        cands = [c for c in _upgrade_candidates(s, frame, seen) if c[:2] not in attempted
                 and not any(_same_upg(icon, frame, int(c[0] * s.scale), int(c[1] * s.scale), s.scale) for icon in tried)]
        if not cands:
            skipped.append(dict(seen))
            if pages >= 4:
                break
            box = [v * s.scale for v in (946, 310, 1670, 745)]
            controls.hover(*controls.to_screen(s.region, 1350, 530))
            controls.scroll(-3)
            time.sleep(0.45)
            before_list, after_list = (crop_box(f, box) for f in (frame, s.grab()))
            if not before_list.size or np.mean(cv2.absdiff(before_list, after_list)) < 1:
                break
            pages += 1
            tried += [_upg_icon(frame, int(x * s.scale), int(y * s.scale), s.scale) for x, y in attempted]
            attempted.clear()
            continue
        found = True
        x, y, t = cands[0]
        attempted.add((x, y))
        snap = _upg_icon(frame, int(x * s.scale), int(y * s.scale), s.scale)
        if budget is None:
            budget = _upg_cost(s)
        if budget is None or budget < 50:
            break
        controls.click_at(s.region, x, y, 90, 90, delay=0.5)
        raw_name = fusion_ui.read_result_name(s, s.grab(), UPG_NAME_BOX).strip().rstrip("+").strip()
        name = fusion.canonical_burn_name(raw_name) or raw_name
        if name:
            theme.run.owned.add(name)
        protected = fusion.active_recipe_ingredients(set(theme.run.owned))
        if name and any(fusion.has({name}, ing) for ing in protected):
            log.info("강화: %s 는 미완성 조합식 재료 → 강화 안 함", name)
            continue
        log.info("강화: %d등급 %s 강화 시도 (코스트 %s)", t, name or "(이름 못 읽음)", budget)
        spent = _upgrade_pp(s, budget, allow_plus=True) if last_floor else _upgrade_pp(s, budget)
        if spent == 0:
            continue
        if spent is None:
            codes.report("UPG-202", "%s", name or t)
            if config.DEBUG:
                diagnostics.evidence("unverified", s.grab(), category="upgrade")
            break
        run.upgraded.append(snap)
        run.shard_done = run.shard_done or name == fusion.SHARD
        log.info("강화: %d등급 화상 기프트 강화 완료 (코스트 %s → %s)", t, budget, budget - spent)
        budget -= spent
    if not found:
        codes.report("UPG-101", "코스트 %s, 3·4등급에서 뺀 칸(화면별) %s", budget,
                     " / ".join(", ".join(f"{k} {v}" for k, v in page.items()) or "없음" for page in skipped),
                     photo=True)
        time.sleep(0.3)                    # 창을 닫기 전에 '당시' 사진이 찍힐 시간
    _at(s, "close", 0.6)
    # 첫 닫기가 강화 확인 팝업만 취소한 경우, 강화 창이 남았는지 확인한다.
    if "강화" in _text(s, (650, 100, 1270, 210)):
        _at(s, "close", 0.6)


# ---------------- 상점 전체 흐름 ----------------
# 가격은 가운데 정렬이라 자릿수에 따라 동전 그림 위치가 바뀜 → 넓게 잡고 동전(동그라미)은 digits.segment가 뺌
REFRESH_PRICE_BOX = (1440, 224, 1600, 252)     # 일반 새로고침 아래 가격 (0이면 무료)
KW_REFRESH_PRICE_BOX = (1650, 224, 1810, 252)  # 키워드 새로고침 아래 가격


def _price(s: Screen, box) -> int | None:
    from bot import digits
    return digits.read(s.grab(), [v * s.scale for v in box], s.scale)


def current_floor() -> int | None:
    from bot import theme
    return theme.run.floor - 1 if theme.run.floor else None


def _leave_shop(s: Screen) -> None:
    log.info("상점: 나가기 (코스트 %s)", cost(s))
    for attempt in range(2):
        _at(s, "leave", 0.6)
        title = _text(s, (560, 420, 1360, 620))
        if "나가시겠" in title or "상점에서" in title:
            _at(s, "leave_ok", 0.05)
            return
        if not attempt:
            close_popup(s)
    codes.report("SHP-203")


def on_shop(s: Screen, leave: bool = True) -> None:
    from bot import profiles, theme
    if profiles.current().uses_hole:
        on_shop_hole(s, leave=leave)
        return
    controls.park(s.region)
    time.sleep(0.3)
    floor = current_floor()
    log.info("상점: %s층, 코스트 %s, 살 키워드 %s", floor if floor else "?", cost(s),
             " → ".join(KO[k] for k in wanted_keywords()))
    late = floor is not None and floor >= UPGRADE_FROM_FLOOR
    last = (floor or 0) >= 5

    def has_shard() -> bool:
        return fusion.has(set(theme.run.owned), fusion.SHARD)

    if late and not has_shard():
        # 보관 기록은 지난 상점 것이라 그 뒤에 얻은 기프트가 빠져 있다 → 먼저 합성해 재료가 얼마나 모자란지 안다
        fuse_all(s)
        close_popup(s)

    def completing() -> set[int]:
        return fusion.completing_iv_tiers([fusion.Gift(i, t, None) for i, t in enumerate(run.last_junk_tiers)])

    def purchase() -> int:
        """편린 재료 → 화상 순으로 사고, 남겨야 할 코스트를 돌려준다."""
        if late and not has_shard():
            buy_last_fodder(s)                 # 편린을 얻는 것이 먼저라 강화 비용을 남기지 않고 산다
        keep = SHARD_UPGRADE_COST if late and not run.shard_done else 0
        if last:                               # 마지막 상점: 강화할 편린이나 돈이 없으면 남겨도 쓸 곳이 없다
            junk = [fusion.Gift(i, t, None) for i, t in enumerate(run.last_junk_tiers)]
            c = cost(s)
            if (c is not None and c < keep) or not (has_shard() or completing() or fusion.plan_iv(junk, "")):
                keep = 0
        if keep and not has_shard() and completing():
            keep += TIER_PRICE_MAX[3]          # 새로고침 뒤에 나올 재료 값
        buy_priority(s, allow_shard=False, reserve=keep)
        return keep

    keep = purchase()
    for i in range(MAX_REFRESH):
        close_popup(s)
        c = cost(s)
        if c is None or c < BUY_MIN:
            log.info("상점: 코스트 %s < %d → 새로고침 멈춤", c, BUY_MIN)
            break
        free = _price(s, REFRESH_PRICE_BOX)
        if free == 0:
            log.info("상점: 무료 일반 새로고침 (%d번째)", i + 1)
            _refresh_display(s, "refresh", s.grab())
        else:
            if run.paid >= MAX_PAID_REFRESH:
                log.info("상점: 유료 새로고침 %d번 다 씀 → 멈춤", MAX_PAID_REFRESH)
                break
            price = _price(s, KW_REFRESH_PRICE_BOX)
            if price is None or not 0 < price < 1000:
                codes.report("SHP-202", "읽은 값 %s", price)
                break
            run.paid += 1
            # 새로고침 후에도 200 이상 남아야 나온 화상 기프트를 살 수 있음 (실측: 223에서 210 새로고침 → 13, 살 돈 없음)
            need = max(keep, BUY_MIN + min(keep, SHARD_UPGRADE_COST))
            if c - price < need:
                log.info("상점: 새로고침(%d) 하면 %d만 남음 < %d → 새로고침 멈춤", price, c - price, need)
                break
            log.info("상점: 코스트 %d → 화상 키워드 새로고침 (가격 %s, %d번째)", c, price, i + 1)
            if not keyword_refresh_burn(s):
                break
        keep = purchase()
    # 화상 구매·새로고침이 모두 끝난 뒤 여유 코스트(>=200)가 남고 편린이 없으면 부족한 편린 재료 등급 구매
    if last and keep and not has_shard() and not fusion.plan_iv(
            [fusion.Gift(i, t, None) for i, t in enumerate(run.last_junk_tiers)], ""):
        log.info("상점: 마지막 상점에서 편린을 만들 수 없음 → 남겨 둔 코스트로 화상 구매")
        buy_priority(s, allow_shard=False)
    c_after = cost(s)
    # 4층부터는 하나로 되는 재료를 위에서 이미 샀다. 마지막 상점에서 모자란 채로 사 두면 쓸 곳이 없다.
    if not has_shard() and not (late and (last or completing())) and c_after is not None and c_after >= BUY_MIN:
        junk = [fusion.Gift(i, t, None) for i, t in enumerate(run.last_junk_tiers)]
        needed = fusion.needed_iv_fodder_tiers(junk)
        log.info("상점: 편린 미보유 (보관 잡동사니 %s) → 필요 재료 등급 %s", run.last_junk_tiers, sorted(needed))
        buy_priority(s, allow_shard=True, needed_tiers=needed, reserve=keep)
    close_popup(s)
    fuse_all(s, last_floor=(floor or 0) >= 5)
    close_popup(s)
    if floor is not None and floor >= UPGRADE_FROM_FLOOR:
        c = cost(s)
        if c is None or c < 50:
            log.info("상점: %d층 코스트 부족 또는 미인식 (%s) → 강화 생략", floor, c)
        else:
            upgrade_burn(s, last_floor=last)
    else:
        log.info("상점: %s층 → 강화는 %d층부터 (돈 보관)", floor if floor else "?", UPGRADE_FROM_FLOOR)
    if not leave:
        log.info("상점: (점검 모드) 나가지 않음, 코스트 %s", cost(s))
        return
    _leave_shop(s)


# ---------------- 구멍런 상점 · 회복 · 합성 · 강화 ----------------
def heal_sp_hole(s: Screen, floor: int | None, *, early=False, steps=2) -> bool:
    """4~5층 상점에서 보스전(각성 구멍) 전 파우스트 정신력 45 회복."""
    if floor is None or (floor < 4 and not early):
        return False
    c = cost(s)
    if c is None or c < 100:
        log.info("구멍런 상점: 코스트 부족 또는 미인식 (%s) → 회복 생략", c)
        return False
    _at(s, "heal", 0.7)
    healed = 0
    for step in range(steps):
        if step > 0:
            c = cost(s)
            if c is None or c < 100:
                break
        frame = s.grab()
        lines = ocr.read(frame, [v * s.scale for v in (1000, 180, 1820, 820)])
        opt = next((ln for ln in lines if any(w in ocr.squash(ln.text) for w in ("조금씩", "정신력15", "정신력"))), None)
        if opt is None:
            break
        controls.click_at(s.region, opt.cx / s.scale, opt.cy / s.scale, 520, 75, delay=0.6)
        healed += 1
        log.info("구멍런 상점: 수감자 정신력 회복 %d회 (%d층)", healed, floor)
        panel_txt = _text(s, (1000, 180, 1820, 820))
        if "추가로" not in panel_txt:
            break
    _at(s, "heal_leave", 0.6)
    close_popup(s)
    return healed > 0


def buy_hole(s: Screen, floor: int | None, *, reserve=None, groups=fusion.HOLE_TARGET_GROUPS) -> set[int]:
    """구멍런 구매: 4~5층은 정신력 회복비 100 보관, 핵심 기프트 → 합성용 3·2등급 재료 순."""
    from bot import theme
    if reserve is None:
        reserve = 100 if floor is not None and floor >= 4 else 0
    done: set[tuple] = set()
    failed: set[int] = set()
    shelf: list[Item] | None = None
    buy_targets = {name for _, targets in groups for name in targets} | {"블러디 가젯", "네뷸라이저"}
    if floor is not None and floor <= 4:
        buy_targets.add("트라우마 방지장")

    for _ in range(8):
        frame = _clean_frame(s)
        c = cost(s, frame)
        if c is None or c < reserve + 100:
            return failed
        if shelf is None:
            shelf = read_items(s, frame)
            if not shelf:
                time.sleep(0.3)
                frame = _clean_frame(s)
                shelf = read_items(s, frame)
        owned_names = set(theme.run.owned)
        need_iv = fusion.next_hole_keyword(owned_names, groups=groups) is not None
        cands: list[tuple[tuple[int, int], Item]] = []
        for it in shelf:
            if it.key in done:
                continue
            canon = fusion.canonical_hole_name(it.name)
            if canon and canon in buy_targets and not fusion.has(owned_names, canon):
                cands.append(((0, -it.tier), it))
            elif need_iv and it.tier in (2, 3):
                cands.append(((1, -it.tier), it))
        if not cands:
            return failed
        cands.sort(key=lambda x: (x[0], x[1].slot))
        _, it = cands[0]
        done.add(it.key)
        if _buy(s, it, frame):
            shelf = None                  # 진열 순서가 바뀌므로 다시 읽음
        else:
            failed.add(it.slot)
    return failed


def fuse_hole(s: Screen, floor: int | None, *, groups=fusion.HOLE_TARGET_GROUPS, protect=False) -> None:
    """구멍런 4등급 합성: 호흡(명경지수/교만 조각) → 침잠(잠식 조각/미적 감각) → 충전(마찰 조각)."""
    from bot import fusion_ui, profiles, theme
    cur_kw = fusion.next_hole_keyword(set(theme.run.owned), groups=groups)
    if cur_kw is None:
        return
    if not fusion_ui.is_open(s) and not fusion_ui.open_window(s):
        codes.report("FUS-205", "구멍런")
        return
    try:
        fusion_ui.select_keyword(s, cur_kw)
        exhausted_kw: set[str] = set()
        target_map = dict(groups)
        double = profiles.current().strategy == "double_hole"
        for _ in range(MAX_FUSIONS):
            items, recipes = fusion_ui.read_inventory(s)
            owned = [fusion.Gift(i, it.tier, it.kw) for i, it in enumerate(items)]
            names = set(theme.run.owned)
            plan = fusion.next_hole_plan(owned, names, floor, exhausted_kw, groups=groups)
            if protect:
                protected = fusion.hole_protected_names(floor) | {fusion.BANDOLIER}
                if double:
                    protected.add("성대한 환대")
                verified = set()
                while plan is not None:
                    blocked = set()
                    for gift in plan.parts:
                        if gift.slot in verified:
                            continue
                        raw = fusion_ui.tooltip_name(s, items[gift.slot])
                        name = fusion.canonical_hole_name(raw) or raw
                        if not name or any(fusion.has({name}, key) for key in protected):
                            blocked.add(gift.slot)
                        else:
                            verified.add(gift.slot)
                    if not blocked:
                        break
                    owned = [gift for gift in owned if gift.slot not in blocked]
                    plan = fusion.next_hole_plan(owned, names, floor, exhausted_kw, groups=groups)
            if plan is None:
                break
            if plan.kind != cur_kw:
                fusion_ui.select_keyword(s, plan.kind)
                cur_kw = plan.kind
            name = fusion_ui.run_plan(s, plan, items, recipes)
            if name is None:
                break
            canon = fusion.canonical_hole_name(name) or name
            log.info("구멍런 합성(%s) 결과: %s", KO.get(cur_kw, cur_kw), canon or "(이름 못 읽음)")
            if canon:
                theme.run.owned.add(canon)
                if not any(fusion.has({canon}, t) for t in target_map.get(cur_kw, ())):
                    exhausted_kw.add(cur_kw)
            used = {g.slot for g in plan.parts}
            rem = [g for g in owned if g.slot not in used]
            if double and floor == 2 and any(fusion.has(set(theme.run.owned), gift)
                                             for gift in ("잠식 조각", "미적 감각")):
                break
            if fusion.next_hole_plan(rem, set(theme.run.owned), floor, exhausted_kw, groups=groups) is None:
                break
    finally:
        if fusion_ui.is_open(s):
            controls.click_at(s.region, *fusion_ui.BTN["close"], delay=0.8)


def upgrade_hole(s: Screen, floor: int | None, *, reserve=None,
                 targets=fusion.HOLE_UPGRADE_PRIORITY) -> None:
    """구멍런 핵심 기프트 ++ 강화 (4~5층은 회복비 100 보관)."""
    from bot import fusion_ui, theme
    if not targets:
        return
    if reserve is None:
        reserve = 100 if floor is not None and floor >= 4 else 0
    budget = cost(s)
    _at(s, "upgrade", 0.8)
    title = _text(s, (650, 100, 1270, 210))
    if "강화" not in title and _upg_cost(s) is None:
        codes.report("UPG-201", "구멍런")
        return
    try:
        sc = s.scale
        attempted: set[tuple[int, int]] = set()
        for page in range(3):
            frame = s.grab()
            if budget is None:
                budget = _upg_cost(s)
            if budget is None or budget < reserve + 50:
                break
            progressed = False
            for x, y in UPG_SLOTS:
                if (page, x * 10000 + y) in attempted:
                    continue
                cx, cy = int(x * sc), int(y * sc)
                t = gifticon.tier(frame, cx, cy, fusion_ui.ICON_SCALE * sc)
                if t not in (4, 3, 2):
                    continue
                h = int(35 * sc)
                patch = crop_box(frame, (cx - h, cy - h, cx + h, cy + h))
                if not patch.size or float(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).mean()) < UPG_DIM:
                    continue
                attempted.add((page, x * 10000 + y))
                snap = _upg_icon(frame, cx, cy, sc)
                if any(_same_upg(u, frame, cx, cy, sc) for u in run.upgraded):
                    continue
                controls.click_at(s.region, x, y, 90, 90, delay=0.45)
                raw = fusion_ui.read_result_name(s, s.grab(), UPG_NAME_BOX).strip().rstrip("+").strip()
                name = fusion.canonical_hole_name(raw) or raw
                if name:
                    theme.run.owned.add(name)
                if not (name and any(fusion.has({name}, p) for p in targets)):
                    continue
                log.info("구멍런 강화: %s ++ 시도 (코스트 %s)", name, budget)
                spent = _upgrade_pp(s, budget)
                if spent is None:
                    codes.report("UPG-202", "%s", name)
                    return
                if spent:
                    run.upgraded.append(snap)
                    budget -= spent
                    progressed = True
                break
            if progressed:
                continue
            box = [v * sc for v in (946, 310, 1670, 745)]
            controls.hover(*controls.to_screen(s.region, 1350, 530))
            controls.scroll(-3)
            time.sleep(0.4)
            if np.mean(cv2.absdiff(crop_box(frame, box), crop_box(s.grab(), box))) < 1:
                break
    finally:
        _at(s, "close", 0.6)


def on_shop_hole(s: Screen, leave: bool = True) -> None:
    """구멍런 상점: 핵심 기프트·재료 구매 → 무료/키워드 새로고침 → 4등급 다키워드 합성 → 강화 → 정신력 회복."""
    from bot import profiles, theme
    controls.park(s.region)
    time.sleep(0.3)
    floor = current_floor()
    if profiles.current().strategy == "double_hole":
        on_shop_double_hole(s, floor, leave=leave)
        return
    reserve = 100 if (floor is not None and floor >= 4) else 0
    log.info("구멍런 상점: %s층, 코스트 %s", floor if floor else "?", cost(s))
    buy_hole(s, floor)
    paid_kw = False
    for i in range(MAX_REFRESH):
        close_popup(s)
        c = cost(s)
        free = _price(s, REFRESH_PRICE_BOX)
        if free == 0:
            log.info("구멍런 상점: 무료 일반 새로고침 (%d번째)", i + 1)
            _at(s, "refresh", 2.0)
            buy_hole(s, floor)
            continue
        next_kw = fusion.next_hole_keyword(set(theme.run.owned))
        if (not paid_kw and floor is not None and 2 <= floor <= 4 and next_kw is not None):
            price = _price(s, KW_REFRESH_PRICE_BOX)
            if c is not None and price is not None and 0 < price < 1000 and c - price >= reserve + 200:
                paid_kw = True
                log.info("구멍런 상점: 코스트 %d → %s 키워드 새로고침 (가격 %d)", c, KO.get(next_kw, next_kw), price)
                if keyword_refresh(s, next_kw):
                    buy_hole(s, floor)
                continue
        break
    close_popup(s)
    fuse_hole(s, floor, protect=True)
    close_popup(s)
    upgrade_hole(s, floor)
    close_popup(s)
    heal_sp_hole(s, floor)
    if not leave:
        log.info("구멍런 상점: (점검 모드) 나가지 않음, 코스트 %s", cost(s))
        return
    _leave_shop(s)


def double_shop_groups(floor: int | None, owned: set[str]):
    sinking = ("잠식 조각", "미적 감각")
    if floor is None or floor == 1:
        return ()
    if floor == 2:
        return () if any(fusion.has(owned, name) for name in sinking) else (("sinking", sinking),)
    return fusion.HOLE_TARGET_GROUPS[:2]


def double_party(s: Screen) -> None:
    from bot import hole_battle
    from bot.states import State, is_state

    frame = s.grab()
    if not is_state(s, State.SHOP, frame):
        raise codes.fail("SHP-901", "편성 버튼을 확인할 수 없음")
    _at(s, "party", 0.6)
    frame = s.grab()
    if not is_state(s, State.TEAM_SELECT, frame):
        text = ocr.squash(_text(s, (590, 420, 1350, 690)))
        if "편성" in text and ("코스트" in text or "변경" in text):
            _at(s, "leave_ok", 0.65)
            frame = s.grab()
    if not is_state(s, State.TEAM_SELECT, frame):
        raise codes.fail("SHP-901", "편성 화면을 확인할 수 없음")
    footer = ocr.read_bright(frame, [v * s.scale for v in (1540, 820, 1880, 975)])
    confirm = next((ln for ln in footer if ocr.squash(ln.text) in ("확인", "편성완료", "편성확정")), None)
    if confirm is None:
        raise codes.fail("SHP-901", "확인 버튼을 찾을 수 없음")
    hole_battle.prepare_double_team(s, frame, ("파우스트", "뫼르소"))
    controls.click_at(s.region, confirm.cx / s.scale, confirm.cy / s.scale, 140, 55, delay=0.7)
    if not is_state(s, State.SHOP):
        raise codes.fail("SHP-901", "편성 뒤 상점으로 돌아오지 못함")


def on_shop_double_hole(s: Screen, floor: int | None, *, leave: bool) -> None:
    from bot import hole_battle, theme

    duo = len(hole_battle.double_team(floor)) == 2
    party_due = duo and floor == 4
    sp = hole_battle.read_sp(s, s.grab(), 265, 965, shop_hud=True)
    needs_heal = duo or (sp is not None and sp <= -39)
    reserve = (100 if needs_heal else 0) + (100 if party_due else 0)
    log.info("쌍구멍런 상점: %s층, 파우스트 정신력 %s, 편성·회복용 코스트 %d 보관", floor, sp, reserve)
    if floor == 1:
        upgrade_hole(s, floor, reserve=reserve, targets=(fusion.BANDOLIER,))
        close_popup(s)
    else:
        groups = double_shop_groups(floor, set(theme.run.owned))
        if groups:
            buy_hole(s, floor, reserve=reserve, groups=groups)
            if _price(s, REFRESH_PRICE_BOX) == 0:
                _at(s, "refresh", 2.0)
                buy_hole(s, floor, reserve=reserve, groups=groups)
            fuse_hole(s, floor, groups=groups, protect=True)
            close_popup(s)
        targets = ("미적 감각",) if floor == 2 else ("명경지수", "미적 감각")
        upgrade_hole(s, floor, reserve=reserve, targets=targets)
        close_popup(s)
    if party_due:
        available = cost(s)
        if available is None or available < reserve:
            raise codes.fail("SHP-902", "필요 %d, 보유 %s", reserve, available)
        double_party(s)
    if needs_heal:
        heal_sp_hole(s, floor, early=True, steps=1 if not duo else 2)
    if leave:
        _leave_shop(s)
