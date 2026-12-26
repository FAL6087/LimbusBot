"""이벤트 선택지 고르기 (규칙: EVENT_RULES.md, 문구 목록: bot/profiles.py EventRules).

1) 오른쪽 '선택지' 영역을 OCR로 읽음 (스크롤바가 있으면 아래로 내려가며 전부 읽음)
2) 줄 간격으로 선택지별로 묶음: 첫 줄 = 선택지 문구, 나머지 = 설명 줄 ("선택 시, 범용 E.G.O GIFT 획득" 등)
3) 규칙대로 하나 고름
     전투(설명에 '전투' / 알려진 전투 문구 / 실패 시 전투 위험) → 절대 안 고름
     ① 화상 → 진동 기프트를 주는 선택지 (설명에 키워드 + 기프트 획득) → 최우선
     ② 고정 선택 (룰렛 그만, 기묘한 기계 코스트, 저주 기프트 거절)
     '○○ 보유 시 선택 가능'인데 그 기프트가 없으면 → 다른 선택지가 없을 때만
     ③ 확정 보상(피해 없음) > 확정 보상(피해 있음) > 판정 보상 > 아무 일 없음 > 피해만
4) 고른 문구를 다시 찾아서 클릭. 읽은 내용과 고른 것은 debug/events.log 에 남김 (나중에 규칙 보강용)
"""
from __future__ import annotations

import difflib
import re
import logging
import time
from dataclasses import dataclass, field

import config
from bot import diagnostics
from bot import codes, controls, ocr, profiles
from bot.screen import Screen

log = logging.getLogger("events")

PANEL = (1030, 235, 1770, 790)          # 선택지 글자 읽을 영역 (x1, y1, x2, y2), 1920 기준
PANEL_HOVER = (1400, 510, 600, 400)     # 스크롤할 때 커서 둘 곳
CHOICE_GAP = 60                         # 줄 사이가 이보다 벌어지면 다른 선택지
CHOICE_CLICK = (620, 110)               # 선택지 상자 클릭 범위
NO_RESPONSE_CLICKS = 3                  # 같은 선택지를 이만큼 눌러도 선택지 화면이 그대로면 고를 수 없는 것으로 봄
                                        # (같은 질문이 3번 되풀이되는 이벤트가 있어 2면 안 됨: '당신이 서 있는 도시를 사랑합니까?')
SAME_PANEL_WITHIN = 60.0                # 마지막으로 누른 뒤 이 시간(초) 안에 같은 선택지들이 보이면 같은 화면


@dataclass
class Choice:
    title: str
    hints: list[str] = field(default_factory=list)
    y: float = 0.0                      # 화면에서 문구 줄 중심 (스크롤 상태에 따라 다름)
    x: float = 0.0
    bright: str = ""                    # 밝기 변환으로 다시 읽은 설명 (빨간 키워드 글자 '화상' 등 확인용)

    @property
    def all_text(self) -> str:
        return " ".join([self.title] + self.hints)


@dataclass
class _Panel:
    """마지막으로 누른 선택지 화면. 눌러도 반응 없는 선택지를 다시 고르지 않기 위해 기억한다."""
    titles: list[str] = field(default_factory=list)
    clicks: list[str] = field(default_factory=list)
    at: float = 0.0


_panel = _Panel()


def _match(text: str, rules: list[list[str]]) -> bool:
    t = ocr.squash(text)
    return any(all(ocr.squash(w) in t for w in rule) for rule in rules)


def _similarity(a, b):
    a, b = ocr.squash(a), ocr.squash(b)
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio() if min(len(a), len(b)) >= 3 else 0.0


def _same_title(a: str, b: str) -> bool:
    # "장치를 사용한다"와 "장치를 사용하지 않는다"는 비슷해도 반대 선택지다.
    if ("않" in a) != ("않" in b):
        return False
    return _similarity(a, b) >= 0.78


def _locked(c: Choice) -> bool:
    """'○○ 보유 시 선택 가능'인데 가진 기프트 중에 ○○이 없거나, 'N종 이상 있을 시 선택 가능'인 선택지."""
    from bot import theme
    text = ocr.squash(" ".join([c.title, *c.hints, c.bright]))
    if re.search(r"\d종이상.{0,4}선택가능", text):
        return True                 # '테마팩 전용 기프트 5종 이상 있을 시': 몇 종인지 세지 않으므로 못 고르는 것으로 본다
    if not re.search(r"보유.{0,2}선택가능", text):
        return False
    # 조건 글자가 한두 개 틀리게 읽혀도 가진 기프트를 알아본다.
    for name in map(ocr.squash, theme.run.owned):
        if len(name) >= 2 and any(_similarity(name, text[i:i + len(name)]) >= 0.7
                                  for i in range(max(1, len(text) - len(name) + 1))):
            return False
    return True


def _same_panel(choices: list[Choice], now: float) -> bool:
    titles = [c.title for c in choices]
    return (len(titles) == len(_panel.titles) and now - _panel.at <= SAME_PANEL_WITHIN
            and all(_same_title(a, b) for a, b in zip(titles, _panel.titles)))


def _unresponsive(choices: list[Choice]) -> list[Choice]:
    """이 화면에서 이미 여러 번 눌렀는데도 화면이 그대로인 선택지."""
    if not _same_panel(choices, time.monotonic()):
        return []
    return [c for c, old in zip(choices, _panel.titles) if _panel.clicks.count(old) >= NO_RESPONSE_CLICKS]


def _remember(choices: list[Choice], chosen: Choice) -> None:
    global _panel
    now = time.monotonic()
    if not _same_panel(choices, now):
        _panel = _Panel([c.title for c in choices])
    _panel.clicks.append(_panel.titles[choices.index(chosen)])
    _panel.at = now


def _group(lines: list[ocr.Line], scale: float = 1.0) -> list[Choice]:
    out: list[Choice] = []
    last_y = -1e9
    for ln in sorted(lines, key=lambda l: l.y):
        if not ocr.squash(ln.text):
            continue
        if ln.y - last_y > CHOICE_GAP * scale or not out:
            out.append(Choice(ln.text, [], ln.cy, ln.cx))
        else:
            out[-1].hints.append(ln.text)
        last_y = ln.y + ln.h
    return out


def _attach_bright(choices: list[Choice], lines: list[ocr.Line], scale: float = 1.0) -> None:
    """밝기로 읽은 줄을 바로 위 선택지에 붙임 (선택지 문구 줄 ~ 다음 선택지 문구 줄 사이)."""
    ys = sorted(choices, key=lambda c: c.y)
    for ln in lines:
        above = [c for c in ys if c.y - 20 * scale <= ln.cy]
        if above:
            above[-1].bright += " " + ln.text


def read_choices(s: Screen) -> list[Choice]:
    """보이는 선택지 + 스크롤해서 숨은 선택지까지 (문구 기준으로 중복 제거)."""
    sc = s.scale
    box = [v * sc for v in PANEL]
    hx, hy = controls.to_screen(s.region, *PANEL_HOVER[:2])
    seen: list[Choice] = []
    for page in range(4):
        frame = s.grab()
        page_choices = _group(ocr.read(frame, box), sc)
        _attach_bright(page_choices, ocr.read_bright(frame, box), sc)
        count = len(seen)
        # 한 화면에 함께 보이는 줄은 문구가 비슷해도 서로 다른 선택지다 ('없다고 한다' / '있다고 한다').
        # 앞 화면에서 읽은 것과만, 가장 비슷한 것부터 하나씩 짝짓는다.
        earlier, matched = list(seen), []
        for c in sorted(page_choices, key=lambda c: -max((_similarity(c.title, o.title) for o in earlier), default=0)):
            old = max((o for o in earlier if _same_title(c.title, o.title)),
                      key=lambda o: _similarity(c.title, o.title), default=None)
            if old is not None:
                earlier.remove(old)
                matched.append(c)
                old.hints.extend(h for h in c.hints if h not in old.hints)
                old.bright += " " + c.bright
        seen.extend(c for c in page_choices if c not in matched)
        if page and len(seen) == count:
            break
        controls.hover(hx, hy, PANEL_HOVER[2] * sc, PANEL_HOVER[3] * sc)
        controls.scroll(-3)
        time.sleep(0.35)
    return seen


def score(c: Choice, rules: profiles.EventRules, others: list[Choice] = ()) -> tuple[int, str]:
    hint = " ".join([*c.hints, c.bright])
    t = c.title + " " + hint
    sq = ocr.squash(hint).upper()
    title = ocr.squash(c.title)
    other_text = " ".join(o.all_text for o in others if o is not c)
    if "전투" in ocr.squash(t) or _match(c.title, rules.battle):
        return -1000, "전투"
    for words, context in rules.battle_risk:
        if _match(c.title, [words]) and _match(other_text, [context]):
            return -1000, "실패 시 전투"
    if "저주" in ocr.squash(t):
        return -1000, "저주 기프트"
    if title in ("가져가지않는다", "장치를사용하지않는다", "자리를떠난다"):
        return 900, "저주 기프트 거절"
    if _match(t, rules.cursed):
        return -1000, "저주 기프트"
    if _locked(c):
        return 5, "조건 기프트 없음"
    damage = any(k in sq for k in ("피해", "감소", "잃", "소멸", "소모", "차감"))
    rates = re.findall(r"(?<!\d)(\d{1,3})\s*%", hint)
    check = any(k in sq for k in ("판정", "확률", "성공", "실패"))
    if check and damage and ("낮음" in sq or any(int(rate) < 50 for rate in rates)):
        return 50, "낮은 확률 위험 판정"
    if title == "투입구에동전을넣는다" and "동전만" in ocr.squash(other_text):
        return 0, "기묘한 기계 도박"
    if _match(t, rules.rupture):
        return 1000, "키워드 예외"
    if "강화를멈추는버튼" in ocr.squash(hint):
        return 900, "강화 멈춤"            # 전투 도중 '도시를 사랑합니까?': 3번 누르면 끝난다고 화면에 나옴 (2026-12-26)
    if title == "물을주지않는다" and "물을준다" in ocr.squash(other_text):
        return 990, "놋쇠 황소 지정 선택"
    gift = "기프트" in sq or "GIFT" in sq
    loss_only = damage and not any(k in sq for k in ("획득", "얻", "받는다", "증가"))
    if gift and not loss_only:
        for i, kw in enumerate(profiles.current().gift_keywords):
            if kw in sq:
                return 980 - 10 * i, f"{kw} 기프트"
    if _match(c.title, rules.fixed):
        return 900, "고정 선택"
    reward = not loss_only and (gift or "획득" in sq or "코스트" in sq)
    if reward and not check and not damage:
        return 300, "확정 보상"
    if reward and not check:
        return 250, "확정 보상(피해 있음)"
    if reward:
        return 200, "판정 보상"
    if damage:
        return 10, "피해만"
    if title == "만족하고떠난다":
        return 110, "더 걸지 않고 떠남"     # 다른 쪽은 '매우 낮음' 판정이었고 보낸 수감자 체력이 0이 됨 (2026-12-26 17:56)
    return 100, "아무 일 없음/불명"


def decide(choices: list[Choice], skip: list[Choice] = ()) -> tuple[Choice | None, list[tuple[int, str, Choice]]]:
    rules = profiles.current().events
    scored = [(*score(c, rules, choices), c) for c in choices]
    ok = [x for x in scored if x[0] > -1000]
    # 눌러도 반응이 없던 선택지는 빼되, 남는 것이 없으면 다시 눌러 본다 (전투 선택지로 넘어가지는 않는다).
    ok = [x for x in ok if not any(x[2] is c for c in skip)] or ok
    if not ok:
        return None, scored
    best = max(ok, key=lambda x: x[0])     # 같은 점수면 위쪽(먼저 읽은) 선택지
    return best[2], scored


def _log(choices_scored, chosen: Choice | None) -> None:
    if diagnostics.active():
        diagnostics.event("choices", chosen=chosen.title if chosen else None,
                          options=[dict(score=sc, reason=why, title=c.title, hints=c.hints, bright=c.bright)
                                   for sc, why, c in choices_scored])
        return
    try:
        config.DEBUG_DIR.mkdir(exist_ok=True)
        with open(config.DEBUG_DIR / "events.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n"))
            for sc, why, c in choices_scored:
                mark = "▶" if c is chosen else " "
                f.write(f" {mark} {sc:5d} {why:<14} | {c.title} | {' / '.join(c.hints)}\n")
    except OSError:
        pass


def choose(s: Screen) -> bool:
    """선택지 화면에서 규칙대로 하나 골라 클릭. 성공하면 True."""
    choices = read_choices(s)
    dead = _unresponsive(choices)
    if dead:
        codes.report("EVT-206", "%s", ", ".join(c.title for c in dead))
    chosen, scored = decide(choices, dead)
    _log(scored, chosen)
    for sc, why, c in scored:
        log.info("  선택지 %5d %-14s | %s | %s", sc, why, c.title, " / ".join(c.hints))
    if chosen is None:
        codes.report("EVT-201", "읽은 선택지 %d개", len(choices))
        return False
    log.info("이벤트: '%s' 선택", chosen.title)

    # 맨 위로 되돌린 뒤 내려가며 고른 문구 위치를 다시 찾아 클릭
    sc_ = s.scale
    box = [v * sc_ for v in PANEL]
    hx, hy = controls.to_screen(s.region, *PANEL_HOVER[:2])
    controls.hover(hx, hy, PANEL_HOVER[2] * sc_, PANEL_HOVER[3] * sc_)
    controls.scroll(+12)
    time.sleep(0.4)
    def matches():
        frame = s.grab()
        bright = ocr.read_bright(frame, box)
        for options in ({}, {"upscale": 2}):
            visible = _group(ocr.read(frame, box, **options), sc_)
            _attach_bright(visible, bright, sc_)
            found = [c for c in visible if _same_title(chosen.title, c.title)
                     and not any(_similarity(o.title, c.title) > _similarity(chosen.title, c.title) for o in choices)
                     and score(c, profiles.current().events, choices)[0] > -1000]
            if found:
                return found
        return []

    def click(c):
        cx = s.region["left"] + 1395 * sc_
        cy = s.region["top"] + c.y + 15 * sc_
        controls.click(int(cx), int(cy), delay=0.5, w=CHOICE_CLICK[0] * sc_ * 0.8, h=60 * sc_)
        _remember(choices, chosen)

    best_score, best_page = 0.0, None
    for page in range(4):
        for c in matches():
            confidence = _similarity(chosen.title, c.title)
            if confidence >= 0.95:
                click(c)
                return True
            if confidence > best_score:
                best_score, best_page = confidence, page
        if page < 3:
            controls.scroll(-3)
            time.sleep(0.35)
    if best_page is not None:
        controls.scroll(+12)
        time.sleep(0.4)
        for _ in range(best_page):
            controls.scroll(-3)
            time.sleep(0.35)
        found = matches()
        if found:
            click(max(found, key=lambda c: _similarity(chosen.title, c.title)))
            return True
    codes.report("EVT-202", "%s", chosen.title)
    return False
