"""실행 루프: 화면 판별 → 단계 기록 → 정체 감시 → 행동.

  화면 판별   템플릿으로 보고, 안 되면 글자로 추론한다 (_observe)
  단계 기록   화면이 바뀌면 판·층·완료·패배를 정리한다 (_transition)
  정체 감시   단계별 제한 시간을 넘기면 재인식 → 안전 버튼 → ESC 순서로 복구한다 (_recover)
  일시 오류   캡처·OCR 실패는 간격을 늘려 가며 다시 시도하고, 한도를 넘을 때만 멈춘다 (_retry_later)
"""
from __future__ import annotations

import logging
from pathlib import Path
import time

import keyboard

import config
from bot import codes, controls, diagnostics, fusion_ui, handlers, memory, navigator, ocr, pack_log, shop, situation, states, theme, watchdog
from bot.handlers import HANDLERS, premove
from bot.navigator import nav
from bot.screen import Screen
from bot.states import State, detect_state

log = logging.getLogger("runner")

REQUIRED_TEMPLATES = (
    ("entry/star_title",), ("entry/ego_title",), ("gift/choice_label",),
    ("entry/team_sin_cost",), ("map/map_marker",), ("theme/diff_hard",),
    ("theme/diff_normal",), ("shop/shop_title", "shop/shop_title_special"),
    ("battle/winrate_button", "battle/winrate_button_any", "battle/winrate_button_hover"),
)
BACKOFF = (1, 2, 5, 10, 20, 30)         # 일시 오류 재시도 간격(초). 이만큼 연속 실패하면 멈춘다
HOME = (State.LOBBY, State.DRIVER_SEAT, State.MD_ENTRY)
ON_MAP = (State.MAP, State.NODE_PANEL, State.UNKNOWN, State.POPUP_CONFIRM)
PLAYING = (State.BATTLE_PREP, State.EVENT, State.SHOP, State.THEME_PACK)     # 판이 계속되고 있다는 확실한 증거
GIFTS = (State.THEME_GIFT_CHOICE, State.REWARD_GIFT)


def validate_templates(screen: Screen) -> None:
    missing = [" 또는 ".join(group) for group in REQUIRED_TEMPLATES
               if not any(screen.has_template(name) for name in group)]
    if missing:
        raise codes.fail("SYS-902", "%s", ", ".join(missing))


class Runner:
    def __init__(self) -> None:
        self.screen = Screen()
        self.running = True
        self.reset_state()
        try:
            validate_templates(self.screen)
            self._setup()
        except Exception:
            self.close()
            raise

    def reset_state(self) -> None:
        """화면·단축키와 무관한 실행 상태."""
        self.paused = False
        self.runs_done = 0
        self.defeats = 0                    # 이번 실행의 패배 수
        self._defeat_streak = 0
        self._defeated = False              # 이번 판에서 패배 화면을 봤는지
        self._settling = False              # 결과 화면을 봤고 로비로 돌아가기를 기다리는 중
        self._run_open = False
        self._state = State.UNKNOWN
        self._observed = False
        self._inferred_last = False
        self._floor = None
        self._shop_done = False
        self._faults = 0
        self._paused_at = None
        self._hotkeys = []
        self.watchdog = watchdog.Watchdog(time.time())
        self.pack_log = pack_log.PackLog()

    def _setup(self) -> None:
        diagnostics.event("window", resolution=[self.screen.region["width"], self.screen.region["height"]],
                          origin=[self.screen.region["left"], self.screen.region["top"]])
        handlers.reset_session()
        states.reset_scan_cache()
        fusion_ui.reset_view()
        controls.gate.reset()
        controls.refresh_rhythm(0)
        for key, action in ((config.STOP_HOTKEY, self.stop), (config.PAUSE_HOTKEY, self.toggle_pause)):
            try:
                remove = keyboard.add_hotkey(key, action)
            except AttributeError as exc:
                if "blocking_hotkeys" not in str(exc) or "+" in key or "," in key:
                    raise
                codes.report("SYS-101", "%s", key)
                remove = keyboard.on_press_key(key, lambda event, fn=action: fn())
            self._hotkeys.append(remove)

    def close(self) -> None:
        while self._hotkeys:
            remove = self._hotkeys.pop()
            try:
                remove()
            except (AttributeError, KeyError, ValueError):
                pass
        self.screen.close()

    # ---------------- 정지 · 일시정지 ----------------
    def stop(self, reason="requested") -> None:
        if not self.running:
            return
        diagnostics.event("stop", stop_reason=reason)
        log.info("정지 요청")
        self.running = False
        controls.gate.stop()                # 동작 중이어도 다음 입력에서 바로 멈춤

    def toggle_pause(self) -> None:
        if not self.running:
            return
        now = time.time()
        if self.paused and self._paused_at is not None:
            self.watchdog.shift(now - self._paused_at)
            self.pack_log.shift(now - self._paused_at)
            self._paused_at = None
        else:
            self._paused_at = now
        self.paused = not self.paused
        diagnostics.event("pause", paused=self.paused)
        controls.gate.set_paused(self.paused)   # 동작 중이어도 다음 입력에서 바로 대기
        log.info("일시정지 (재개: %s)" % config.PAUSE_HOTKEY.upper() if self.paused else "재개")

    def _stop_flag_exists(self) -> bool:
        return (Path(config.DEBUG_DIR) / "stop.flag").exists()

    # ---------------- 루프 ----------------
    def loop(self) -> None:
        log.info("시작 (정지: %s, 일시정지: %s)", config.STOP_HOTKEY, config.PAUSE_HOTKEY)
        memory.restore()                    # 판 중간에 다시 켰으면 층·보유 기프트 기억을 이어받음
        if config.IDLE_JIGGLE:
            controls.idle.start()           # 대기 중 클릭한 자리 근처에서 살짝씩 움직임
        diagnostics.watch_game(self)
        try:
            self._loop()
        except controls.StopBot:
            pass
        finally:
            self.running = False
            controls.idle.stop()
            self.pack_log.close("중단", time.time())
        log.info("종료 (완료 %d판, 패배 %d판)", self.runs_done, self.defeats)

    def _loop(self) -> None:
        while self.running:
            if self._stop_flag_exists():
                log.info("외부 정지 신호(stop.flag) 감지")
                self.stop("stop_flag")
                break
            if self.paused:
                time.sleep(0.5)
                continue
            try:
                if not self._tick():
                    break
            except controls.StopBot:
                break
            except codes.TransientError as exc:
                self._retry_later(exc)
                continue
            if self._faults:
                codes.report("SYS-103", "연속 실패 %d번 뒤", self._faults)
                self._faults = 0
            time.sleep(config.LOOP_INTERVAL)

    def _tick(self) -> bool:
        """한 바퀴. 멈춰야 하면 False."""
        cur, detector = self._observe()
        self._track_floor()
        if cur != self._state or (self._state == State.UNKNOWN and not self._observed):
            self._observed = True
            diagnostics.event("state", state=cur.name, detector=detector, runs_done=self.runs_done)
        if self.watchdog.observe(cur, time.time()):
            diagnostics.event("stage", stage=self.watchdog.stage)
            self.pack_log.stage(self.watchdog.stage, time.time())
        if cur != self._state:
            previous, self._state = self._state, cur
            self._transition(previous, cur)
        if not self.running:
            return False
        if config.STOP_AT and cur.name in config.STOP_AT:
            diagnostics.event("stop", stop_reason="stop_at")
            log.info("%s 화면 도착 → 여기서 멈춤 (점검용 --stop-at)", cur.name)
            return False
        alarm = self.watchdog.check(time.time())
        if alarm and self._recover(alarm):
            return True
        self._act(cur)
        memory.save_if_changed()
        return True

    # ---------------- 화면 판별 ----------------
    def _observe(self) -> tuple[State, str]:
        cur = detect_state(self.screen)
        if cur != State.UNKNOWN:
            handlers.reset_unknown()
            self._inferred_last = False
            detector = "template"
        else:
            guess = handlers.resolve_unknown(self.screen, force=self._inferred_last or self._state == State.LOADING)
            self._inferred_last = guess not in (None, State.UNKNOWN, State.LOADING)
            if not self._inferred_last and guess != State.LOADING:
                return State.UNKNOWN, "unknown"
            cur, detector = guess, "ocr_fallback"
        if cur == State.TEAM_SELECT and handlers.lobby_navigation(self.screen, self.screen.grab()):
            return State.LOBBY, "lobby_tabs"
        return cur, detector

    # ---------------- 단계 기록 ----------------
    def _track_floor(self) -> None:
        nxt = theme.run.floor
        if nxt == self._floor:
            return
        self._floor = nxt
        floor = nxt - 1 if nxt and nxt > 1 else None
        diagnostics.event("progress", floor=floor, next_pack=nxt, owned_count=len(theme.run.owned))
        if floor:
            self.watchdog.milestone(time.time())
            if not self._run_open:
                self._run_open = True
                diagnostics.event("run", what="resume")
            diagnostics.event("run", what="floor", floor=floor)
            choice, theme.run.choice = theme.run.choice, None
            self.pack_log.begin(choice, floor, self.runs_done + self.defeats + 1, time.time())

    def _transition(self, prev: State, cur: State) -> None:
        log.info("화면: %s → %s", prev.name, cur.name)
        if cur not in ON_MAP:
            nav.commit()
        if cur in (State.NODE_PANEL, State.POPUP_STAR_CONFIRM, State.THEME_PACK) and self._shop_done:
            self._shop_done = False
            shop.new_visit()
        if prev in GIFTS and cur not in GIFTS:
            handlers.reset_gift_choice()
        if cur == State.POPUP_STAR_CONFIRM:
            self._defeated = self._settling = False
            self._run_open = True
            self.watchdog.milestone(time.time())
            self.pack_log.close("중단", time.time())      # 결과 화면 없이 새 판으로 넘어간 경우
            diagnostics.event("run", what="start")
        elif cur == State.DEFEAT:
            self._defeated = self._settling = True
            self.pack_log.result_seen(time.time())
        elif self._defeated and cur in PLAYING:
            log.info("패배로 읽었지만 판이 계속됨 → 패배 표시 취소")
            self._defeated = self._settling = False
            self.pack_log.still_playing()
        elif cur == State.RUN_COMPLETE:
            self._settling = True
            self.pack_log.result_seen(time.time())
        elif self._settling and cur in HOME:
            # 결과 화면과 보상 확인 사이에는 로딩과 미인식 프레임이 끼어들 수 있어 로비까지 와야 한 판으로 센다.
            self._settling = False
            self._finish_run()

    def _finish_run(self) -> None:
        self._run_open = False
        self.watchdog.milestone(time.time())
        self.pack_log.close("패배" if self._defeated else pack_log.DONE, time.time())
        if self._defeated:
            self._defeated = False
            self.defeats += 1
            self._defeat_streak += 1
            diagnostics.event("defeat", defeats=self.defeats)
            diagnostics.event("run", what="defeat")
            codes.report("RUN-101", "이번 실행의 패배 %d판", self.defeats)
            if config.MAX_DEFEATS and self._defeat_streak >= config.MAX_DEFEATS:
                raise codes.fail("RUN-901", "%d판 연속", self._defeat_streak)
            return
        self._defeat_streak = 0
        self.runs_done += 1
        diagnostics.event("completed", runs_done=self.runs_done)
        diagnostics.event("run", what="completed")
        log.info("던전 완료 %d판", self.runs_done)
        controls.refresh_rhythm(self.runs_done)
        if config.MAX_RUNS and self.runs_done >= config.MAX_RUNS:
            diagnostics.event("stop", stop_reason="max_runs")
            self.running = False

    # ---------------- 행동 ----------------
    def _act(self, cur: State) -> None:
        started = time.monotonic()
        if cur == State.SHOP and self._shop_done:
            handlers.retry_shop_exit(self.screen)
        else:
            HANDLERS[cur](self.screen)
        elapsed = time.monotonic() - started
        if elapsed >= 3:
            diagnostics.event("handler_duration", seconds=round(elapsed, 2))
        if cur == State.SHOP and not self._shop_done:
            # 구매·합성이 끝난 시점부터 화면 전환을 기다린다.
            self._shop_done = True
            self.watchdog.touch(time.time())
        premove(self.screen, cur)

    # ---------------- 복구 ----------------
    def _recover(self, alarm: watchdog.Alarm) -> bool:
        """정체 복구 한 단계. 입력을 보냈으면 True (이번 바퀴의 행동은 건너뜀)."""
        self.screen.save_debug(f"stuck_{self._state.name}")
        if alarm.exhausted:
            raise codes.fail("WCH-901", "%s %.0f초 (%s)", alarm.where, alarm.seconds,
                             codes.CODES[alarm.code].title)
        step = self.watchdog.plan(alarm.step)
        codes.report(alarm.code, "%s %.0f초 → %s", alarm.where, alarm.seconds, step)
        self.pack_log.recovery()
        diagnostics.event("recovery", attempt=alarm.step + 1, step=step, cause=alarm.code,
                          elapsed=round(alarm.seconds, 2))
        self.screen.refresh_window()
        states.reset_scan_cache()
        handlers.relearn()
        if alarm.step == 0:
            return False
        if self.watchdog.button_allowed and config.GENERIC_BUTTONS:
            button = situation.safe_button(situation.read_lines(self.screen, self.screen.grab()))
            if button:
                log.info("복구: '%s' 누름", button[0])
                controls.click_at(self.screen.region, button[1], button[2], 160, 40)
                return True
        if alarm.step == 2 and self.watchdog.esc_allowed:
            log.info("복구: ESC 누름")
            self.screen.focus()         # 키 입력은 활성 창으로 간다
            controls.press("esc")
            # 닫을 창이 없던 화면에서는 ESC가 '던전 진행도' 메뉴를 연다. 그대로 두면 메뉴 글자를 선택지로 읽는다.
            time.sleep(0.8)
            if navigator.close_dialog(self.screen, self.screen.grab()):
                log.info("복구: ESC로 열린 메뉴를 닫음")
            return True
        return False

    def _retry_later(self, exc: codes.TransientError) -> None:
        self._faults += 1
        if self._faults > len(BACKOFF):
            raise codes.fail("SYS-903", "%s", exc) from exc
        wait = BACKOFF[self._faults - 1]
        codes.report(exc.code, "%s (%d/%d, %d초 뒤 재시도)", exc.detail or "원인 미상",
                     self._faults, len(BACKOFF), wait)
        if exc.code.startswith("OCR"):
            ocr._engine.close()
        if self._state == State.SHOP and self._faults >= 2:
            self._shop_done = True          # 상점 작업을 처음부터 반복하지 않고 나가는 동작만 이어 간다
        end = time.monotonic() + wait
        while self.running and time.monotonic() < end:
            time.sleep(0.2)
        self.watchdog.shift(wait)
        if exc.code.startswith("CAP"):
            try:
                self.screen.refresh_window()
            except codes.BotError as again:
                log.info("창을 아직 못 찾음: %s", again)
