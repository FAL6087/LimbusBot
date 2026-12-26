# 테스트에 필요한 캡처 이미지

`debug/`는 개인정보가 들어갈 수 있어 저장소에 올리지 않는다(`.gitignore`). 그래서 새로 받은 저장소와 GitHub Actions에서는
아래 테스트 4개가 건너뛰어진다. 원본이 있는 PC에서는 저장소 루트의 `debug/`에 같은 이름으로 두면 자동으로 실행된다.
이미지는 모두 1920x1080 게임 화면 원본 PNG를 기준으로 한다.

## 없으면 건너뛰는 테스트 4개

| 테스트 | 필요한 파일 | 화면 내용 |
|---|---|---|
| `test_bot_audit` `test_overclock_visual_gate` | `debug/live_double_hole_confirmed_ego_NN.png` (NN은 두 자리 번호, 1장 이상) | E.G.O. 오버클록 연출을 순서대로 찍은 프레임. 27번까지는 OVER CLOCK 표시가 없고 28번부터 있어야 한다. 양쪽 경계를 모두 검사하려면 27번 이하와 28번 이상이 다 필요하다. |
| `test_log_regressions` `test_saved_frames` | `debug/sessions/20261219_*/screens/*.png` 가운데 이름에 `stuck_TEAM_SELECT`, `generic_확인`, `ocr_THEME_GIFT_CHOICE`, `ocr_RUN_COMPLETE`가 든 파일 | 차례로 로비 수감자 탭, 승리 확인 팝업, 이미 선택된 기프트 카드, 판 종료 보상 화면 |
| `test_log_regressions` `test_legacy_double_hole` | `debug/live_double_hole_` 뒤에 `team`, `first_ego`, `start_gift`, `observe_both`, `first_prep`, `turn_not_started`가 붙은 `.png` 6장 (모두 있어야 실행) | 차례로 쌍구멍 편성, 파우스트 구멍 E.G.O. 카드, 시작 기프트의 찢어진 밴돌리어, 관측 대상 2개, START 활성, START 비활성 |
| `test_log_regressions` `test_unconnected_map_clicks` | `debug/sessions/20261219_*/screens/*mapclick_before.png` (1장 이상) | 연결되지 않은 아래쪽 칸을 누르기 직전의 지도 |

- `test_saved_frames`의 `ocr_RUN_COMPLETE`는 파일 이름의 시각(`111314`, `111322` 등)으로 기대 클릭 위치를 정한다. 이름을 바꾸면 안 된다.
- `test_saved_frames`는 `20261219_*/screens`에 PNG가 하나라도 있으면 건너뛰지 않는다. 위 네 종류가 없으면 검사 없이 통과한다.
- 세션 캡처 2종은 2026-12-19 실행의 특정 장면과 좌표에 맞춰져 있어 새 캡처로 대신할 수 없다. 원본 세션 폴더가 필요하다.
- `debug/run*/06_TEAM_SELECT.png`(던전 편성 화면)가 있으면 `test_saved_frames`가 로비로 오인하지 않는지도 검사한다.

## 없어도 통과하지만 일부 검사가 빠지는 파일

건너뜀으로 표시되지 않는다. 모두 `test_bot_audit`에서 쓴다.

| 파일 | 테스트 | 없을 때 |
|---|---|---|
| `debug/013220_ocr_RUN_COMPLETE.png`, `debug/013316_ocr_RUN_COMPLETE.png` | 주간 보상 토글 | 실제 화면 판정 생략, 합성 화면만 검사 |
| `debug/shop_kw/162508_1_before.png` | `test_shop_fusion_close_tier_and_dedup` | IV 등급 판독 생략 |
| `debug/160644_ocr_SHOP.png` | `test_shop_fusion_close_tier_and_dedup` | 특별한 상점 인식 생략 |
| `debug/163625_ocr_BATTLE_RUNNING.png` | `test_battle_prep_mouse_fallback` | 승률 버튼 위치 확인 생략 |
| `debug/162549_stuck_EVENT.png` | `test_event_check_red_labels_and_fallback`, `test_event_check_decoy_reserve_sinner` | 판정 등급과 대기 인격 인식 생략 |
| `debug/fusion/163342_tier_mismatch.png` | `test_fusion_burn_badge_no_starlight_and_tier_descent` | 합성 화면의 화상 표시 판독 생략 |
| `debug/ref/10.png` | `test_double_profile_route_and_hp_trials` | 합성 화면으로 대체 |
| `debug/ref/33.png`, `debug/051117_stuck_BATTLE_PREP.png`, `debug/ref/69.png` | `test_double_portraits_and_boss_turns` | 합성 화면으로 대체 |
