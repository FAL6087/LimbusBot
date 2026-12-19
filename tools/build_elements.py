"""화면 요소 목록 만들기.

debug/ 아래 저장된 스크린샷(1920x1080)을 전부 훑어서, 템플릿(요소)마다
  - 어느 화면(상태)에서 보이는지
  - 화면의 어느 자리에 나오는지 (늘 같은 자리면 '고정')
를 정리해 두 파일로 저장:
  templates/elements.json  ← 봇이 읽음 (그 자리에서만 대조 → 빠르고, 엉뚱한 곳에서 잘못 맞는 일이 없음)
  docs/ELEMENTS.md         ← 사람이 보는 표

스크린샷이나 템플릿을 새로 추가했으면 다시 실행:
    python tools/build_elements.py
"""
from __future__ import annotations

import collections
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.imgio import imread_unicode
import config  # noqa: E402
from bot.screen import Screen, bright  # noqa: E402
from bot import states  # noqa: E402
from bot.states import STATE_TEMPLATES, detect_state_full  # noqa: E402

SEEN = 0.85            # 이 점수 이상이면 '이 화면에 이 요소가 있다'
FIXED_SPREAD = 14      # 본 위치들이 이 범위(px) 안에 모여 있으면 '고정 위치'
MARGIN = 24            # 고정 요소를 찾을 영역 = 본 위치 ± 이만큼
# 화면 상황에 따라 위치가 바뀌므로 절대 고정(fixed) 처리하면 안 되는 요소
NEVER_FIXED = {"fuse/owned_header"}


def main() -> None:
    import os
    os.environ.setdefault("LIMBUS_OFFLINE", "1")     # 저장된 화면만 쓰므로 게임이 꺼져 있어도 됨
    s = Screen()
    s.forget_locs()
    s._elements = {}                       # 목록을 새로 만드는 중이므로 옛 목록은 무시
    shots = [p for p in sorted((ROOT / "debug").rglob("*.png"))
             if "template_backup" not in p.parts and "mapclick" not in p.name and "report" not in p.name]
    names = sorted(s._templates)
    half = {}
    for n in names:
        t = bright(s._templates[n])
        half[n] = (t, cv2.resize(t, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))

    state_role = {}
    for st, v in STATE_TEMPLATES.items():
        for n in ([v] if isinstance(v, str) else v):
            state_role[n] = st.name

    seen: dict[str, list[tuple[int, int, str, float]]] = collections.defaultdict(list)   # 요소 → [(x, y, 상태, 점수)]
    state_count: collections.Counter = collections.Counter()
    t0 = time.time()
    used = 0
    for p in shots:
        f = imread_unicode(str(p))
        if f is None or f.shape[:2] != (1080, 1920):
            continue
        used += 1
        st = detect_state_full(s, f).name
        state_count[st] += 1
        fb = bright(f)
        fh = cv2.resize(fb, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        for n in names:
            t, th = half[n]
            if th.shape[0] < 4 or th.shape[1] < 4:
                continue
            _, q, _, (qx, qy) = cv2.minMaxLoc(cv2.matchTemplate(fh, th, cv2.TM_CCOEFF_NORMED))
            if q < 0.6:
                continue
            h, w = t.shape
            x0, y0 = max(0, qx * 2 - 8), max(0, qy * 2 - 8)
            roi = fb[y0:y0 + h + 16, x0:x0 + w + 16]
            if roi.shape[0] < h or roi.shape[1] < w:
                continue
            _, sc, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED))
            if sc >= SEEN:
                seen[n].append((x0 + dx, y0 + dy, st, float(sc)))
    print(f"스크린샷 {used}장 × 요소 {len(names)}개, {time.time() - t0:.0f}초")

    elements = {}
    for n in names:
        h, w = s._templates[n].shape[:2]
        obs = seen.get(n, [])
        e = {"size": [w, h], "seen": len(obs), "state_marker": state_role.get(n)}
        if obs:
            # 본 위치를 가까운 것끼리 묶음 (카드 3장처럼 몇 군데에 나뉘어 나오는 것 구분)
            spots: list[list] = []          # [x, y, 횟수, [관측...]]
            for o in obs:
                for sp in spots:
                    if abs(sp[0] - o[0]) <= 8 and abs(sp[1] - o[1]) <= 8:
                        sp[2] += 1
                        sp[3].append(o)
                        break
                else:
                    spots.append([o[0], o[1], 1, [o]])
            spots.sort(key=lambda sp: -sp[2])
            # '딴 곳에서 닮은 모양': 여러 번 본 요소인데 딱 한 번만 다른 자리에서 맞은 것.
            #   (예: 지도의 '탐사 중' 글자가 시지프의 거울 화면의 '탐사 중!'과 닮음) → 위치 계산에서 빼고 따로 기록
            strays = []
            if len(obs) >= 6 and spots[0][2] >= 4:
                strays = [sp for sp in spots if sp[2] == 1]
                spots = [sp for sp in spots if sp[2] > 1]
            if strays:
                e["lookalikes"] = [{"at": [int(sp[0]), int(sp[1])], "screen": sp[3][0][2], "score": round(sp[3][0][3], 2)}
                                   for sp in strays]
            obs = [o for sp in spots for o in sp[3]]
            e["seen"] = len(obs)
            xs = [o[0] for o in obs]; ys = [o[1] for o in obs]
            spread = max(max(xs) - min(xs), max(ys) - min(ys))
            allow_fixed = not n.endswith("_any") and n not in NEVER_FIXED
            e["fixed"] = bool(allow_fixed and spread <= FIXED_SPREAD and len(obs) >= 2)
            if not n.endswith("_any"):
                e["spots"] = [[int(sp[0]), int(sp[1])] for sp in spots[:4]]
            e["box"] = [max(0, min(xs) - MARGIN), max(0, min(ys) - MARGIN),
                        min(1920, max(xs) + w + MARGIN), min(1080, max(ys) + h + MARGIN)]
            by = collections.Counter(o[2] for o in obs)
            e["screens"] = {st: [c, state_count[st]] for st, c in by.most_common()}
            e["min_score"] = round(min(o[3] for o in obs), 3)
        else:
            e["fixed"] = False
        elements[n] = e

    out = {"base": [1920, 1080], "built": time.strftime("%Y-%m-%d %H:%M"), "shots": used,
           "state_shots": dict(state_count), "elements": elements}
    (ROOT / "templates" / "elements.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- 사람이 보는 표 ----
    L = ["# 화면 요소 목록", "",
         f"`python tools/build_elements.py`가 만든 파일입니다 ({out['built']}, 스크린샷 {used}장 기준). 직접 고치지 마세요.", "",
         "- **고정**: 늘 같은 자리에 나오는 요소. 봇은 그 자리(찾는 영역)에서만 대조합니다.",
         "- **본 화면**: 그 요소가 보인 화면 종류와 (보인 장수/그 화면 전체 장수).",
         "- **판별용**: 그 요소가 보이면 봇이 그 화면이라고 판단하는 요소.", ""]
    groups = collections.defaultdict(list)
    for n, e in elements.items():
        groups[n.split("/")[0]].append((n, e))
    for g in sorted(groups):
        L += [f"## {g}", "", "| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |", "|---|---|---|---|---|---|---|"]
        for n, e in groups[g]:
            if e["seen"]:
                scr = ", ".join(f"{st} {c}/{t}" for st, (c, t) in e["screens"].items())
                box = "{},{}~{},{}".format(*e["box"])
                L.append(f"| `{n}` | {e['size'][0]}×{e['size'][1]} | {'예' if e['fixed'] else '아니오'} | {box} | {scr} | {e['min_score']} | {e['state_marker'] or ''} |")
            else:
                L.append(f"| `{n}` | {e['size'][0]}×{e['size'][1]} | - | (저장된 화면에서 본 적 없음) | - | - | {e['state_marker'] or ''} |")
        L.append("")
    look = [(n, x) for n, e in elements.items() for x in e.get("lookalikes", [])]
    if look:
        L += ["## 딴 곳에서 닮은 모양 (주의)", "",
              "제자리가 아닌 곳에서 한 번 맞은 기록입니다. 고정 요소는 제자리에서만 대조하므로 이런 것에 속지 않습니다.", "",
              "| 요소 | 닮은 모양이 있던 화면 | 위치 | 점수 |", "|---|---|---|---|"]
        L += [f"| `{n}` | {x['screen']} | {x['at'][0]},{x['at'][1]} | {x['score']} |" for n, x in look]
        L.append("")
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "ELEMENTS.md").write_text("\n".join(L), encoding="utf-8")

    fixed = sum(1 for e in elements.values() if e["fixed"])
    never = [n for n, e in elements.items() if not e["seen"]]
    print(f"요소 {len(elements)}개: 고정 위치 {fixed}개, 움직이는 것 {len(elements) - fixed - len(never)}개, 본 적 없음 {len(never)}개")
    print("본 적 없는 요소:", ", ".join(never) or "없음")
    marker_never = [n for n in never if state_role.get(n)]
    if marker_never:
        print("그중 화면 판별용:", ", ".join(marker_never))


if __name__ == "__main__":
    main()
