"""종료 보고서. summary.json 하나로 만들며 게임에 접근하지 않는다."""
from __future__ import annotations

from bot.codes import CODES

REASONS = {"max_runs": "목표 횟수를 채움", "requested": "사용자가 정지함", "stop_flag": "외부 정지 신호",
           "stop_at": "점검 화면 도착", "normal_exit": "정상 종료", "exception": "오류로 중단",
           "keyboard_interrupt": "사용자가 정지함"}


def clock(seconds) -> str:
    seconds = int(seconds or 0)
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return (f"{hours}시간 " if hours else "") + (f"{minutes}분 " if hours or minutes else "") + f"{seconds}초"


def build(info: dict) -> str:
    runs = info.get("runs", [])
    done = [r for r in runs if r.get("result") == "완료" and not r.get("partial")]
    out = ["# 실행 보고서", "",
           f"- 실행: {info['started'][:19].replace('T', ' ')} ~ {info['updated'][11:19]} ({clock(info['seconds'])})",
           f"- 모드와 버전: {info['mode']} · {info['build']}",
           f"- 결과: {info['runs_done']}판 완료, 패배 {info.get('defeats', 0)}판",
           f"- 종료 이유: {REASONS.get(info.get('stop_reason'), info.get('stop_reason') or '기록 없음')}"]
    if done:
        out.append(f"- 처음부터 끝까지 진행한 판의 평균: {clock(sum(r['seconds'] for r in done) / len(done))}")
    error = info.get("error")
    if error:
        out += ["", "## 중단 원인", "", f"`{error.get('code', 'SYS-999')}` {error['message']}"]
        code = CODES.get(error.get("code"))
        if code and code.guide:
            out.append(f"\n직접 할 일: {code.guide}")

    if runs:
        out += ["", "## 판별 기록", "", "| 판 | 결과 | 소요 시간 | 층에 들어간 시점 |", "|---:|---|---:|---|"]
        for i, r in enumerate(runs, 1):
            floors = ", ".join(f"{f}층 {clock(t)}" for f, t in r.get("floors", []))
            out.append(f"| {i} | {r.get('result', '진행 중')}{' (중간부터)' if r.get('partial') else ''} | "
                       f"{clock(r['seconds']) if 'seconds' in r else '-'} | {floors or '-'} |")

    stages = info.get("stages", {})
    total = sum(stages.values())
    if total:
        out += ["", "## 단계별 시간", "", "| 단계 | 시간 | 비율 |", "|---|---:|---:|"]
        out += [f"| {name} | {clock(sec)} | {100 * sec / total:.1f}% |" for name, sec in stages.items()]

    plans, nodes = info.get("plans", []), info.get("nodes", {})
    planned = nodes.get("planned", 0)
    moved = planned + nodes.get("adjacent", 0)
    if plans or moved:
        out += ["", "## 지도", "",
                f"- 전체 경로 계산 {len(plans)}번, 보스까지 이어진 경로 {sum(bool(p['complete']) for p in plans)}번",
                f"- 그림을 몰라 연결선으로 복원한 칸 {sum(p['inferred'] or 0 for p in plans)}개"]
        if moved:
            out.append(f"- 이동 {moved}칸 중 계획대로 {planned}칸 ({100 * planned / moved:.0f}%)")

    table = info.get("codes", [])
    out += ["", "## 경고와 오류", ""]
    if table:
        out += ["해결은 그 뒤에 다음 단계로 실제로 넘어갔다는 뜻입니다. 안내 등급도 숨기지 않고 셉니다.", "",
                "| 코드 | 등급 | 내용 | 발생 | 해결 | 해결까지 평균 | 주로 생긴 곳 |",
                "|---|---|---|---:|---:|---:|---|"]
        for r in table:
            wait = f"{r['average_seconds']:.0f}초" if r["average_seconds"] is not None else "-"
            place = next(iter(r["places"]), "-")
            out.append(f"| `{r['code']}` | {r['grade']} | {r['title']} | {r['count']} | {r['solved']} | {wait} | {place} |")
    else:
        out.append("기록된 경고와 오류가 없습니다.")
    out += ["", f"사진과 원본 기록: debug/sessions/{info['session']}", ""]
    return "\n".join(out)
