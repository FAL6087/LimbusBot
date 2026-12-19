"""림버스 컴퍼니 거울 던전 자동 진행 봇 - 진입점 (명령줄용. 보통은 launcher.py / LimbusMacro.exe).

    python main.py

거던 설정(편성·가호·기프트·테마팩 난이도·이벤트 규칙)은 bot/profiles.py
전투는 전부 P + Enter, 상점은 화상 구매·합성 후 4층부터 강화.
"""
import logging
import sys

from bot import diagnostics
from bot.runner import Runner


def main() -> None:
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter("%(asctime)s [%(name)s] %(message)s", "%H:%M:%S"))
    fh = diagnostics.text_log("bot.log")
    logging.basicConfig(level=logging.INFO, handlers=[sh, fh])
    import argparse
    from bot import profiles
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=sorted(profiles.PROFILES), default="normal",
                    help="normal = 노말, hard = 하드, hole = 구멍런, double_hole = 쌍구멍런")
    ap.add_argument("--stop-at", default="", help="점검용: 이 화면(예: SHOP)에 오면 멈춤. 쉼표로 여러 개")
    ap.add_argument("--max-runs", type=int, default=None,
                    help="반복할 거울 던전 횟수 (0 = 무한, 미지정 시 config.MAX_RUNS)")
    args = ap.parse_args()
    import config
    config.STOP_AT = {x.strip().upper() for x in args.stop_at.split(",") if x.strip()}
    if args.max_runs is not None:
        config.MAX_RUNS = args.max_runs
    prof = profiles.use(args.mode)
    diagnostics.start(args.mode)
    runner = None
    try:
        logging.getLogger("main").info("%s 거던 매크로 시작", prof.name)
        runner = Runner()
        try:
            runner.loop()
        finally:
            runner.close()
    except KeyboardInterrupt:
        diagnostics.event("stop", stop_reason="keyboard_interrupt")
    except Exception as exc:
        diagnostics.failure(exc, runner.screen if runner else None)
        logging.getLogger("main").exception("실행 실패")
        raise
    finally:
        diagnostics.finish()


if __name__ == "__main__":
    main()
