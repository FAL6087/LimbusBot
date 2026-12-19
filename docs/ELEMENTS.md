# 화면 요소 목록

`python tools/build_elements.py`가 만든 파일입니다 (2026-12-08 03:22, 스크린샷 370장 기준). 직접 고치지 마세요.

- **고정**: 늘 같은 자리에 나오는 요소. 봇은 그 자리(찾는 영역)에서만 대조합니다.
- **본 화면**: 그 요소가 보인 화면 종류와 (보인 장수/그 화면 전체 장수).
- **판별용**: 그 요소가 보이면 봇이 그 화면이라고 판단하는 요소.

## battle

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `battle/duote` | 165×65 | 예 | 1700,101~1914,214 | BATTLE_PREP 7/7 | 0.951 |  |
| `battle/enemy_slot` | 40×40 | 아니오 | 1066,351~1154,439 | BATTLE_PREP 1/7 | 1.0 |  |
| `battle/focus_lens` | 80×80 | 예 | 348,788~476,916 | BATTLE_PREP 2/7 | 0.983 |  |
| `battle/p_heir` | 52×46 | 예 | 1220,928~1321,1023 | BATTLE_PREP 5/7, UNKNOWN 2/80 | 0.959 |  |
| `battle/p_hongwon_lord` | 52×46 | 아니오 | 492,928~951,1035 | NODE_PANEL 10/12, TEAM_SELECT 7/36, MAP 5/82, BATTLE_PREP 5/7, UNKNOWN 2/80 | 0.864 |  |
| `battle/p_hongwon_ronin` | 52×46 | 아니오 | 460,928~1080,1036 | NODE_PANEL 10/12, TEAM_SELECT 7/36, MAP 5/82, BATTLE_PREP 5/7, UNKNOWN 2/80 | 0.858 |  |
| `battle/p_myo_leader` | 52×46 | 아니오 | 228,928~1080,1036 | NODE_PANEL 10/12, TEAM_SELECT 7/36, MAP 5/82, BATTLE_PREP 5/7, UNKNOWN 2/80 | 0.873 |  |
| `battle/p_o_leader` | 52×46 | 아니오 | 111,928~957,1024 | BATTLE_PREP 5/7, UNKNOWN 2/80, TEAM_SELECT 2/36 | 0.854 |  |
| `battle/p_yu` | 52×46 | 아니오 | 1100,928~1413,1035 | NODE_PANEL 10/12, TEAM_SELECT 7/36, MAP 5/82, BATTLE_PREP 5/7, UNKNOWN 2/80 | 0.902 |  |
| `battle/p_yu_leader` | 52×46 | 아니오 | 737,928~1067,1035 | TEAM_SELECT 7/36, MAP 5/82, BATTLE_PREP 5/7, UNKNOWN 2/80 | 0.866 |  |
| `battle/pigritia` | 150×50 | 예 | 891,301~1089,399 | UNKNOWN 2/80 | 0.985 |  |
| `battle/running_indicator` | 60×60 | 예 | 1714,7~1822,126 | BATTLE_RUNNING 2/2 | 0.999 | BATTLE_RUNNING |
| `battle/turn_1` | 37×42 | 예 | 64,76~149,166 | BATTLE_PREP 7/7 | 0.995 |  |
| `battle/winrate_button` | 108×47 | 예 | 1448,761~1605,857 | BATTLE_PREP 7/7 | 0.984 | BATTLE_PREP |
| `battle/winrate_button_any` | 108×47 | 아니오 | 1448,761~1605,857 | BATTLE_PREP 7/7 | 0.984 | BATTLE_PREP |

## check

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `check/label_high` | 42×23 | 아니오 | 386,883~1318,973 | UNKNOWN 1/80, EVENT 1/8 | 0.954 |  |
| `check/label_mid` | 42×25 | 아니오 | 489,881~585,973 | UNKNOWN 1/80, EVENT 1/8 | 0.966 |  |

## common

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `common/back_arrow` | 98×55 | 예 | 69,15~222,129 | TEAM_SELECT 35/36, POPUP_LOW_LEVEL 4/4 | 0.96 |  |
| `common/loading` | 197×37 | 예 | 1614,914~1859,999 | LOADING 3/3 | 0.917 | LOADING |
| `common/personality_back` | 218×48 | 아니오 | 18,52~284,148 | UNKNOWN 1/80 | 1.0 |  |

## cost_digits

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `cost_digits/0_000617_1` | 16×24 | 아니오 | 678,216~1450,948 | UNKNOWN 37/80, SHOP 28/34 | 0.856 |  |
| `cost_digits/0_69.png_1` | 16×24 | 아니오 | 678,216~1452,954 | UNKNOWN 37/80, SHOP 28/34, POPUP_GIFT_ACQUIRED 13/28 | 0.855 |  |
| `cost_digits/0_price_a` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/0_price_b` | 16×24 | 예 | 1797,288~1862,360 | UNKNOWN 41/80, SHOP 31/34, POPUP_GIFT_ACQUIRED 21/28 | 0.852 |  |
| `cost_digits/1_72.png_2` | 16×24 | 아니오 | 0,54~1814,1030 | MAP 65/82, UNKNOWN 61/80, TEAM_SELECT 36/36, SHOP 30/34, POPUP_GIFT_ACQUIRED 23/28, NODE_PANEL 10/12, MD_ENTRY 4/6, POPUP_LOW_LEVEL 4/4, EVENT 4/8, DRIVER_SEAT 3/4, THEME_PACK 3/7, POPUP_MD_ENTER 2/3, LOBBY 2/3, EGO_KEYWORD 2/4, LOADING 2/3, BATTLE_PREP 2/7, STAR_BLESSING 2/5 | 0.854 |  |
| `cost_digits/2_000837_0` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/2_000837_2` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/3_price_a` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/4_000837_1` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/4_000837_3` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/4_21_clo_2` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/4_72.png_0` | 16×24 | 아니오 | 1206,162~1785,797 | UNKNOWN 5/80 | 0.854 |  |
| `cost_digits/5_233334_0` | 16×24 | 예 | 1632,863~1696,935 | UNKNOWN 10/80 | 0.855 |  |
| `cost_digits/5_233334_2` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/5_69.png_2` | 16×24 | 예 | 1632,863~1696,935 | UNKNOWN 10/80 | 0.868 |  |
| `cost_digits/6_000837_1` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/6_000837_2` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/6_233334_1` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/6_69.png_0` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/6_72.png_1` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/7_000617_0` | 16×24 | 아니오 | 279,21~1775,1032 | TEAM_SELECT 36/36, MAP 29/82, UNKNOWN 15/80, NODE_PANEL 12/12, SHOP 10/34, MD_ENTRY 5/6, POPUP_LOW_LEVEL 4/4, POPUP_GIFT_ACQUIRED 3/28, POPUP_MD_ENTER 3/3, LOBBY 3/3, DRIVER_SEAT 3/4, THEME_GIFT_CHOICE 2/2, STAR_BLESSING 2/5, POPUP_STAR_CONFIRM 1/3 | 0.851 |  |
| `cost_digits/7_000617_2` | 16×24 | 아니오 | 279,21~1774,1032 | TEAM_SELECT 34/36, MAP 28/82, UNKNOWN 16/80, NODE_PANEL 11/12, SHOP 10/34, MD_ENTRY 4/6, BATTLE_PREP 4/7, POPUP_GIFT_ACQUIRED 3/28, POPUP_MD_ENTER 3/3, LOBBY 3/3, DRIVER_SEAT 3/4, THEME_GIFT_CHOICE 2/2, POPUP_LOW_LEVEL 2/4 | 0.851 |  |
| `cost_digits/7_21_clo_1` | 16×24 | 아니오 | 280,21~1775,1032 | TEAM_SELECT 36/36, MAP 29/82, UNKNOWN 13/80, NODE_PANEL 12/12, SHOP 10/34, MD_ENTRY 5/6, POPUP_LOW_LEVEL 4/4, POPUP_GIFT_ACQUIRED 3/28, POPUP_MD_ENTER 3/3, LOBBY 3/3, DRIVER_SEAT 3/4, THEME_GIFT_CHOICE 2/2 | 0.854 |  |
| `cost_digits/8_000837_0` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/9_21_clo_0` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `cost_digits/9_price_a` | 16×24 | - | (저장된 화면에서 본 적 없음) | - | - |  |

## digits

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `digits/enemy_1_1052` | 16×22 | 아니오 | 1020,448~1173,541 | BATTLE_PREP 2/7 | 0.854 |  |
| `digits/enemy_2_1111` | 16×22 | 아니오 | 1121,414~1185,484 | BATTLE_PREP 1/7 | 0.9 |  |
| `digits/enemy_2_1152` | 16×22 | 아니오 | 1078,328~1142,398 | BATTLE_PREP 1/7 | 0.914 |  |
| `digits/enemy_3_1025` | 16×22 | 아니오 | 993,385~1633,551 | BATTLE_PREP 1/7, UNKNOWN 1/80 | 0.863 |  |
| `digits/panel_3_1273` | 28×36 | 아니오 | 761,17~1675,957 | TEAM_SELECT 12/36, UNKNOWN 11/80, BATTLE_PREP 5/7, POPUP_LOW_LEVEL 4/4, NODE_PANEL 4/12, MAP 2/82 | 0.851 |  |
| `digits/panel_4_1030` | 28×36 | 아니오 | 226,17~1676,957 | TEAM_SELECT 29/36, UNKNOWN 7/80, MAP 6/82, NODE_PANEL 6/12, BATTLE_PREP 5/7 | 0.862 |  |
| `digits/panel_4_1152` | 28×36 | 아니오 | 219,17~1676,957 | TEAM_SELECT 22/36, MAP 6/82, NODE_PANEL 6/12, BATTLE_PREP 6/7, UNKNOWN 6/80 | 0.85 |  |
| `digits/panel_5_908` | 28×36 | 아니오 | 669,17~1675,957 | MAP 46/82, TEAM_SELECT 23/36, BATTLE_PREP 5/7, UNKNOWN 4/80, NODE_PANEL 4/12 | 0.851 |  |
| `digits/panel_6_665` | 28×36 | 예 | 627,873~703,957 | BATTLE_PREP 2/7, UNKNOWN 2/80 | 0.894 |  |
| `digits/panel_6_787` | 28×36 | 아니오 | 749,17~1760,957 | MAP 11/82, NODE_PANEL 6/12, BATTLE_PREP 5/7, UNKNOWN 4/80 | 0.862 |  |
| `digits/panel_7_543` | 28×36 | 아니오 | 271,742~824,957 | BATTLE_PREP 5/7, UNKNOWN 4/80 | 0.85 |  |
| `digits/res_o_0_237` | 13×26 | 아니오 | 534,151~1906,1047 | TEAM_SELECT 11/36, BATTLE_PREP 6/7, UNKNOWN 2/80, STAR_BLESSING 2/5, DRIVER_SEAT 1/4 | 0.855 |  |
| `digits/res_o_2_335` | 13×26 | 아니오 | 238,28~1893,1000 | MAP 15/82, DRIVER_SEAT 3/4, BATTLE_PREP 2/7, UNKNOWN 2/80, LOBBY 2/3, POPUP_STAR_CONFIRM 2/3, POPUP_GIFT_ACQUIRED 1/28, TEAM_SELECT 1/36 | 0.877 |  |
| `digits/res_o_3_286` | 13×26 | 아니오 | 534,42~1906,999 | THEME_PACK 6/7, DRIVER_SEAT 4/4, LOBBY 3/3, BATTLE_PREP 2/7, UNKNOWN 2/80, POPUP_STAR_CONFIRM 2/3, THEME_OBSERVE 1/1, TEAM_SELECT 1/36 | 0.864 |  |
| `digits/res_o_4_481` | 13×26 | 아니오 | 212,46~1679,1047 | UNKNOWN 23/80, SHOP 17/34, POPUP_GIFT_ACQUIRED 6/28, STAR_BLESSING 4/5, POPUP_STAR_CONFIRM 3/3, EVENT 1/8 | 0.853 |  |
| `digits/res_o_6_530` | 13×26 | 아니오 | 670,493~1906,988 | LOBBY 3/3, DRIVER_SEAT 3/4, BATTLE_PREP 2/7 | 0.967 |  |
| `digits/res_t_1_335` | 9×26 | 예 | 1836,298~1893,372 | BATTLE_PREP 2/7, UNKNOWN 2/80 | 0.998 |  |
| `digits/res_t_1_384` | 9×26 | 아니오 | 78,20~1893,1048 | REWARD_CARD 36/36, TEAM_SELECT 30/36, UNKNOWN 19/80, SHOP 8/34, BATTLE_PREP 7/7, MD_ENTRY 5/6, POPUP_LOW_LEVEL 4/4, DRIVER_SEAT 3/4, POPUP_MD_ENTER 2/3, EVENT 2/8, MAP 1/82 | 0.859 |  |
| `digits/res_t_2_433` | 9×26 | 아니오 | 242,71~1893,1000 | DRIVER_SEAT 4/4, LOBBY 3/3, BATTLE_PREP 2/7, UNKNOWN 2/80, POPUP_GIFT_ACQUIRED 1/28, MAP 1/82, TEAM_SELECT 1/36 | 0.944 |  |

## entry

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `entry/driver_md_label` | 150×50 | 예 | 576,436~774,534 | DRIVER_SEAT 3/4 | 0.983 | DRIVER_SEAT |
| `entry/driver_md_label_event` | 115×33 | 아니오 | 581,288~744,369 | DRIVER_SEAT 1/4 | 1.0 | DRIVER_SEAT |
| `entry/ego_gift_thorn` | 128×33 | 아니오 | 1276,311~1452,392 | EGO_KEYWORD 1/4 | 1.0 |  |
| `entry/ego_title` | 310×50 | 예 | 1156,191~1515,291 | EGO_KEYWORD 4/4 | 0.979 | EGO_KEYWORD |
| `entry/ego_zero_of_two` | 65×45 | 예 | 1656,831~1769,925 | EGO_KEYWORD 4/4 | 0.97 |  |
| `entry/md_in_progress` | 165×44 | 예 | 861,354~1074,446 | MD_ENTRY 2/6 | 0.946 |  |
| `entry/md_status` | 105×40 | 예 | 1330,191~1484,279 | MD_ENTRY 6/6 | 0.966 | MD_ENTRY |
| `entry/popup_enter_text` | 325×45 | 예 | 876,471~1249,565 | POPUP_MD_ENTER 3/3 | 0.995 | POPUP_MD_ENTER |
| `entry/popup_gift_acquired` | 540×50 | 예 | 665,225~1254,324 | POPUP_GIFT_ACQUIRED 28/28 | 0.969 | POPUP_GIFT_ACQUIRED |
| `entry/popup_low_level` | 150×37 | 예 | 833,549~1035,636 | POPUP_LOW_LEVEL 4/4 | 0.968 | POPUP_LOW_LEVEL |
| `entry/popup_star_confirm` | 190×38 | 예 | 835,224~1079,312 | POPUP_STAR_CONFIRM 3/3 | 0.982 | POPUP_STAR_CONFIRM |
| `entry/star_available_120` | 75×38 | 예 | 1455,38~1579,124 | STAR_BLESSING 3/5 | 0.99 |  |
| `entry/star_title` | 300×50 | 예 | 181,28~530,126 | STAR_BLESSING 5/5, POPUP_STAR_CONFIRM 3/3 | 0.973 | STAR_BLESSING |
| `entry/team_sin_cost` | 85×30 | 예 | 1590,156~1724,239 | TEAM_SELECT 33/36, POPUP_LOW_LEVEL 4/4 | 0.87 | TEAM_SELECT |
| `entry/theme_pack_title` | 210×52 | 예 | 875,126~1138,226 | THEME_PACK 7/7 | 0.91 | THEME_PACK |
| `entry/theme_pack_title_normal` | 210×52 | 예 | 876,126~1138,226 | THEME_PACK 7/7 | 0.905 | THEME_PACK |

## event

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `event/check_start_right` | 110×57 | 아니오 | 1666,916~1824,1021 | EVENT 1/8 | 1.0 | EVENT |
| `event/choice_header` | 134×53 | 아니오 | 1044,141~1226,242 | EVENT 1/8 | 1.0 |  |
| `event/next_right` | 110×70 | 아니오 | 1666,934~1824,1052 | EVENT 1/8 | 1.0 | EVENT |
| `event/return` | 220×70 | 예 | 1566,901~1834,1019 | EVENT 2/8 | 0.997 | EVENT |
| `event/skip_gray` | 195×75 | 예 | 1580,896~1825,1031 | EVENT 4/8 | 0.91 | EVENT |
| `event/skip_red` | 195×75 | 예 | 1580,896~1824,1032 | EVENT 4/8 | 0.906 | EVENT |

## fuse

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `fuse/corner` | 30×30 | 아니오 | 1021,359~1674,712 | POPUP_GIFT_ACQUIRED 17/28, UNKNOWN 5/80 | 0.89 |  |
| `fuse/owned_header` | 260×43 | 아니오 | 931,301~1240,392 | UNKNOWN 8/80 | 0.936 |  |
| `fuse/recipe_header` | 155×43 | 아니오 | 931,301~1134,392 | UNKNOWN 1/80 | 1.0 |  |
| `fuse/title` | 420×65 | 예 | 725,95~1194,214 | POPUP_GIFT_ACQUIRED 20/28, UNKNOWN 12/80 | 0.856 |  |

## gift

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `gift/choice_label` | 152×28 | 아니오 | 556,207~1550,283 | THEME_GIFT_CHOICE 2/2 | 0.952 | THEME_GIFT_CHOICE |
| `gift/thunder_branch` | 112×34 | 예 | 1273,244~1434,326 | THEME_GIFT_CHOICE 2/2 | 0.98 |  |

## lobby

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `lobby/copy_button` | 105×43 | 아니오 | 344,171~520,262 | LOBBY 3/3 | 0.981 | LOBBY |

## map

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `map/map_marker` | 155×55 | 예 | 105,105~321,219 | MAP 82/82, NODE_PANEL 10/12, POPUP_GIFT_ACQUIRED 2/28 | 0.885 | MAP |
| `map/node_battle` | 80×56 | 예 | 1021,386~1150,492 | MAP 3/82, UNKNOWN 1/80 | 0.865 |  |
| `map/node_enter` | 155×63 | 예 | 1605,757~1809,869 | NODE_PANEL 12/12 | 0.982 | NODE_PANEL |
| `map/node_event` | 100×85 | 예 | 1778,359~1920,495 | MAP 3/82, POPUP_GIFT_ACQUIRED 1/28 | 0.893 |  |
| `map/train` | 100×115 | 예 | 631,309~779,474 | MAP 9/82, UNKNOWN 4/80 | 0.906 |  |

## mapz

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `mapz/abno_dark` | 72×56 | 아니오 | 852,572~1307,818 | MAP 47/82 | 0.868 |  |
| `mapz/battle_bright` | 72×56 | 아니오 | 804,306~924,410 | MAP 1/82 | 1.0 |  |
| `mapz/battle_bright_line` | 72×56 | 아니오 | 804,466~924,570 | MAP 1/82 | 1.0 |  |
| `mapz/battle_bright_old` | 72×56 | 아니오 | 737,248~857,352 | MAP 1/82 | 1.0 |  |
| `mapz/battle_dark` | 72×56 | 아니오 | 1044,412~1307,818 | MAP 47/82 | 0.888 |  |
| `mapz/battle_dark_old` | 72×56 | 예 | 660,394~780,498 | MAP 43/82 | 0.859 |  |
| `mapz/battle_glow` | 72×56 | 예 | 804,572~924,676 | MAP 2/82 | 1.0 |  |
| `mapz/boss` | 72×56 | 아니오 | 1761,466~1881,570 | MAP 1/82 | 1.0 |  |
| `mapz/boss_2f` | 72×56 | 예 | 1426,554~1546,658 | MAP 43/82 | 1.0 |  |
| `mapz/boss_old` | 72×56 | 아니오 | 1695,408~1815,512 | MAP 1/82 | 1.0 |  |
| `mapz/elite_dark` | 72×56 | 예 | 995,412~1115,516 | MAP 4/82 | 1.0 |  |
| `mapz/q_bright` | 72×56 | 아니오 | 737,568~924,729 | MAP 2/82 | 0.854 |  |
| `mapz/q_bright_2f` | 72×56 | 예 | 1044,554~1164,658 | MAP 41/82 | 1.0 |  |
| `mapz/q_bright_old` | 72×56 | 아니오 | 737,408~857,512 | MAP 1/82 | 1.0 |  |
| `mapz/q_dark` | 72×56 | 아니오 | 996,619~1116,723 | MAP 1/82 | 1.0 |  |
| `mapz/q_dark_2f` | 72×56 | 예 | 662,547~782,651 | MAP 43/82 | 1.0 |  |
| `mapz/q_dark_old` | 72×56 | 예 | 1378,407~1498,511 | MAP 4/82 | 0.876 |  |
| `mapz/shop` | 72×56 | 아니오 | 1571,411~1691,569 | MAP 5/82 | 0.859 |  |
| `mapz/shop_2f` | 72×56 | 예 | 1237,552~1357,656 | MAP 43/82 | 1.0 |  |
| `mapz/shop_old` | 72×56 | 아니오 | 1505,408~1625,512 | MAP 1/82 | 1.0 |  |
| `mapz/train` | 68×65 | 아니오 | 548,401~664,514 | MAP 1/82 | 1.0 |  |
| `mapz/train_face` | 44×38 | 아니오 | 627,398~719,514 | MAP 10/82 | 0.971 |  |
| `mapz/train_low` | 60×44 | 예 | 860,404~968,496 | MAP 43/82 | 1.0 |  |

## reward

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `reward/card_title` | 430×50 | 예 | 566,151~1044,249 | REWARD_CARD 36/36 | 1.0 | REWARD_CARD |

## shop

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `shop/kw_burn` | 28×28 | 아니오 | 99,137~1762,1048 | SHOP 31/34, UNKNOWN 21/80, POPUP_GIFT_ACQUIRED 19/28, MAP 17/82, NODE_PANEL 10/12, TEAM_SELECT 6/36, BATTLE_PREP 5/7, EGO_KEYWORD 4/4, LOBBY 3/3, DRIVER_SEAT 3/4, THEME_PACK 3/7, LOADING 2/3, MD_ENTRY 1/6, POPUP_MD_ENTER 1/3, EVENT 1/8 | 0.85 |  |
| `shop/kw_vibration` | 30×28 | 아니오 | 283,391~1866,882 | SHOP 22/34, POPUP_GIFT_ACQUIRED 21/28, UNKNOWN 17/80, DRIVER_SEAT 2/4 | 0.85 |  |
| `shop/p_hongwon_lord` | 49×44 | 예 | 674,912~776,1005 | SHOP 5/34, POPUP_GIFT_ACQUIRED 1/28, EVENT 1/8 | 0.984 |  |
| `shop/shop_title` | 130×50 | 예 | 294,132~475,234 | SHOP 34/34, POPUP_GIFT_ACQUIRED 1/28 | 0.988 | SHOP |

## team

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `team/list_header` | 90×34 | 예 | 119,382~264,468 | TEAM_SELECT 5/36, POPUP_LOW_LEVEL 4/4 | 0.942 |  |
| `team/normal_title` | 280×38 | 예 | 305,139~639,230 | TEAM_SELECT 2/36, POPUP_LOW_LEVEL 1/4 | 0.989 |  |

## theme

| 요소 | 크기 | 고정 | 찾는 영역 (x1,y1~x2,y2) | 본 화면 | 최저 점수 | 판별용 |
|---|---|---|---|---|---|---|
| `theme/diff_hard` | 68×38 | 예 | 1347,38~1464,124 | THEME_PACK 5/7, THEME_OBSERVE 1/1 | 0.991 |  |
| `theme/diff_normal` | 70×38 | 예 | 1255,27~1374,124 | THEME_PACK 2/7 | 0.961 |  |
| `theme/floor_1` | 67×53 | 아니오 | 33,105~896,227 | MAP 12/82, THEME_PACK 6/7, UNKNOWN 2/80, POPUP_GIFT_ACQUIRED 1/28 | 0.855 |  |
| `theme/floor_2` | 67×53 | 예 | 38,105~153,206 | MAP 51/82, NODE_PANEL 10/12, UNKNOWN 3/80 | 0.855 |  |
| `theme/floor_3` | 67×53 | 예 | 37,105~154,206 | MAP 56/82, NODE_PANEL 10/12, UNKNOWN 2/80, POPUP_GIFT_ACQUIRED 1/28 | 0.861 |  |
| `theme/floor_4` | 67×53 | 예 | 40,105~155,206 | MAP 14/82 | 0.957 |  |
| `theme/floor_5` | 67×53 | - | (저장된 화면에서 본 적 없음) | - | - |  |
| `theme/observe_mode_icon` | 62×62 | 아니오 | 356,276~466,386 | THEME_PACK 1/7 | 1.0 |  |
| `theme/observe_popup_title` | 190×45 | 아니오 | 536,146~774,239 | THEME_OBSERVE 1/1 | 1.0 | THEME_OBSERVE |
| `theme/observe_unavailable` | 92×28 | 아니오 | 1426,328~1566,404 | THEME_OBSERVE 1/1 | 1.0 |  |
| `theme/pack_casino_poor` | 184×46 | 아니오 | 212,638~1076,732 | THEME_PACK 2/7 | 0.994 |  |
| `theme/pack_factory_automation` | 173×46 | 아니오 | 533,638~1702,736 | THEME_PACK 3/7 | 0.963 |  |
| `theme/pack_hell_chicken` | 155×46 | 아니오 | 231,640~434,734 | THEME_PACK 1/7 | 1.0 |  |

## 딴 곳에서 닮은 모양 (주의)

제자리가 아닌 곳에서 한 번 맞은 기록입니다. 고정 요소는 제자리에서만 대조하므로 이런 것에 속지 않습니다.

| 요소 | 닮은 모양이 있던 화면 | 위치 | 점수 |
|---|---|---|---|
| `battle/p_heir` | TEAM_SELECT | 945,955 | 0.88 |
| `cost_digits/0_69.png_1` | UNKNOWN | 1507,236 | 0.88 |
| `cost_digits/1_72.png_2` | MAP | 1557,278 | 0.9 |
| `cost_digits/1_72.png_2` | MAP | 1803,743 | 0.94 |
| `cost_digits/1_72.png_2` | MAP | 1001,858 | 0.9 |
| `cost_digits/1_72.png_2` | UNKNOWN | 1060,840 | 0.92 |
| `cost_digits/1_72.png_2` | UNKNOWN | 695,907 | 0.89 |
| `cost_digits/1_72.png_2` | MAP | 1108,472 | 0.88 |
| `cost_digits/1_72.png_2` | MAP | 8,946 | 0.89 |
| `cost_digits/1_72.png_2` | UNKNOWN | 959,833 | 0.89 |
| `cost_digits/1_72.png_2` | MAP | 64,748 | 0.91 |
| `cost_digits/1_72.png_2` | MAP | 418,792 | 0.86 |
| `cost_digits/1_72.png_2` | UNKNOWN | 8,816 | 0.9 |
| `cost_digits/1_72.png_2` | MAP | 76,1045 | 0.91 |
| `cost_digits/1_72.png_2` | MAP | 63,772 | 0.9 |
| `cost_digits/1_72.png_2` | POPUP_GIFT_ACQUIRED | 31,547 | 0.9 |
| `cost_digits/1_72.png_2` | MAP | 850,858 | 0.91 |
| `cost_digits/1_72.png_2` | MAP | 72,770 | 0.92 |
| `cost_digits/1_72.png_2` | MAP | 66,927 | 0.91 |
| `cost_digits/1_72.png_2` | UNKNOWN | 314,732 | 0.92 |
| `cost_digits/1_72.png_2` | UNKNOWN | 509,806 | 0.91 |
| `cost_digits/1_72.png_2` | MAP | 502,738 | 0.9 |
| `cost_digits/1_72.png_2` | BATTLE_PREP | 1184,308 | 0.91 |
| `cost_digits/1_72.png_2` | MAP | 896,550 | 0.85 |
| `cost_digits/1_72.png_2` | BATTLE_RUNNING | 544,282 | 0.9 |
| `cost_digits/1_72.png_2` | BATTLE_PREP | 1764,750 | 0.9 |
| `cost_digits/1_72.png_2` | BATTLE_RUNNING | 841,376 | 0.9 |
| `cost_digits/1_72.png_2` | DRIVER_SEAT | 42,794 | 0.9 |
| `cost_digits/1_72.png_2` | EGO_KEYWORD | 331,460 | 0.92 |
| `cost_digits/1_72.png_2` | EGO_KEYWORD | 30,466 | 0.92 |
| `cost_digits/1_72.png_2` | POPUP_GIFT_ACQUIRED | 770,10 | 0.95 |
| `cost_digits/1_72.png_2` | THEME_PACK | 1042,899 | 0.93 |
| `cost_digits/1_72.png_2` | THEME_PACK | 730,972 | 0.87 |
| `cost_digits/1_72.png_2` | THEME_PACK | 1167,729 | 0.89 |
| `cost_digits/1_72.png_2` | THEME_OBSERVE | 1883,883 | 0.93 |
| `cost_digits/1_72.png_2` | LOBBY | 18,819 | 0.92 |
| `cost_digits/1_72.png_2` | THEME_GIFT_CHOICE | 26,947 | 0.95 |
| `cost_digits/1_72.png_2` | POPUP_GIFT_ACQUIRED | 26,114 | 0.92 |
| `cost_digits/1_72.png_2` | MAP | 250,739 | 0.92 |
| `cost_digits/1_72.png_2` | MAP | 1115,795 | 0.92 |
| `cost_digits/1_72.png_2` | NODE_PANEL | 1331,595 | 0.86 |
| `cost_digits/1_72.png_2` | EVENT | 666,226 | 0.93 |
| `cost_digits/1_72.png_2` | POPUP_GIFT_ACQUIRED | 86,863 | 0.93 |
| `cost_digits/1_72.png_2` | MAP | 74,891 | 0.92 |
| `cost_digits/1_72.png_2` | NODE_PANEL | 1047,234 | 0.92 |
| `cost_digits/1_72.png_2` | BATTLE_PREP | 154,526 | 0.92 |
| `cost_digits/1_72.png_2` | UNKNOWN | 450,438 | 0.88 |
| `cost_digits/1_72.png_2` | EVENT | 1348,531 | 0.92 |
| `cost_digits/1_72.png_2` | UNKNOWN | 1681,725 | 0.93 |
| `cost_digits/1_72.png_2` | EVENT | 1662,710 | 0.95 |
| `cost_digits/1_72.png_2` | UNKNOWN | 170,958 | 0.92 |
| `cost_digits/1_72.png_2` | SHOP | 706,819 | 0.93 |
| `cost_digits/1_72.png_2` | SHOP | 1568,979 | 0.9 |
| `cost_digits/1_72.png_2` | SHOP | 1490,902 | 0.9 |
| `cost_digits/1_72.png_2` | UNKNOWN | 18,170 | 0.92 |
| `cost_digits/1_72.png_2` | UNKNOWN | 18,186 | 0.92 |
| `cost_digits/1_72.png_2` | UNKNOWN | 690,1035 | 0.93 |
| `cost_digits/1_72.png_2` | EVENT | 1282,699 | 0.91 |
| `cost_digits/1_72.png_2` | SHOP | 678,1035 | 0.92 |
| `cost_digits/1_72.png_2` | BATTLE_PREP | 1281,299 | 0.9 |
| `cost_digits/1_72.png_2` | BATTLE_PREP | 1399,246 | 0.92 |
| `cost_digits/1_72.png_2` | UNKNOWN | 847,667 | 0.91 |
| `cost_digits/1_72.png_2` | UNKNOWN | 891,675 | 0.91 |
| `cost_digits/1_72.png_2` | UNKNOWN | 1798,82 | 0.93 |
| `cost_digits/1_72.png_2` | MD_ENTRY | 700,764 | 0.92 |
| `cost_digits/1_72.png_2` | POPUP_MD_ENTER | 209,939 | 0.91 |
| `cost_digits/1_72.png_2` | LOADING | 1502,652 | 0.89 |
| `cost_digits/1_72.png_2` | MD_ENTRY | 258,367 | 0.89 |
| `cost_digits/1_72.png_2` | THEME_GIFT_CHOICE | 1510,319 | 0.88 |
| `cost_digits/1_72.png_2` | UNKNOWN | 1474,760 | 0.87 |
| `cost_digits/5_233334_0` | UNKNOWN | 786,324 | 0.85 |
| `cost_digits/5_69.png_2` | UNKNOWN | 785,324 | 0.86 |
| `cost_digits/7_000617_0` | MAP | 710,45 | 0.91 |
| `cost_digits/7_000617_0` | MD_ENTRY | 613,764 | 0.86 |
| `cost_digits/7_000617_0` | MAP | 884,56 | 0.92 |
| `cost_digits/7_000617_0` | BATTLE_PREP | 780,901 | 0.86 |
| `cost_digits/7_000617_0` | BATTLE_PREP | 194,290 | 0.86 |
| `cost_digits/7_000617_0` | BATTLE_PREP | 416,281 | 0.86 |
| `cost_digits/7_000617_0` | UNKNOWN | 1367,781 | 0.86 |
| `cost_digits/7_000617_0` | UNKNOWN | 1406,176 | 0.9 |
| `cost_digits/7_000617_0` | UNKNOWN | 1380,176 | 0.93 |
| `cost_digits/7_000617_0` | UNKNOWN | 1330,176 | 0.92 |
| `cost_digits/7_000617_0` | SHOP | 1277,196 | 0.91 |
| `cost_digits/7_000617_2` | MAP | 1687,54 | 0.92 |
| `cost_digits/7_000617_2` | MAP | 783,45 | 0.88 |
| `cost_digits/7_000617_2` | BATTLE_PREP | 176,292 | 0.86 |
| `cost_digits/7_000617_2` | MAP | 884,56 | 0.87 |
| `cost_digits/7_000617_2` | BATTLE_PREP | 426,250 | 0.85 |
| `cost_digits/7_000617_2` | NODE_PANEL | 468,417 | 0.92 |
| `cost_digits/7_000617_2` | MD_ENTRY | 612,762 | 0.87 |
| `cost_digits/7_000617_2` | UNKNOWN | 1406,176 | 0.93 |
| `cost_digits/7_000617_2` | UNKNOWN | 1452,176 | 0.93 |
| `cost_digits/7_21_clo_1` | MAP | 710,45 | 0.89 |
| `cost_digits/7_21_clo_1` | MAP | 884,56 | 0.9 |
| `cost_digits/7_21_clo_1` | BATTLE_PREP | 780,900 | 0.86 |
| `cost_digits/7_21_clo_1` | BATTLE_PREP | 194,290 | 0.87 |
| `cost_digits/7_21_clo_1` | BATTLE_PREP | 416,280 | 0.85 |
| `cost_digits/7_21_clo_1` | UNKNOWN | 303,771 | 0.92 |
| `cost_digits/7_21_clo_1` | UNKNOWN | 1407,175 | 0.89 |
| `cost_digits/7_21_clo_1` | UNKNOWN | 1380,176 | 0.9 |
| `cost_digits/7_21_clo_1` | UNKNOWN | 1330,176 | 0.89 |
| `cost_digits/7_21_clo_1` | SHOP | 1277,195 | 0.89 |
| `digits/panel_3_1273` | MAP | 785,52 | 0.85 |
| `digits/panel_3_1273` | BATTLE_PREP | 834,245 | 0.91 |
| `digits/panel_3_1273` | TEAM_SELECT | 1674,351 | 0.86 |
| `digits/panel_4_1030` | MAP | 968,41 | 0.89 |
| `digits/panel_4_1030` | MAP | 1151,41 | 0.88 |
| `digits/panel_4_1030` | MAP | 694,52 | 0.88 |
| `digits/panel_4_1030` | BATTLE_PREP | 1600,244 | 0.94 |
| `digits/panel_4_1030` | UNKNOWN | 242,768 | 0.85 |
| `digits/panel_4_1152` | MAP | 1060,41 | 0.88 |
| `digits/panel_4_1152` | MAP | 1151,41 | 0.89 |
| `digits/panel_4_1152` | MAP | 694,52 | 0.89 |
| `digits/panel_4_1152` | TEAM_SELECT | 1624,521 | 0.91 |
| `digits/panel_5_908` | MAP | 1242,41 | 0.85 |
| `digits/panel_5_908` | BATTLE_PREP | 529,896 | 0.91 |
| `digits/panel_5_908` | BATTLE_PREP | 772,897 | 0.99 |
| `digits/panel_6_665` | BATTLE_PREP | 1259,896 | 0.85 |
| `digits/panel_6_665` | UNKNOWN | 646,557 | 0.85 |
| `digits/panel_6_787` | MAP | 785,41 | 0.86 |
| `digits/panel_6_787` | BATTLE_PREP | 1137,896 | 0.97 |
| `digits/panel_6_787` | BATTLE_PREP | 530,897 | 0.99 |
| `digits/panel_6_787` | TEAM_SELECT | 1624,577 | 0.86 |
| `digits/panel_6_787` | UNKNOWN | 250,771 | 0.87 |
| `digits/panel_6_787` | UNKNOWN | 304,771 | 0.87 |
| `digits/panel_7_543` | BATTLE_PREP | 894,896 | 0.98 |
| `digits/panel_7_543` | TEAM_SELECT | 1712,767 | 0.85 |
| `digits/panel_7_543` | UNKNOWN | 304,768 | 0.86 |
| `digits/res_o_0_237` | POPUP_GIFT_ACQUIRED | 836,416 | 0.93 |
| `digits/res_o_0_237` | UNKNOWN | 1318,321 | 0.94 |
| `digits/res_o_0_237` | POPUP_GIFT_ACQUIRED | 1072,379 | 0.85 |
| `digits/res_o_0_237` | LOBBY | 560,986 | 0.85 |
| `digits/res_o_0_237` | THEME_GIFT_CHOICE | 1356,67 | 0.87 |
| `digits/res_o_0_237` | POPUP_GIFT_ACQUIRED | 1218,379 | 0.86 |
| `digits/res_o_0_237` | STAR_BLESSING | 434,238 | 0.85 |
| `digits/res_o_0_237` | UNKNOWN | 352,101 | 0.86 |
| `digits/res_o_0_237` | SHOP | 900,586 | 0.86 |
| `digits/res_o_0_237` | BATTLE_PREP | 1378,604 | 0.89 |
| `digits/res_o_0_237` | STAR_BLESSING | 1570,68 | 0.98 |
| `digits/res_o_0_237` | UNKNOWN | 230,583 | 0.87 |
| `digits/res_o_2_335` | BATTLE_PREP | 692,650 | 0.88 |
| `digits/res_o_2_335` | POPUP_STAR_CONFIRM | 1359,255 | 0.87 |
| `digits/res_o_2_335` | LOBBY | 548,986 | 0.86 |
| `digits/res_o_2_335` | STAR_BLESSING | 1234,70 | 0.86 |
| `digits/res_o_2_335` | STAR_BLESSING | 1526,68 | 0.87 |
| `digits/res_o_2_335` | STAR_BLESSING | 1256,72 | 0.91 |
| `digits/res_o_3_286` | POPUP_STAR_CONFIRM | 1526,67 | 0.85 |
| `digits/res_o_3_286` | STAR_BLESSING | 723,239 | 0.87 |
| `digits/res_o_3_286` | THEME_PACK | 1714,55 | 0.87 |
| `digits/res_o_4_481` | BATTLE_PREP | 1206,649 | 0.86 |
| `digits/res_o_4_481` | DRIVER_SEAT | 681,949 | 0.99 |
| `digits/res_o_4_481` | SHOP | 1322,239 | 0.97 |
| `digits/res_o_4_481` | POPUP_LOW_LEVEL | 1692,412 | 0.86 |
| `digits/res_o_4_481` | BATTLE_PREP | 1390,605 | 0.95 |
| `digits/res_o_4_481` | STAR_BLESSING | 1232,70 | 0.95 |
| `digits/res_o_4_481` | SHOP | 1168,694 | 0.87 |
| `digits/res_o_6_530` | SHOP | 1337,240 | 0.92 |
| `digits/res_o_6_530` | STAR_BLESSING | 1696,68 | 0.86 |
| `digits/res_o_6_530` | STAR_BLESSING | 1319,239 | 0.87 |
| `digits/res_t_1_384` | MAP | 1244,43 | 0.85 |
| `digits/res_t_1_384` | UNKNOWN | 1432,512 | 0.9 |
| `digits/res_t_1_384` | MAP | 1170,44 | 0.85 |
| `digits/res_t_1_384` | POPUP_GIFT_ACQUIRED | 1312,529 | 0.88 |
| `digits/res_t_1_384` | POPUP_GIFT_ACQUIRED | 898,604 | 0.86 |
| `digits/res_t_1_384` | POPUP_GIFT_ACQUIRED | 1148,604 | 0.88 |
| `digits/res_t_1_384` | POPUP_GIFT_ACQUIRED | 1322,418 | 0.89 |
| `digits/res_t_1_384` | POPUP_STAR_CONFIRM | 1706,67 | 0.9 |
| `digits/res_t_1_384` | THEME_PACK | 768,479 | 0.87 |
| `digits/res_t_1_384` | THEME_OBSERVE | 1458,439 | 0.88 |
| `digits/res_t_1_384` | LOBBY | 118,203 | 0.87 |
| `digits/res_t_1_384` | THEME_GIFT_CHOICE | 1346,69 | 0.92 |
| `digits/res_t_1_384` | POPUP_GIFT_ACQUIRED | 1074,418 | 0.92 |
| `digits/res_t_1_384` | DRIVER_SEAT | 562,987 | 0.94 |
| `digits/res_t_1_384` | MD_ENTRY | 18,776 | 0.91 |
| `digits/res_t_1_384` | EVENT | 958,196 | 0.89 |
| `digits/res_t_1_384` | UNKNOWN | 100,213 | 0.87 |
| `digits/res_t_1_384` | UNKNOWN | 302,775 | 0.89 |
| `digits/res_t_1_384` | SHOP | 352,428 | 0.9 |
| `digits/res_t_1_384` | SHOP | 817,872 | 0.88 |
| `digits/res_t_1_384` | UNKNOWN | 1408,573 | 0.91 |
| `digits/res_t_1_384` | EVENT | 1775,620 | 0.88 |
| `digits/res_t_1_384` | STAR_BLESSING | 1516,67 | 0.93 |
| `digits/res_t_1_384` | STAR_BLESSING | 1616,599 | 0.91 |
| `digits/res_t_1_384` | UNKNOWN | 1741,432 | 0.87 |
| `digits/res_t_1_384` | LOBBY | 130,203 | 0.87 |
| `digits/res_t_2_433` | MAP | 432,53 | 0.96 |
| `digits/res_t_2_433` | BATTLE_PREP | 1188,650 | 0.86 |
| `digits/res_t_2_433` | BATTLE_PREP | 1408,651 | 0.91 |
| `digits/res_t_2_433` | BATTLE_PREP | 1419,651 | 0.89 |
| `digits/res_t_2_433` | STAR_BLESSING | 1238,71 | 0.86 |
| `digits/res_t_2_433` | SHOP | 802,987 | 0.85 |
| `digits/res_t_2_433` | STAR_BLESSING | 1260,72 | 0.94 |
| `fuse/corner` | UNKNOWN | 1044,658 | 0.99 |
| `fuse/corner` | UNKNOWN | 1620,604 | 0.99 |
| `fuse/corner` | POPUP_GIFT_ACQUIRED | 1620,585 | 0.96 |
| `fuse/corner` | UNKNOWN | 1188,585 | 0.97 |
| `fuse/corner` | UNKNOWN | 1332,658 | 0.99 |
| `fuse/corner` | EGO_KEYWORD | 1268,650 | 0.86 |
| `fuse/corner` | THEME_OBSERVE | 350,534 | 0.93 |
| `fuse/corner` | UNKNOWN | 1466,328 | 0.96 |
| `fuse/corner` | UNKNOWN | 1333,383 | 0.95 |
| `fuse/corner` | UNKNOWN | 331,708 | 0.86 |
| `fuse/owned_header` | UNKNOWN | 955,527 | 0.95 |
| `map/map_marker` | MD_ENTRY | 888,372 | 0.88 |
| `map/node_event` | MAP | 1420,385 | 1.0 |
| `map/node_event` | MAP | 1038,385 | 0.88 |
| `mapz/battle_dark` | MAP | 952,432 | 0.89 |
| `mapz/battle_dark` | MAP | 1019,490 | 1.0 |
| `mapz/battle_dark_old` | MAP | 952,272 | 1.0 |
| `mapz/battle_dark_old` | MAP | 1402,330 | 0.87 |
| `mapz/q_dark_old` | MAP | 1336,427 | 1.0 |
| `mapz/q_dark_old` | MAP | 1211,325 | 0.85 |
| `mapz/train_face` | MAP | 651,476 | 0.96 |
| `shop/kw_burn` | MAP | 912,792 | 0.88 |
| `shop/kw_burn` | MAP | 104,672 | 0.93 |
| `shop/kw_burn` | UNKNOWN | 1162,842 | 0.9 |
| `shop/kw_burn` | UNKNOWN | 654,575 | 0.91 |
| `shop/kw_burn` | UNKNOWN | 1043,759 | 0.92 |
| `shop/kw_burn` | UNKNOWN | 635,759 | 0.91 |
| `shop/kw_burn` | MAP | 227,759 | 0.91 |
| `shop/kw_burn` | MAP | 1247,759 | 0.91 |
| `shop/kw_burn` | UNKNOWN | 431,759 | 0.91 |
| `shop/kw_burn` | MAP | 328,787 | 0.88 |
| `shop/kw_burn` | UNKNOWN | 733,896 | 0.91 |
| `shop/kw_burn` | MAP | 64,844 | 0.85 |
| `shop/kw_burn` | MAP | 1371,650 | 0.88 |
| `shop/kw_burn` | UNKNOWN | 839,994 | 0.86 |
| `shop/kw_burn` | UNKNOWN | 839,759 | 0.92 |
| `shop/kw_burn` | BATTLE_RUNNING | 58,50 | 0.94 |
| `shop/kw_burn` | BATTLE_PREP | 192,653 | 0.9 |
| `shop/kw_burn` | POPUP_GIFT_ACQUIRED | 1080,418 | 0.94 |
| `shop/kw_burn` | UNKNOWN | 1479,678 | 0.85 |
| `shop/kw_burn` | POPUP_GIFT_ACQUIRED | 1254,418 | 0.95 |
| `shop/kw_burn` | POPUP_GIFT_ACQUIRED | 990,642 | 0.95 |
| `shop/kw_burn` | POPUP_GIFT_ACQUIRED | 1095,381 | 0.94 |
| `shop/kw_burn` | POPUP_GIFT_ACQUIRED | 1130,568 | 0.95 |
| `shop/kw_burn` | BATTLE_RUNNING | 1484,381 | 0.92 |
| `shop/kw_burn` | DRIVER_SEAT | 154,695 | 0.86 |
| `shop/kw_burn` | TEAM_SELECT | 1036,626 | 0.85 |
| `shop/kw_burn` | THEME_PACK | 1214,815 | 0.85 |
| `shop/kw_burn` | THEME_OBSERVE | 1697,751 | 0.87 |
| `shop/kw_burn` | THEME_GIFT_CHOICE | 1092,509 | 0.9 |
| `shop/kw_burn` | POPUP_GIFT_ACQUIRED | 1102,417 | 0.88 |
| `shop/kw_burn` | MAP | 1865,711 | 0.88 |
| `shop/kw_burn` | MAP | 1777,857 | 0.87 |
| `shop/kw_burn` | NODE_PANEL | 502,850 | 0.91 |
| `shop/kw_burn` | EVENT | 1118,571 | 0.86 |
| `shop/kw_burn` | NODE_PANEL | 1343,772 | 0.91 |
| `shop/kw_burn` | TEAM_SELECT | 629,620 | 0.86 |
| `shop/kw_burn` | BATTLE_PREP | 1767,434 | 0.93 |
| `shop/kw_burn` | EVENT | 558,979 | 0.85 |
| `shop/kw_burn` | EVENT | 144,1007 | 0.86 |
| `shop/kw_burn` | UNKNOWN | 1836,424 | 0.87 |
| `shop/kw_burn` | EVENT | 1816,416 | 0.86 |
| `shop/kw_burn` | UNKNOWN | 394,220 | 0.92 |
| `shop/kw_burn` | UNKNOWN | 402,233 | 0.91 |
| `shop/kw_burn` | UNKNOWN | 1179,171 | 0.92 |
| `shop/kw_burn` | UNKNOWN | 1264,180 | 0.91 |
| `shop/kw_burn` | SHOP | 719,844 | 0.87 |
| `shop/kw_burn` | POPUP_GIFT_ACQUIRED | 896,530 | 0.89 |
| `shop/kw_burn` | UNKNOWN | 573,976 | 0.87 |
| `shop/kw_burn` | UNKNOWN | 1356,600 | 0.87 |
| `shop/kw_burn` | THEME_PACK | 88,354 | 0.85 |
| `shop/kw_burn` | LOADING | 146,171 | 0.9 |
| `shop/kw_burn` | THEME_PACK | 1658,768 | 0.86 |
| `shop/kw_burn` | THEME_PACK | 1875,43 | 0.87 |
| `shop/kw_vibration` | MAP | 305,360 | 0.87 |
| `shop/kw_vibration` | BATTLE_PREP | 167,881 | 0.85 |
| `shop/kw_vibration` | UNKNOWN | 1620,560 | 0.87 |
| `shop/kw_vibration` | UNKNOWN | 1476,678 | 0.87 |
| `shop/kw_vibration` | BATTLE_RUNNING | 758,183 | 0.86 |
| `shop/kw_vibration` | THEME_OBSERVE | 350,755 | 0.88 |
| `shop/kw_vibration` | THEME_GIFT_CHOICE | 934,338 | 0.86 |
| `shop/kw_vibration` | THEME_GIFT_CHOICE | 1330,338 | 0.85 |
| `shop/kw_vibration` | SHOP | 1073,456 | 0.93 |
| `team/list_header` | TEAM_SELECT | 150,320 | 0.95 |
| `theme/diff_hard` | MD_ENTRY | 1491,419 | 0.85 |
| `theme/floor_2` | THEME_PACK | 805,150 | 1.0 |
| `theme/floor_3` | THEME_PACK | 805,150 | 0.87 |
