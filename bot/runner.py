"""메인 루프: 상태 판별 → 핸들러 실행 → 반복."""
from __future__ import annotations

import logging
from pathlib import Path
import time

import keyboard

import config
from bot import diagnostics, theme, controls, fusion_ui, handlers, mapgraph, memory, situation, states
from bot.handlers import HANDLERS, premove
from bot.screen import Screen
from bot.states import State, detect_state

log = logging.getLogger("runner")

REQUIRED_TEMPLATES = (
    ("entry/star_title",), ("entry/ego_title",), ("gift/choice_label",),
    ("entry/team_sin_cost",), ("map/map_marker",), ("theme/diff_hard",),
    ("theme/diff_normal",), ("shop/shop_title", "shop/shop_title_special"),
    ("battle/winrate_button", "battle/winrate_button_any", "battle/winrate_button_hover"),
)


def validate_templates(screen: Screen) -> None:
    missing = [" 또는 ".join(group) for group in REQUIRED_TEMPLATES
               if not any(screen.has_template(name) for name in group)]
    if missing:
        raise RuntimeError("필수 화면 템플릿 누락: " + ", ".join(missing))


class Runner:
    def __init__(self) -> None:
        self.screen = Screen()
        self.running = True
        self.paused = False
        self.runs_done = 0
        self._state = State.UNKNOWN
        self._state_since = time.time()

        try:
            validate_templates(self.screen)
            self._setup()
        except Exception:
            self.close()
            raise

    def _setup(self) -> None:
        self._stuck_count = 0
        self._last_floor = None
        diagnostics.event("window", resolution=[self.screen.region["width"], self.screen.region["height"]],
                          origin=[self.screen.region["left"], self.screen.region["top"]])
        self._shop_processed = False
        self._completion_pending = False
        self._paused_at = None
        self._hotkeys = []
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
                log.warning("단축키 등록 실패 → 단일 키 훅 사용 (%s)", key)
                remove = keyboard.on_press_key(key, lambda event, fn=action: fn())
            self._hotkeys.append(remove)

    def close(self) -> None:
        while getattr(self, "_hotkeys", None):
            remove = self._hotkeys.pop()
            try:
                remove()
            except (AttributeError, KeyError, ValueError):
                pass
        self.screen.close()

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
            self._state_since += now - self._paused_at
            self._paused_at = None
        else:
            self._paused_at = now
        self.paused = not self.paused
        diagnostics.event("pause", paused=self.paused)
        controls.gate.set_paused(self.paused)   # 동작 중이어도 다음 입력에서 바로 대기
        log.info("일시정지 (재개: %s)" % config.PAUSE_HOTKEY.upper() if self.paused else "재개")

    def _stop_flag_exists(self) -> bool:
        return (Path(config.DEBUG_DIR) / "stop.flag").exists()

    def _on_state_change(self, prev: State, cur: State) -> None:
        self._stuck_count = 0
        if cur in (State.NODE_PANEL, State.POPUP_STAR_CONFIRM, State.THEME_PACK):
            self._shop_processed = False
        if prev in (State.THEME_GIFT_CHOICE, State.REWARD_GIFT) and cur not in (State.THEME_GIFT_CHOICE, State.REWARD_GIFT):
            handlers.reset_gift_choice()
        log.info("상태: %s → %s", prev.name, cur.name)
        if cur == State.RUN_COMPLETE:
            self._completion_pending = True
        elif cur == State.DEFEAT:
            self._completion_pending = False
        elif self._completion_pending and cur in (State.LOBBY, State.DRIVER_SEAT, State.MD_ENTRY):
            # 결과 화면과 주간 보상 확인 사이에는 로딩과 미인식 프레임이 끼어들 수 있다.
            self._completion_pending = False
            self.runs_done += 1
            diagnostics.event("completed", runs_done=self.runs_done)
            log.info("던전 완료 %d회", self.runs_done)
            controls.refresh_rhythm(self.runs_done)
            if config.MAX_RUNS and self.runs_done >= config.MAX_RUNS:
                diagnostics.event("stop", stop_reason="max_runs")
                self.running = False

    def _check_stuck(self) -> bool:
        elapsed = time.time() - self._state_since
        if self._state == State.BATTLE_RUNNING:
            if elapsed > config.STUCK_TIMEOUT * 5:
                self.screen.save_debug("stuck_BATTLE_RUNNING")
                raise RuntimeError("전투 화면이 장시간 바뀌지 않아 실행을 중단했습니다.")
            return False
        if elapsed > config.STUCK_TIMEOUT:
            if self._stuck_count >= 2:
                self.screen.save_debug(f"stuck_{self._state.name}")
                raise RuntimeError(f"{self._state.name} 화면이 복구 시도 2회 후에도 넘어가지 않아 실행을 중단했습니다.")
            log.warning("%s 상태에서 %ds 정체 → 복구 시도", self._state.name, config.STUCK_TIMEOUT)
            self.screen.save_debug(f"stuck_{self._state.name}")
            self.screen.refresh_window()
            self._stuck_count += 1
            diagnostics.event("recovery", attempt=self._stuck_count, elapsed=round(elapsed, 2))
            if self._state == State.MAP:
                mapgraph.reset_plan()
            if self._state not in (State.LOADING, State.BATTLE_PREP):
                if config.GENERIC_BUTTONS:
                    button = situation.safe_button(situation.read_lines(self.screen, self.screen.grab()))
                    if button:
                        controls.click_at(self.screen.region, button[1], button[2], 160, 40)
                        self._state_since = time.time()
                        return True
                if not config.GENERIC_BUTTONS or self._stuck_count >= 2:
                    self.screen.focus()     # 키 입력은 활성 창으로 간다
                    controls.press("esc")
                    self._state_since = time.time()
                    return True
            self._state_since = time.time()

        return False

    def loop(self) -> None:
        log.info("시작 (정지: %s, 일시정지: %s)", config.STOP_HOTKEY, config.PAUSE_HOTKEY)
        memory.restore()                    # 판 중간에 다시 켰으면 층·보유 기프트 기억을 이어받음
        if config.IDLE_JIGGLE:
            controls.idle.start()           # 대기 중 클릭한 자리 근처에서 살짝씩 움직임
        try:
            self._loop()
        except controls.StopBot:
            pass
        finally:
            self.running = False
            controls.idle.stop()
        log.info("종료")

    def _loop(self) -> None:
        inferred_last = False
        while self.running:
            if self._stop_flag_exists():
                log.info("외부 정지 신호(stop.flag) 감지")
                self.stop("stop_flag")
                break
            if self.paused:
                time.sleep(0.5)
                continue

            cur = detect_state(self.screen)
            detector = "template"
            if cur == State.UNKNOWN:
                detector = "unknown"
                inferred = handlers.resolve_unknown(self.screen, force=inferred_last or self._state == State.LOADING)
                inferred_last = inferred not in (None, State.UNKNOWN, State.LOADING)
                if inferred_last or inferred == State.LOADING:
                    cur = inferred
                    detector = "ocr_fallback"
            else:
                handlers.reset_unknown()
                inferred_last = False
            floor = theme.run.floor
            if floor != getattr(self, "_last_floor", None):
                self._last_floor = floor
                diagnostics.event("progress", floor=floor - 1 if floor and floor > 1 else None,
                                  next_pack=floor, owned_count=len(theme.run.owned))
            if cur == State.TEAM_SELECT and handlers.lobby_navigation(self.screen, self.screen.grab()):
                cur, detector = State.LOBBY, "lobby_tabs"
            if cur != self._state or (self._state == State.UNKNOWN and not getattr(self, "_observed", False)):
                self._observed = True
                diagnostics.event("state", state=cur.name, detector=detector, runs_done=self.runs_done)
                self._on_state_change(self._state, cur)
                self._state, self._state_since = cur, time.time()
            if not self.running:
                break
            if config.STOP_AT and cur.name in config.STOP_AT:
                diagnostics.event("stop", stop_reason="stop_at")
                log.info("%s 화면 도착 → 여기서 멈춤 (점검용 --stop-at)", cur.name)
                break

            try:
                if self._check_stuck():
                    continue
                started = time.monotonic()
                if cur == State.SHOP and self._shop_processed:
                    handlers.retry_shop_exit(self.screen)
                else:
                    HANDLERS[cur](self.screen)
                elapsed = time.monotonic() - started
                if elapsed >= 3:
                    diagnostics.event("handler_duration", seconds=round(elapsed, 2))
                if cur == State.SHOP and not self._shop_processed:
                    # 첫 구매·합성 작업이 끝난 시점부터 화면 전환을 기다린다.
                    self._shop_processed = True
                    self._state_since = time.time()
                premove(self.screen, cur)       # 다음 화면에서 누를 버튼 근처로 미리 이동
            except controls.StopBot:
                break
            memory.save_if_changed()
            time.sleep(config.LOOP_INTERVAL)
