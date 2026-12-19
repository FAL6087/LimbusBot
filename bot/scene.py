"""화면 한 장의 자세한 분석 보고서.

화면을 요소 목록(templates/elements.json)의 모든 요소와 대조해서
  - 확실히 보이는 요소 (점수·위치)
  - 애매한 요소 (기준에 조금 못 미침 — 오판의 단골 원인)
  - 지금 화면이라면 보여야 하는데 안 보이는 요소
  - 화면에 보이는 글자와, 글자로 추론한 화면
를 정리. 봇이 막혔을 때(save_debug) 스크린샷 옆에 .txt로 같이 저장되고,
`python tools/analyze.py <스크린샷>` 으로 직접 볼 수도 있음.

여기 있는 비교는 전부 밝기(흑백 계열). 색으로 판단하는 것은 전투 스킬 속성뿐(bot/skillcolor.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

import config
from bot.screen import Screen

SURE = config.MATCH_THRESHOLD      # 이 이상 = 보임
MAYBE = 0.70                       # 이 이상 SURE 미만 = 애매
# 보고서에서 빼는 요소: 숫자 그림은 전투 화면의 정해진 칸 안에서만 대조하는 것이라
# 화면 전체에서 찾으면 아무 데서나 비슷하게 맞아 잡음만 됨
SKIP_GROUPS = ("digits/", "cost_digits/")


@dataclass
class Found:
    name: str
    score: float
    x: int                 # 요소 중심 (1920 기준)
    y: int
    fixed: bool
    home: bool             # 목록에 적힌 제자리에서 찾았나


@dataclass
class Scene:
    state: str
    sure: list[Found] = field(default_factory=list)
    maybe: list[Found] = field(default_factory=list)
    missing: list[tuple[str, int, int]] = field(default_factory=list)     # (요소, 본 장수, 그 화면 전체 장수)
    text_state: str | None = None
    words: str = ""
    notes: list[str] = field(default_factory=list)

    def text(self) -> str:
        L = [f"판별한 화면: {self.state}" + (f"   (글자로 추론: {self.text_state})" if self.text_state else ""),
             "  (숫자 그림 digits/*, cost_digits/* 는 정해진 칸에서만 대조하므로 이 보고서에서 제외)"]
        L += [f"  * {n}" for n in self.notes]
        L.append(f"\n[확실히 보이는 요소 {len(self.sure)}개]  (기준 {SURE})")
        for f in sorted(self.sure, key=lambda f: -f.score):
            L.append(f"  {f.score:.2f}  {f.name:34s} 중심 ({f.x:4d},{f.y:4d})  "
                     f"{'고정' if f.fixed else '움직임'}{'' if f.home else '  ※제자리 아님'}")
        L.append(f"\n[애매한 요소 {len(self.maybe)}개]  ({MAYBE} 이상 {SURE} 미만 — 오판 원인 후보)")
        for f in sorted(self.maybe, key=lambda f: -f.score):
            L.append(f"  {f.score:.2f}  {f.name:34s} 중심 ({f.x:4d},{f.y:4d})  {'고정' if f.fixed else '움직임'}")
        L.append(f"\n[이 화면({self.state})이면 보통 보이는데 지금 안 보이는 요소 {len(self.missing)}개]")
        for n, c, t in self.missing:
            L.append(f"  {n}  (저장된 {self.state} 화면 {t}장 중 {c}장에서 보임)")
        if self.words:
            L.append(f"\n[화면 글자]\n  {self.words}")
        return "\n".join(L)


def _score_at_spots(s: Screen, name: str, frame: np.ndarray) -> tuple[float, int, int] | None:
    """목록에 적힌 자리들에서의 최고 점수 → (점수, 좌상단 x, y). 자리 정보가 없으면 None."""
    e = s.element(name)
    if not e or not e.get("spots"):
        return None
    best = None
    sc = s.scale
    for x, y in e["spots"]:
        v, (fx, fy) = s._roi_score(name, frame, int(x * sc), int(y * sc), pad=8)
        if best is None or v > best[0]:
            best = (v, fx, fy)
    return best


def analyze(s: Screen, frame: np.ndarray, with_text: bool = True) -> Scene:
    from bot import states
    full = frame.shape[:2] == (s.region["height"], s.region["width"])
    st = states.detect_state_full(s, frame)
    sc = s.scale
    scene = Scene(state=st.name)
    cat = getattr(s, "_elements", {}) or {}
    if not cat:
        scene.notes.append("요소 목록(templates/elements.json)이 없음 → python tools/build_elements.py 실행 필요")

    fb, fh = s._views(frame)
    for name in sorted(s._templates):
        if name.startswith(SKIP_GROUPS):
            continue
        e = cat.get(name, {})
        tpl, th = s._tpl(name)
        h, w = tpl.shape[:2]
        fixed = bool(e.get("fixed"))
        got = _score_at_spots(s, name, frame) if full else None
        home = True
        if (got is None or got[0] < MAYBE) and not fixed:
            # 움직이는 요소(또는 자리 정보가 없는 요소): 화면 전체에서 찾음
            if fh.shape[0] >= th.shape[0] and fh.shape[1] >= th.shape[1] and th.shape[0] >= 4 and th.shape[1] >= 4:
                _, q, _, (qx, qy) = cv2.minMaxLoc(cv2.matchTemplate(fh, th, cv2.TM_CCOEFF_NORMED))
                if q >= 0.5:
                    v, (fx, fy) = s._roi_score(name, frame, qx * 2, qy * 2, pad=8)
                    if got is None or v > got[0]:
                        got, home = (v, fx, fy), not e.get("spots")
        if got is None or got[0] < MAYBE:
            continue
        f = Found(name, round(got[0], 3), int((got[1] + w / 2) / sc), int((got[2] + h / 2) / sc), fixed, home)
        (scene.sure if f.score >= SURE else scene.maybe).append(f)

    # 이 화면이면 보통 보이는 요소 (저장 화면의 80% 이상에서 보인 것) 중 지금 없는 것
    seen_now = {f.name for f in scene.sure}
    for name, e in cat.items():
        c, t = e.get("screens", {}).get(st.name, (0, 0))
        if t >= 2 and c / t >= 0.8 and name not in seen_now:
            scene.missing.append((name, c, t))

    # 판별에 대한 메모
    markers = {n for f in scene.sure for n in [f.name] if cat.get(f.name, {}).get("state_marker")}
    kinds = sorted({cat[n]["state_marker"] for n in markers})
    if len(kinds) > 1:
        scene.notes.append(f"판별용 요소가 여러 화면 것이 함께 보임: {', '.join(kinds)} → 우선순위에 따라 {st.name}")
    if st.name == "UNKNOWN" and scene.maybe:
        near = [f for f in scene.maybe if cat.get(f.name, {}).get("state_marker")]
        if near:
            scene.notes.append("판별용 요소가 기준에 조금 못 미침: " + ", ".join(
                f"{f.name}({f.score:.2f} → {cat[f.name]['state_marker']})" for f in near))
    for f in scene.sure:
        if not f.home:
            scene.notes.append(f"{f.name}: 목록에 적힌 자리가 아닌 ({f.x},{f.y})에서 보임")

    if with_text:
        try:
            from bot import situation
            lines = situation.read_lines(s, frame)
            guess = situation.infer(s, frame, lines)
            scene.text_state = guess.name if guess else None
            scene.words = situation.describe(lines, 30)
            if guess is not None and st.name != "UNKNOWN" and guess.name != st.name:
                scene.notes.append(f"그림 판별({st.name})과 글자 추론({guess.name})이 다름")
        except Exception as ex:  # noqa: BLE001  (보고서 때문에 봇이 멈추면 안 됨)
            scene.notes.append(f"글자 읽기 실패: {ex}")
    return scene


def save_report(s: Screen, frame: np.ndarray, path: Path) -> None:
    """스크린샷 옆에 분석 보고서(.txt) 저장."""
    try:
        from bot import theme, mapgraph
        scene = analyze(s, frame)
        mem = (f"\n[봇의 기억]\n  다음에 고를 테마팩 층: {theme.run.floor}\n  고른 필수 기프트: {sorted(theme.run.owned) or '없음'}"
               f"\n  지도 경로: " + (f"{mapgraph.plan.step}/{len(mapgraph.plan.offsets)}칸 진행, 종류 {mapgraph.plan.kinds}"
                                if mapgraph.plan else "없음"))
        path.write_text(scene.text() + mem + "\n", encoding="utf-8")
    except Exception as ex:  # noqa: BLE001
        try:
            path.write_text(f"보고서 생성 실패: {ex}\n", encoding="utf-8")
        except OSError:
            pass
