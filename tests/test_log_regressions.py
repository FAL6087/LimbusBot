"""Offline replay of the December 19 failures. Never capture or send live input."""
import os
os.environ["LIMBUS_OFFLINE"] = "1"
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import cv2
import numpy as np

from bot import controls, diagnostics, events, fusion, fusion_ui, handlers, mapgraph, navigator, ocr, packs, shop, theme, profiles, runner, situation, watchdog
from bot.screen import Screen
from bot.states import State
from bot.imgio import imread_unicode
from tools import read_diagnostics


class LogRegression(unittest.TestCase):
    def setUp(self):
        profiles.use("normal")
        handlers.reset_session()
        self.addCleanup(handlers.reset_session)
        self.region = dict(left=-1920, top=0, width=1920, height=1080)
        self.s = Mock(scale=1.0, region=self.region)
        self.frame = np.zeros((1080, 1920, 3), np.uint8)
        self.s.grab.return_value = self.frame
        self.click = self.enterContext(patch.object(controls, "click_at"))
        self.enterContext(patch("time.sleep"))
        self.enterContext(patch.object(controls, "click", side_effect=AssertionError("live click")))
        self.enterContext(patch.object(controls, "scroll", side_effect=AssertionError("live scroll")))

    def test_shard_after_exhausted(self):
        # 16:55:48 IV 배지 누락, 이후 IV 소진 판정 및 하위 등급 재계획
        for kw in (None, "vibration", "burn"):
            bag = [fusion.Gift(i, t, kw if i == 0 else None)
                   for i, t in enumerate((4, 2, 2, 1, 1, 1))]
            for exhausted in ((), (4,), (4, 3)):
                for last in (True, False):
                    plan = fusion.next_plan(bag, [], {fusion.SHARD}, last, exhausted)
                    if plan:
                        self.assertNotIn(0, [g.slot for g in plan.parts])
        bad = fusion.Plan("burn", [fusion.Gift(0, 4, None)], "")
        item = fusion_ui.Item(-1, 1161, 440, 4, None, np.zeros((32, 32)))
        self.assertIsNone(fusion_ui.run_plan(self.s, bad, [item], []))
        self.click.assert_not_called()

    def test_same_view_recheck(self):
        bag = [fusion.Gift(i, t, None) for i, t in enumerate((3, 3, 2))]
        items = [fusion_ui.Item(-1, 1017+144*g.slot, 440, g.tier, None, self.frame) for g in bag]
        with patch.object(fusion_ui, "_goto", side_effect=[(1017,440), None]) as goto, \
                patch.object(fusion_ui, "_dismiss"), patch.object(fusion_ui, "clear_slots"):
            self.assertEqual(fusion_ui.run_plan(self.s, fusion.Plan("burn", bag, ""), items, []), fusion_ui.STALE_SLOT)
            self.assertEqual(goto.call_count, 2)
            self.click.assert_called_once()

    def test_pack_transition_waits_for_new_floor(self):
        """12월 24일: 팩을 고른 직후 12번 모두 이전 층 지도가 보였다. 새 층이 뜰 때까지 아무것도 누르지 않는다."""
        clock = self.enterContext(patch.object(navigator.time, "monotonic", return_value=100.2))
        read = self.enterContext(patch.object(theme, "ocr_floor", return_value=2))
        self.enterContext(patch.object(navigator, "wait_still", return_value=self.frame))
        run = self.enterContext(patch.object(theme, "run", theme.RunState(floor=4, arriving=3, arrived_at=100)))
        nav = navigator.Navigator()
        with patch.object(nav, "_scan") as scan:
            for at in (100.2, 101.6, 104.0, 107.5):
                clock.return_value = at
                nav.step(self.s)
            scan.assert_not_called()
            self.click.assert_not_called()
            self.assertEqual(theme.run.floor, 4)        # 이전 층 글자로 기록을 되돌리지 않는다
            read.return_value = 3
            nav.step(self.s)
            self.assertIsNone(theme.run.arriving)
            scan.assert_not_called()                    # 도착한 바퀴에는 화면이 멈추기만 기다린다
            with patch.object(ocr, "read", return_value=[]):
                nav.step(self.s)
            scan.assert_called_once()

    def test_arrival_does_not_wait_forever(self):
        self.enterContext(patch.object(navigator, "wait_still", return_value=self.frame))
        for seen, age, arrived in ((None, 3, False), (None, 4.5, True), (2, 9, False), (2, 10.5, True)):
            with patch.object(theme, "run", theme.RunState(floor=4, arriving=3, arrived_at=100)), \
                    patch.object(navigator.time, "monotonic", return_value=100 + age), \
                    patch.object(theme, "ocr_floor", return_value=seen):
                navigator.Navigator().step(self.s)
                self.assertEqual(theme.run.arriving is None, arrived, (seen, age))

    def test_adjacent_prefers_linked_cells(self):
        self.enterContext(patch.object(navigator, "wait_still", return_value=self.frame))
        self.enterContext(patch.object(navigator, "still_on_map", return_value=True))
        with patch.object(mapgraph, "find_train_out", return_value=(865, 518, 1)), \
                patch.object(mapgraph, "line_strength", side_effect=lambda fb, a, b, sc: 25 if b[1] < a[1] else 2):
            nav = navigator.Navigator()
            with patch.object(nav, "_click", return_value=True) as click:
                nav._adjacent(self.s)
            click.assert_called_once()
            self.assertEqual([round(v) for v in click.call_args.args[1:3]], [1056, 361])

    def _scan_dark_map(self, graphs, states=State.UNKNOWN, train=(300, 500, 1.0)):
        """층 글자가 안 읽히는 지도에서 경로 계산. (누른 횟수, 쓴 계산 횟수)"""
        nav = navigator.Navigator()
        self.addCleanup(mapgraph.reset_plan)
        with patch.object(navigator, "wait_still", return_value=self.frame), patch.object(navigator, "zoom_out"), \
                patch.object(navigator, "detect_state", return_value=states), \
                patch.object(situation, "infer", return_value=None), \
                patch.object(navigator, "find_train", return_value=train and (train, 1.0, (0, 0))), \
                patch.object(mapgraph, "find_train_in", return_value=None), \
                patch.object(mapgraph, "analyze", side_effect=graphs), \
                patch.object(nav, "_save"), patch.object(nav, "_click", return_value=True) as click:
            nav._scan(self.s, 2)
        return click.call_count, nav.scans

    def test_dark_map_needs_same_route_twice(self):
        def graph(y, kind="event"):
            return mapgraph.MapGraph([mapgraph.Node(200, 500, "train"), mapgraph.Node(390, y, kind)],
                                     [[0], [1]], [1], 1)
        self.assertEqual(self._scan_dark_map([graph(500, "unknown"), graph(502)]), (1, 1))
        # 화면이 바뀌는 중이라 경로가 매번 다르면 누르지 않는다
        self.assertEqual(self._scan_dark_map([graph(y) for y in (500, 620, 380, 500, 620, 380)]), (0, 0))
        # 다른 화면이거나 열차가 없으면 계산하지 않고, 계산 횟수도 쓰지 않는다
        self.assertEqual(self._scan_dark_map([], states=State.EVENT), (0, 0))
        self.assertEqual(self._scan_dark_map([], train=None), (0, 0))

    def test_reopen_fusion_only_from_shop(self):
        self.s.wait_for.side_effect = [False, True]
        self.s.find.side_effect = lambda name, *a, **kw: True if name=="shop/shop_title" else None
        with patch.object(shop, "close_popup"):
            self.assertTrue(fusion_ui.open_window(self.s))
        self.assertEqual(self.click.call_count, 2)

    def test_stale_slot_retry_is_bounded(self):
        bag = [fusion_ui.Item(1,1017,y,t,None,self.frame) for y,t in zip((390,528,666),(1,2,3))]
        with patch.object(fusion_ui, "is_open", side_effect=[True,True,False,True]), \
                patch.object(fusion_ui, "open_window", return_value=True) as reopen, \
                patch.object(fusion_ui, "select_keyword"), patch.object(shop,"run",shop.RunShop()), \
                patch.object(fusion_ui, "read_inventory", return_value=(bag,[])) as scan, \
                patch.object(fusion_ui, "run_plan", return_value=fusion_ui.STALE_SLOT):
            shop.fuse_all(self.s, last_floor=True)
            self.assertEqual(scan.call_count, 2)
            reopen.assert_called_once()

    def _read_after_fuse(self, reads, glow_until):
        """합성 직후 목록 읽기. reads(t) = 새 기프트의 배지, glow_until = 빛이 사라지는 시각 (확인 클릭 기준)."""
        clock = [0.0]

        def tick(sec):
            clock[0] += sec

        def visible(s, frame, view):
            tick(0.05)
            return [fusion_ui.Item(view, 1017, 440, 3, reads(clock[0]), self.frame[:32, :32, 0]),
                    fusion_ui.Item(view, 1161, 440, 3, "burn", self.frame[:32, :32, 0])]
        self.addCleanup(setattr, fusion_ui, "_fused_at", None)
        fusion_ui._fused_at = 0.0
        with patch.object(fusion_ui.time, "time", side_effect=lambda: clock[0]), \
                patch.object(fusion_ui.time, "sleep", side_effect=tick), \
                patch.object(fusion_ui, "_to_top"), patch.object(fusion_ui, "_calm_grab", return_value=self.frame), \
                patch.object(fusion_ui, "at_bottom", return_value=True), patch.object(fusion_ui, "_dismiss"), \
                patch.object(fusion_ui, "_glowing", side_effect=lambda f, it, sc: 0.3 < clock[0] < glow_until), \
                patch.object(fusion_ui, "_visible", side_effect=visible), \
                patch.object(fusion_ui.codes, "report") as report:
            owned, _ = fusion_ui.read_inventory(self.s)
        self.assertIsNone(fusion_ui._fused_at)
        return owned[0], clock[0], report

    def test_new_gift_glow_hides_burn_badge(self):
        # 16:49:55 합성 직후 빛이 배지를 가려 그을린 원반을 재료로 골랐다. 빛이 사라진 뒤의 판독을 써야 한다
        it, _, report = self._read_after_fuse(lambda t: "burn" if t < 0.3 or t > 3 else None, 3)
        self.assertEqual((it.kw, it.unsure), ("burn", False))
        report.assert_not_called()

    def test_failed_recipe_does_not_skip_glow_check(self):
        # 실패한 조합식은 목록에 남아 있다. 그것만 보고 빛 확인을 건너뛰면 새 화상 기프트를 재료로 고를 수 있다
        recipe = fusion_ui.Item(-1, 1017, 375, 3, None, self.frame, recipe=True)
        junk = fusion_ui.Item(-1, 1161, 578, 3, None, self.frame)
        self.addCleanup(setattr, fusion_ui, "_fused_at", None)
        fusion_ui._fused_at = 0.0
        for skip, checked in ((0, False), (1, True)):
            with patch.object(fusion_ui, "_visible", return_value=[recipe, junk]), \
                    patch.object(fusion_ui, "_glowing", return_value=False) as glow:
                fusion_ui._visible_after_fuse(self.s, self.frame, -1, skip)
            self.assertEqual(glow.called, checked, skip)

    def test_new_gift_glow_never_ends(self):
        it, spent, report = self._read_after_fuse(lambda t: None, 999)
        self.assertTrue(it.unsure)
        self.assertLess(spent, fusion_ui.GLOW_START + fusion_ui.GLOW_WAIT + 1)
        self.assertEqual(report.call_args.args[0], "FUS-103")
        # 확인하지 못한 칸은 계획에도, 누르기 직전 검사에서도 재료가 되지 않는다
        plan = fusion.Plan("burn", [fusion.Gift(0, 3, None)], "")
        with patch.object(fusion_ui, "_goto") as goto:
            self.assertIsNone(fusion_ui.run_plan(self.s, plan, [it], []))
            goto.assert_not_called()
        bag = [fusion_ui.Item(-1, 1017 + 144 * i, 440, 1, None, self.frame, unsure=i == 0) for i in range(4)]
        used = []
        with patch.object(fusion_ui, "is_open", return_value=True), patch.object(fusion_ui, "select_keyword"), \
                patch.object(shop, "run", shop.RunShop()), patch.object(theme, "run", theme.RunState()), \
                patch.object(fusion_ui, "read_inventory", return_value=(bag, [])), patch.object(
                fusion_ui, "run_plan", side_effect=lambda s, plan, *a: used.extend(g.slot for g in plan.parts)):
            shop.fuse_all(self.s, last_floor=True)
        self.assertEqual(sorted(used), [1, 2, 3])

    def test_new_junk_without_glow_is_fodder_quickly(self):
        it, spent, _ = self._read_after_fuse(lambda t: None, 0)
        self.assertEqual((it.kw, it.unsure), (None, False))
        self.assertLess(spent, 1.5)

    def test_glow_edge(self):
        it = fusion_ui.Item(-1, 1017, 440, 3, None, self.frame)
        for value, expected in ((50, False), (70, True), (114, True)):
            self.frame[382:390, 987:1062] = value
            self.assertEqual(fusion_ui._glowing(self.frame, it, 1.0), expected)

    def test_exhausted_tier_is_remembered_without_rescan(self):
        # 20:00~23:11 다 가진 등급을 합성하려다 취소할 때마다 목록을 다시 읽어 19번, 259초를 썼다
        bag = [fusion_ui.Item(i // 2, 1017 + 144 * i, 440, t, None, self.frame) for i, t in enumerate((3, 3, 2, 2, 2, 1))]
        tried = []

        def fuse(s, plan, items, recipes):
            tried.append(fusion.result_tier(plan.score))
            return fusion_ui.EXHAUSTED
        with patch.object(fusion_ui, "is_open", return_value=True), patch.object(fusion_ui, "select_keyword"), \
                patch.object(shop, "run", shop.RunShop()), \
                patch.object(theme, "run", theme.RunState(owned={fusion.SHARD})), \
                patch.object(fusion_ui, "read_inventory", return_value=(bag, [])) as scan, \
                patch.object(fusion_ui, "run_plan", side_effect=fuse):
            shop.fuse_all(self.s, last_floor=True)
            first = list(tried)
            self.assertEqual(scan.call_count, 1)
            self.assertEqual(len(first), len(set(first)))
            shop.fuse_all(self.s, last_floor=True)      # 다음 상점: 같은 등급을 다시 시도하지 않는다
            self.assertEqual(tried, first)
            theme.run.owned.clear()                     # 편린이 없으면 4등급은 다시 확인한다
            shop.fuse_all(self.s, last_floor=True)
            self.assertEqual(tried[len(first):], [4])

    def test_stale_reused_list_is_read_again(self):
        bag = [fusion_ui.Item(1, 1017 + 144 * i, 440, t, None, self.frame) for i, t in enumerate((3, 3, 2, 2, 2))]
        with patch.object(fusion_ui, "is_open", return_value=True), patch.object(fusion_ui, "select_keyword"), \
                patch.object(fusion_ui, "open_window") as reopen, patch.object(shop, "run", shop.RunShop()), \
                patch.object(theme, "run", theme.RunState(owned={fusion.SHARD})), \
                patch.object(fusion_ui, "read_inventory", return_value=(bag, [])) as scan, \
                patch.object(fusion_ui, "run_plan", side_effect=[fusion_ui.EXHAUSTED, fusion_ui.STALE_SLOT, None]):
            shop.fuse_all(self.s, last_floor=True)
        self.assertEqual(scan.call_count, 2)
        reopen.assert_not_called()

    def test_recipe_makes_tiers_available_again(self):
        recipe = [fusion_ui.Item(-1, 1017, 375, 4, None, self.frame, recipe=True)]
        run = shop.RunShop(exhausted={1, 3})
        with patch.object(fusion_ui, "is_open", return_value=True), patch.object(fusion_ui, "select_keyword"), \
                patch.object(shop, "run", run), patch.object(theme, "run", theme.RunState()), \
                patch.object(fusion_ui, "read_inventory", side_effect=[([], recipe), ([], [])]), \
                patch.object(fusion_ui, "run_plan", return_value="진혼"):
            shop.fuse_all(self.s)
        self.assertEqual(run.exhausted, set())

    def test_last_shop_buys_fodder_only_when_one_is_enough(self):
        def junk(*tiers):
            return [fusion.Gift(i, t, None) for i, t in enumerate(tiers)]
        self.assertEqual(fusion.completing_iv_tiers(junk(2)), set())          # 2판 5층: 3등급 2개가 필요한데 하나만 삼
        self.assertIn(3, fusion.completing_iv_tiers(junk(3, 2)))
        self.assertEqual(fusion.completing_iv_tiers(junk(3, 3, 2)), set())    # 이미 됨
        self.assertEqual(fusion.needed_iv_fodder_tiers(junk(2)), {3})         # 마지막 상점이 아니면 모아 둔다

    def test_similar_name_with_wrong_tier_is_not_shard(self):
        shard = (fusion.SHARD, "burn", 4)
        for text, tier, price, expected in (("불꽃의편련", 2, 198, ("", None, 2)), ("불꽃의편린", 2, 198, ("", None, 2)), ("불꽃의편련", 2, 379, shard),
                                            ("불꽃의편련", 2, None, (fusion.SHARD, "burn", 2)), ("불꽃의편련", 4, 379, shard)):
            with patch("bot.digits.read", return_value=price), patch.object(shop.gifticon, "tier", return_value=tier), patch.object(shop, "_sold", return_value=False), \
                    patch.object(shop.gifticon, "keyword", return_value=None), \
                    patch.object(shop.ocr, "read", return_value=[ocr.Line(text, 0, 0, 10, 10)]):
                it = shop.read_items(self.s, self.frame, range(1, 8))[0]
            self.assertEqual((it.name, it.kw, it.tier), expected)

    def test_shelf_is_read_again_after_each_purchase(self):
        # 2026-12-26 3층: 하나를 사자 자리가 바뀌어, 두 번째로 고른 '재에서 재로' 자리에서 다른 기프트를 샀다
        def gift(slot, name, tier, price):
            return shop.Item(slot, name, "burn", tier, 0, 0, price)
        shelf = [gift(0, "울화통", 2, 199), gift(1, "먼지에서 먼지로", 3, 231), gift(2, "재에서 재로", 1, 148)]
        money, clicked = [600], []

        def items(s, frame):
            for slot, it in enumerate(shelf):       # 산 것이 빠지고 앞으로 당겨진다
                it.slot = slot
            return [shop.Item(**vars(it)) for it in shelf]

        def buy(s, it, frame):
            self.assertEqual(shelf[it.slot].name, it.name)
            clicked.append(it.name)
            money[0] -= shelf.pop(it.slot).price
            return True
        with patch.object(shop, "_clean_frame", return_value=self.frame), patch.object(shop, "read_items", side_effect=items), \
                patch.object(shop, "cost", side_effect=lambda *a: money[0]), patch.object(shop, "_buy", side_effect=buy), \
                patch.object(theme, "run", theme.RunState()):
            shop.buy_priority(self.s, allow_shard=False)
        self.assertEqual(sorted(clicked), ["먼지에서 먼지로", "울화통", "재에서 재로"])

    def test_wrong_gift_is_recorded_by_popup_name(self):
        for paid, shown, expected, warned in ((231, 148, "먼지에서 먼지로", True), (148, 140, "재에서 재로", False)):
            it = shop.Item(2, "재에서 재로", "burn", 1, 0, 0, shown)
            with patch.object(shop, "cost", side_effect=[600, 600 - paid]), patch.object(shop, "_at"), \
                    patch.object(shop.gifticon, "shop_icon", return_value=None), \
                    patch.object(fusion_ui, "read_result_name", return_value="먼지에서 먼지로"), \
                    patch.object(shop, "run", shop.RunShop()), patch.object(theme, "run", theme.RunState()), \
                    patch.object(shop.codes, "report") as report:
                self.assertTrue(shop._buy(self.s, it, self.frame))
                self.assertEqual(theme.run.owned, {expected})
            self.assertEqual(report.called, warned)

    def test_map_with_covered_floor_text_is_known_by_the_train(self):
        self.enterContext(patch.object(theme, "ocr_floor", return_value=None))
        self.enterContext(patch.object(self.s, "has_template", return_value=True, create=True))
        for train, expected in (((900, 500, 0.79), State.MAP), (None, None)):
            with patch.object(mapgraph, "find_train_in", return_value=train):
                self.assertIs(situation.infer(self.s, self.frame, [("배경", 900, 300)]), expected)
                self.assertIsNone(situation.infer(self.s, self.frame, [("취소", 900, 700)]))

    # 2026-12-26 14:16 4층: 가진 기프트가 있어야 하는 선택지를 4분 동안 눌러 WCH-901로 멈춤
    LOCKED = "트라우마 방지장을 가진 수감자에게 억압 작업을 지시한다"
    OPEN = "억압 작업을 수감자에게 지시한다"

    def test_choice_needing_a_gift_is_avoided(self):
        self.addCleanup(theme.run.owned.clear)
        choices = [events.Choice(self.LOCKED, ["트라우마 방지장 보유 시 선택 가능", "선택 시, E.G.O 기프트 획득"]),
                   events.Choice(self.OPEN, ["판정 성공 시, 코스트 획득", "판정 실패 시, 체력 감소"])]
        theme.run.owned.clear()
        theme.run.owned.add("편광")
        self.assertEqual(events.decide(choices)[0].title, self.OPEN)
        theme.run.owned.add("트라우마 방지잠")          # 가진 이름이 조금 틀리게 기록돼도 가진 것으로 본다
        self.assertEqual(events.decide(choices)[0].title, self.LOCKED)
        theme.run.owned.clear()
        battle = events.Choice("싸운다", ["전투 시작"])
        self.assertEqual(events.decide([choices[0], battle])[0].title, self.LOCKED)

    def test_repeated_question_is_answered_with_the_stop_button(self):
        choices = [events.Choice("그렇다.", ["강화를 진행하는 버튼을 누른다."]),
                   events.Choice("아니다.", ["강화를 멈추는 버튼을 누른다."])]
        self.assertEqual(events.decide(choices)[0].title, "아니다.")

    def test_unexplained_offer_is_declined(self):
        offer, leave = events.Choice("제안을 수락한다."), events.Choice("만족하고 떠난다.")
        self.assertIs(events.decide([offer, leave])[0], leave)
        offer.hints.append("선택 시, 코스트 획득")            # 보상이 적혀 있으면 보상을 고른다
        self.assertIs(events.decide([offer, leave])[0], offer)

    def test_unread_recipe_result_is_known_from_the_ingredients(self):
        self.addCleanup(theme.run.owned.clear)
        parts = set(fusion.BURN_RECIPES["진혼"])
        self.assertEqual(fusion.only_completable_recipe(parts), "진혼")
        self.assertEqual(fusion.only_completable_recipe(parts | {"진혼"}), "")
        self.assertEqual(fusion.only_completable_recipe(parts | set(fusion.BURN_RECIPES["훔쳐온 불꽃"])), "")
        theme.run.owned.clear()
        theme.run.owned.update(parts)
        screen = Mock(scale=1.0, exists=Mock(return_value=False), wait_for=Mock(return_value=True))
        with patch.object(fusion_ui, "read_result_name", return_value=""), patch.object(fusion_ui, "_at"), \
                patch.object(fusion_ui.diagnostics, "evidence"), patch.object(fusion_ui.codes, "report") as report:
            self.assertEqual(fusion_ui._do_fuse(screen, recipe=True), "진혼")
            report.assert_not_called()
            self.assertEqual(fusion_ui._do_fuse(screen), "")       # 조합식이 아니면 추측하지 않는다

    def test_single_digit_cost_next_to_the_coin(self):
        from bot import digits
        four = next(t for ch, t in digits._load() if ch == "4")
        x1, y1, x2, y2 = shop.UPG_COST_BOX
        frame = np.zeros((1080, 1920, 3), np.uint8)
        glyph = cv2.resize(four, (20, 32)).clip(0, 255).astype(np.uint8)
        frame[y1 + 11:y1 + 43, x1 + 50:x1 + 70] = glyph[:, :, None]
        screen = Mock(scale=1.0, grab=Mock(return_value=frame))
        with patch.object(ocr, "read", return_value=[]):
            self.assertEqual(shop._upg_cost(screen), 4)
            frame[y1 + 4:y1 + 50, x1 - 30:x1 + 22] = 220          # 왼쪽에 걸린 동전
            self.assertIsNone(digits.read(frame, shop.UPG_COST_BOX, shapes_only=True))
            self.assertEqual(shop._upg_cost(screen), 4)
            frame[y1:y2, x1 - 30:x1 + 22] = 0
            frame[y1 + 9:y1 + 44, x1 - 30:x1 + 7] = 220           # 두 자리면 조금만 걸린다 (2026-12-26 19:40 '90')
            self.assertIsNone(digits.read(frame, shop.UPG_COST_BOX, shapes_only=True))
            self.assertEqual(shop._upg_cost(screen), 4)
            frame[y1:y2, x1 - 30:x1 + 22] = 0
            frame[y1 + 9:y1 + 44, x1:x1 + 4] = 220                # 폭 4는 잘린 숫자일 수 있어 빼지 않는다
            self.assertIsNone(shop._upg_cost(screen))

    def test_choice_needing_a_gift_count_is_avoided(self):
        locked = events.Choice("상층에서 내려왔다고 말하며, E.G.O 기프트를 보여준다",
                               ["테마팩 전용 E.G.O 기프트 5종 이상 있을 시 선택 가능", "선택 시, E.G.O 기프트 획득"])
        other = events.Choice("조용히 지나간다")
        self.assertIs(events.decide([locked, other])[0], other)
        reward = events.Choice("받는다", ["기프트 5종 이상 획득 가능"])
        self.assertIs(events.decide([reward, other])[0], reward)

    def test_choice_without_response_is_dropped(self):
        choices = [events.Choice("문을 연다", ["코스트 획득"]), events.Choice("지나간다"), events.Choice("덤빈다", ["전투"])]
        self.addCleanup(setattr, events, "_panel", events._Panel())
        events._panel = events._Panel()
        now = 100.0
        with patch.object(events.time, "monotonic", side_effect=lambda: now):
            picked = []
            for _ in range(7):
                chosen = events.decide(choices, events._unresponsive(choices))[0]
                events._remember(choices, chosen)
                picked.append(chosen.title)
                now += 8
            # 세 번씩 눌러도 그대로면 다음 것으로 넘어가고, 다 안 되면 처음부터. 전투는 끝까지 고르지 않는다.
            self.assertEqual(picked, ["문을 연다"] * 3 + ["지나간다"] * 3 + ["문을 연다"])
            other = [events.Choice("문을 연다", ["코스트 획득"]), events.Choice("돌아간다")]
            self.assertEqual(events._unresponsive(other), [])
            now += events.SAME_PANEL_WITHIN + 1
            self.assertEqual(events._unresponsive(choices), [])

    def test_unknown_fusion_result_keeps_a_photo(self):
        for raw, expected in (("죽복이있딭", [("FUS-104", True)]), ("불및꽃", [])):
            screen = Mock(scale=1.0, exists=Mock(return_value=False), wait_for=Mock(return_value=True))
            with patch.object(fusion_ui, "read_result_name", return_value=raw), patch.object(fusion_ui, "_at"), \
                    patch.object(fusion_ui.diagnostics, "evidence"), patch.object(fusion_ui.codes, "report") as report:
                name = fusion_ui._do_fuse(screen)
            self.assertEqual(name, "불빛꽃" if not expected else raw)
            self.assertEqual([(c.args[0], c.kwargs.get("photo")) for c in report.call_args_list], expected)

    def test_misread_flame_flower_name(self):
        for text in ("-圈I꼬", "- 월I꼬", "불및꽃", "물및꽃", "불빛꽃"):
            self.assertEqual(fusion.canonical_burn_name(text), "불빛꽃")
        self.assertIsNone(fusion.canonical_burn_name("I꼬"))

    def test_price_cap_covers_misread_eight(self):
        def cap(tier, price):
            return shop.Item(0, "", None, tier, 0, 0, price).price_cap
        self.assertEqual([cap(1, 140), cap(2, 199), cap(2, 200), cap(3, 256), cap(4, 379), cap(3, None)],
                         [148, 199, 216, 256, 379, 271])

    def _visit(self, floor, money, shelves, junk, owned=(), shard_after=None):
        """상점 한 번을 흉내 낸다. shelves = 새로고침마다의 진열. (산 것, 유료 새로고침 수, 남은 코스트)"""
        state = dict(money=money, page=0, paid=0)
        bought = []
        run = shop.RunShop(last_junk_tiers=list(junk))
        stage = theme.RunState(floor=floor + 1, owned=set(owned))

        def buy(s, it, frame):
            if state["money"] < it.price:
                return False
            state["money"] -= it.price
            shelves[state["page"]].remove(it)
            stage.owned.add(it.name)
            bought.append(it.name)
            return True

        def refresh(s):
            state["money"] -= (105, 120)[state["paid"]]
            state["paid"] += 1
            state["page"] = min(state["page"] + 1, len(shelves) - 1)
            return True

        def price(s, box):
            return 1 if box == shop.REFRESH_PRICE_BOX else (105, 120, 135)[state["paid"]]
        with patch.object(shop, "run", run), patch.object(theme, "run", stage), patch.object(shop, "close_popup"), \
                patch.object(shop, "_clean_frame", return_value=self.frame), patch.object(controls, "park"), \
                patch.object(shop, "cost", side_effect=lambda *a: state["money"]), patch.object(shop, "_price", side_effect=price), \
                patch.object(shop, "read_items", side_effect=lambda *a: list(shelves[state["page"]])), \
                patch.object(shop, "_buy", side_effect=buy), patch.object(shop, "keyword_refresh_burn", side_effect=refresh), \
                patch.object(shop, "fuse_all"), patch.object(shop, "upgrade_burn"):
            shop.on_shop(self.s, leave=False)
        return bought, state["paid"], state["money"]

    def test_shard_upgrade_cost_is_kept(self):
        def gift(name, tier, price, kw=None):
            return shop.Item(0, name, kw, tier, 0, 0, price)
        # 6판 4층: 663으로 들어와 새로고침 225를 먼저 쓰고 재료를 사 195만 남았다. 재료부터 사면 300이 남는다
        bought, paid, left = self._visit(4, 663, [[gift("재료", 3, 256)]], (3, 2))
        self.assertEqual((bought, paid, left), (["재료"], 0, 407))
        # 편린이 있으면 300이 남을 때만 화상을 산다
        burn = lambda: [[gift("울화통", 2, 199, "burn")]]
        self.assertEqual(self._visit(4, 520, burn(), (), {fusion.SHARD})[0], ["울화통"])
        self.assertEqual(self._visit(4, 490, burn(), (), {fusion.SHARD})[0], [])
        # 3층까지와, 편린을 얻을 길이 없는 마지막 상점에서는 남기지 않는다
        self.assertEqual(self._visit(3, 490, burn(), (), {fusion.SHARD})[0], ["울화통"])
        self.assertEqual(self._visit(5, 490, burn(), (1,))[0], ["울화통"])
        self.assertEqual(self._visit(5, 250, burn(), (), {fusion.SHARD})[0], ["울화통"])     # 어차피 강화할 수 없음
        # 진짜 편린이 진열되면 재료나 남길 돈보다 먼저 산다 (13:32 실행 2판 5층)
        real = [[gift("재료", 3, 250), gift("울화통", 2, 199, "burn"), gift(fusion.SHARD, 4, 379, "burn")]]
        self.assertEqual(self._visit(5, 783, real, (3, 2)), ([fusion.SHARD], 0, 404))
        # 마지막 상점에서 재료가 끝내 안 나오면 남긴 돈으로 화상을 산다
        self.assertEqual(self._visit(5, 640, burn(), (3, 2))[0], ["울화통"])
        # 3판 4층: 새로고침과 구매를 하고도 300 이상 남긴다 / 4판 4층: 두 번째 새로고침을 하지 않고 재료 값을 남긴다
        goods = [[], [gift("울화통", 2, 199, "burn"), gift("솥", 2, 208, "burn"), gift("재료", 2, 198)], []]
        self.assertEqual(self._visit(4, 1083, goods, (3, 3)), (["재료", "울화통", "솥"], 1, 373))
        self.assertEqual(self._visit(4, 755, [[], [gift("재료", 3, 250)], []], (3, 2)), (["재료"], 1, 400))

    def test_victory_button_is_read_again(self):
        # 3·4판 마지막 승리 화면: '승리'는 읽혔지만 '확인' 버튼이 빠져 5~7초 늦었다
        def read(frame, box=None, **kw):
            return [ocr.Line("전투 승리", 1600, 200, 10, 10)] if box is None else [ocr.Line("확인", 1690, 860, 10, 10)]
        with patch.object(ocr, "read", side_effect=read):
            lines = situation.read_lines(self.s, self.frame)
        self.assertEqual(situation.safe_button(lines)[0], "확인")
        self.assertEqual(situation.infer(self.s, self.frame, lines), State.POPUP_CONFIRM)

    def test_victory_screen_with_one_word_hidden(self):
        ok = ("확인", 1690, 840)
        for words, expected in (([("우수사원", 300, 150)], State.POPUP_CONFIRM), ([("승리", 1600, 200)], State.POPUP_CONFIRM),
                                ([("승리", 700, 600)], None)):
            with patch.object(theme, "ocr_floor", return_value=None):
                got = situation.infer(self.s, self.frame, words + [ok])
            self.assertEqual(got == State.POPUP_CONFIRM, expected is not None, words)

    def test_flicker_keeps_deadline(self):
        guard = runner.watchdog.Watchdog(0)
        for now in range(0, 90, 5):                     # 지도와 미인식을 오가도 지도 단계 시간은 이어진다
            guard.observe(State.MAP if now % 10 == 0 else State.UNKNOWN, now)
            self.assertIsNone(guard.check(now))
        guard.observe(State.MAP, 91)
        self.assertEqual(guard.check(91).code, "WCH-201")
        guard.observe(State.SHOP, 92)
        self.assertEqual(guard.steps, 0)

    def test_modal_before_toggle(self):
        prompt = ocr.Line("선택할 기회가 남아있습니다 선택하지 않고 넘어", 0, 0, 10, 10)
        with patch.object(ocr, "read", return_value=[prompt]):
            handlers.on_ego_keyword(self.s)
        self.assertEqual(self.click.call_args.args[1:3], (803, 700))

    def test_saved_fifth_floor_top_edge(self):
        paths = list(Path("debug/sessions").glob("20261223_*/map_stall.png"))
        if not paths:
            self.skipTest("local fifth-floor capture not present")
        self.enterContext(patch.object(Screen, "_find_window", return_value=self.region))
        self.enterContext(patch.object(Screen, "_load_locs"))
        self.enterContext(patch("bot.screen.mss.mss"))
        screen = Screen()
        frame = imread_unicode(paths[0])
        with patch.object(mapgraph, "plan", mapgraph.Plan([(190, -160)], ["shop"])):
            self.assertEqual(mapgraph.predict_next(screen, frame), (1085, 108.5, 2))
            with patch.object(mapgraph, "line_strength", return_value=0):
                self.assertIsNone(mapgraph.predict_next(screen, frame))
        screen.grab = Mock(return_value=frame)
        with patch.object(screen, "wait_for", return_value=True), patch.object(controls, "cursor", return_value=(0, 0)):
            navigator.Navigator()._adjacent(screen)
            self.assertEqual([round(v) for v in self.click.call_args.args[1:3]], [1088, 108])

    def test_adjacent_stops_when_train_moves(self):
        self.enterContext(patch.object(navigator, "wait_still", return_value=self.frame))
        self.enterContext(patch.object(navigator, "still_on_map", return_value=True))
        nav = navigator.Navigator()
        with patch.object(mapgraph, "find_train_out", side_effect=[(600, 400, 1), (645, 400, 1)]), \
                patch.object(mapgraph, "line_strength", return_value=30), \
                patch.object(nav, "_click", return_value=False) as click:
            nav._adjacent(self.s)
            click.assert_called_once()
            self.assertTrue(nav.suspect)

    def test_late_panel_counts_as_reaction(self):
        self.s.wait_for.return_value = False
        nav = navigator.Navigator()
        nav.suspect = False
        with patch.object(controls, "cursor", return_value=(0, 0)), \
                patch.object(navigator, "detect_state", return_value=State.MAP), \
                patch.object(navigator, "enter_button", return_value=True):
            self.assertTrue(nav._click(self.s, 1085, 108, 2))
            self.click.assert_called_once()
            self.assertTrue(nav.suspect)                # 다음 바퀴에 글자 위치로 입장한다

    def test_map_ocr_panel_still_open(self):
        line = ocr.Line("입장", 1660, 806, 40, 16)
        plan = mapgraph.Plan([(190, 0)], ["shop"])
        handlers.nav.reset()
        with patch.object(mapgraph, "plan", plan), patch.object(ocr, "read", return_value=[line]):
            handlers.on_map(self.s)
            handlers.nav.commit()
            self.assertEqual(plan.step, 0)
            self.assertEqual(self.click.call_args.args[1:3], handlers.NODE_ENTER[:2])

    def test_plan_survives_entry_flicker(self):
        """12월 24일 13:34:35: 입장 직후 지도가 잠깐 다시 보여 6칸 경로를 버렸다."""
        plan = mapgraph.Plan([(190, 0)] * 6, ["battle"] * 6, 1)
        nav = navigator.Navigator()
        clock = self.enterContext(patch.object(navigator.time, "monotonic", return_value=50))
        with patch.object(mapgraph, "plan", plan), patch.object(navigator, "wait_gone", return_value=True), \
                patch.object(ocr, "read", return_value=[]):
            nav.enter(self.s)
            clicks = self.click.call_count
            for at in (50.2, 51, 53.5):
                clock.return_value = at
                nav.step(self.s)
            self.assertIs(mapgraph.plan, plan)
            self.assertEqual((plan.step, self.click.call_count), (1, clicks))
            nav.commit()
            nav.commit()
            self.assertEqual(plan.step, 2)              # 한 번 입장하면 한 칸만 전진

    def test_moving_train_is_not_clicked(self):
        plan = mapgraph.Plan([(190, 0)] * 3, ["battle"] * 3, 1)
        nav = navigator.Navigator()
        still = Mock(return_value=self.frame)
        self.enterContext(patch.object(navigator, "wait_still", still))
        self.enterContext(patch.object(navigator, "still_on_map", return_value=True))
        with patch.object(mapgraph, "plan", plan), patch.object(nav, "_click", return_value=True) as click, patch.object(
                mapgraph, "predict_next", side_effect=[(900, 428, 2), (960, 428, 2), (1085, 428, 2)]):
            nav._follow(self.s, self.frame)
            still.assert_called_once()
            self.assertEqual(click.call_args.args[1:], (1085, 428, 2))

    def _follow_with(self, spots, on_map=True, reacts=None):
        """멈춘 화면에서 다음 칸이 spots 순서로 보일 때 _follow가 누른 곳과 남긴 코드."""
        nav = navigator.Navigator()
        plan = mapgraph.Plan([(190, 0)] * 3, ["battle"] * 3, 1)
        with patch.object(navigator, "wait_still", return_value=self.frame), \
                patch.object(navigator, "still_on_map", **(dict(return_value=True) if on_map is True else dict(side_effect=on_map))), \
                patch.object(mapgraph, "plan", plan), patch.object(navigator.codes, "report") as report, \
                patch.object(nav, "_click", side_effect=reacts or [True] * 3) as click, \
                patch.object(mapgraph, "explain_next", return_value=""), \
                patch.object(mapgraph, "predict_next", side_effect=spots):
            nav._follow(self.s, self.frame)
            kept = mapgraph.plan is plan
        return [c.args[1:] for c in click.call_args_list], [c.args[0] for c in report.call_args_list], kept

    def test_late_train_is_waited_for(self):
        spot = (1085, 428, 2)
        self.assertEqual(self._follow_with([None, None, None, spot, spot]), ([spot], [], True))
        # 늦게 보인 자리가 움직이면 멈출 때까지 누르지 않는다
        self.assertEqual(self._follow_with([None, None, (900, 428, 2), (960, 428, 2), spot, spot]), ([spot], [], True))
        # 끝까지 안 보이면 전처럼 경고하고 다시 계산한다
        clicks, codes_, kept = self._follow_with([None] * (2 + navigator.FOLLOW_RETRIES))
        self.assertEqual((clicks, codes_, kept), ([], ["MAP-202"], False))
        # 기다리는 사이 지도를 벗어나면 계획을 그대로 둔다
        self.assertEqual(self._follow_with([None, None], on_map=[True, False]), ([], [], True))

    def test_top_row_node_measured_a_little_high(self):
        """2026-12-26 18:20: 간격이 몇 픽셀 어긋나 한 줄 위 칸(약 108)이 한계 100을 벗어났다."""
        blank = np.zeros((1080, 1920), np.uint8)
        train = (900.0, 420.0, 0.98)
        ox, oy = mapgraph.TRAIN_TO_NODE_IN
        row = lambda y: (y - train[1] - oy) / mapgraph.ZOOM_IN_FACTOR
        with patch.object(mapgraph, "find_train_in", return_value=train), patch.object(mapgraph, "_bright", return_value=blank), \
                patch.object(mapgraph, "line_strength", return_value=188.5) as line:
            for y, seen in ((108, True), (95, True), (86, True), (80, False)):
                with patch.object(mapgraph, "plan", mapgraph.Plan([(190, row(y))], ["event"])):
                    spot = mapgraph.predict_next(self.s, blank)
                    self.assertEqual(spot is not None, seen, y)
                    self.assertIn(f", {y})", mapgraph.explain_next(self.s, blank))
            line.return_value = 0
            with patch.object(mapgraph, "plan", mapgraph.Plan([(190, row(108))], ["event"])):
                self.assertIsNone(mapgraph.predict_next(self.s, blank))
        with patch.object(self.s, "wait_for", return_value=True, create=True), patch.object(controls, "cursor", return_value=(0, 0)):
            navigator.Navigator()._click(self.s, 1085, 88, 2)
        self.assertEqual(self.click.call_args.args[1:3], (1085, mapgraph.TOP_CLICK))

    def test_map_that_moved_after_the_click_is_clicked_again(self):
        old, new = (1089, 758, 2), (1089, 120, 2)
        self.assertEqual(self._follow_with([old, old, new], reacts=[False, True]), ([old, new], [], True))
        # 자리가 그대로거나 새 자리도 반응이 없으면 전처럼 다시 계산한다
        self.assertEqual(self._follow_with([old, old, old], reacts=[False]), ([old], ["MAP-202"], False))
        self.assertEqual(self._follow_with([old, old, new], reacts=[False, False]), ([old, new], ["MAP-202"], False))
        self.assertEqual(self._follow_with([old, old], on_map=[False], reacts=[False]), ([old], [], True))

    def test_failed_entry_keeps_step(self):
        plan = mapgraph.Plan([(190, 0)] * 3, ["battle"] * 3, 1)
        nav = navigator.Navigator()
        nav.pending, nav.pending_at = True, 10
        theme.run.floor = 2
        self.addCleanup(setattr, theme.run, "floor", None)
        nav.floor_checked = 14.5
        with patch.object(mapgraph, "plan", plan), patch.object(navigator.time, "monotonic", return_value=14.5), \
                patch.object(ocr, "read", return_value=[]), patch.object(mapgraph, "predict_next", return_value=(1, 2, 2)), \
                patch.object(nav, "_click", return_value=True) as click:
            nav.step(self.s)
            self.assertFalse(nav.pending)
            self.assertEqual(plan.step, 1)
            click.assert_called_once()

    def test_recovery_never_opens_menu_on_map_or_battle(self):
        for state in (State.MAP, State.NODE_PANEL, State.BATTLE_PREP, State.BATTLE_RUNNING, State.LOADING):
            r = runner.Runner.__new__(runner.Runner)
            r.reset_state()
            r.screen, r._state = self.s, state
            r.watchdog.observe(state, 0)
            with patch.object(situation, "read_lines", return_value=[]), patch.object(controls, "press") as press:
                for now in (400, 431, 462):
                    self.assertFalse(r._recover(r.watchdog.check(now)))
                press.assert_not_called()
                self.assertNotIn("ESC", r.watchdog.plan(2))

    def test_menu_opened_by_recovery_is_closed(self):
        def line(text, x, y):
            return ocr.Line(text, x - 40, y - 10, 80, 20)
        menu = [line("던전 진행도", 960, 320), line("진행 현황", 700, 400), line("포기", 760, 653), line("계속", 960, 653)]
        for lines, clicks in ((menu, 1), (menu[:3], 0), ([line("억압 작업", 1200, 400)], 0)):
            r = runner.Runner.__new__(runner.Runner)
            r.reset_state()
            r.screen, r._state = self.s, State.EVENT
            self.click.reset_mock()
            with patch.object(situation, "read_lines", return_value=[]), patch.object(controls, "press") as press, \
                    patch.object(ocr, "read", return_value=lines), patch.object(runner.time, "sleep"):
                self.assertTrue(r._recover(watchdog.Alarm("WCH-201", "이벤트", 215, 2)))
                press.assert_called_once_with("esc")
            self.assertEqual(self.click.call_count, clicks)
            if clicks:
                self.assertEqual(self.click.call_args.args[1:3], (960, 653))

    def test_saved_frames(self):
        folder = Path("debug/sessions")
        paths = sorted(folder.glob("20261219_*/screens/*.png"))
        if not paths:
            self.skipTest("local captures not present")
        self.enterContext(patch.object(Screen, "_find_window", return_value=self.region))
        self.enterContext(patch.object(Screen, "_load_locs"))
        self.enterContext(patch.object(Screen, "_save_locs"))
        self.enterContext(patch("bot.screen.mss.mss"))
        self.enterContext(patch.object(Screen, "grab", side_effect=AssertionError("live grab")))
        s = Screen()
        s.wait_for = Mock()
        s.save_debug = Mock()
        for p in paths:
            if not any(tag in p.name for tag in ("stuck_TEAM_SELECT", "generic_확인", "ocr_THEME_GIFT_CHOICE", "ocr_RUN_COMPLETE")):
                continue
            with self.subTest(p=p.name):
                frame = imread_unicode(p)
                s.grab = Mock(return_value=frame)
                handlers.reset_session()
                self.click.reset_mock()
                if "TEAM_SELECT" in p.name:
                    self.assertTrue(handlers.lobby_navigation(s, frame))
                elif "generic" in p.name:
                    self.assertEqual(situation.infer(s, frame), State.POPUP_CONFIRM)
                else:
                    if "GIFT" in p.name:
                        handlers.on_theme_gift_choice(s)
                        expected = handlers.GIFT_SELECT
                    else:
                        handlers.on_run_complete(s)
                        stamp = p.name.split("_")[1]
                        expected = (handlers.RUN_CLAIM if stamp == "111314" else
                                    handlers.END_REWARD_CONFIRM if stamp in
                                    {"111322", "111329", "111337", "111345", "111354"}
                                    else handlers.END_REWARD_CLAIM)
                    self.click.assert_called_once()
                    self.assertEqual(self.click.call_args.args[1:3], expected[:2])
        for p in Path("debug").glob("run*/06_TEAM_SELECT.png"):
            self.assertFalse(handlers.lobby_navigation(s, imread_unicode(p)))

    def test_offline_cache_isolation(self):
        screen = Screen.__new__(Screen)
        screen.region, screen._locs = self.region, {}
        with patch.dict(os.environ, LIMBUS_OFFLINE="1"), patch.object(Path, "write_text") as write:
            screen._save_locs()
            write.assert_not_called()

    def test_legacy_double_hole(self):
        from bot import hole_battle
        root = Path("debug")
        files = [root / f"live_double_hole_{tag}.png" for tag in
                 ("team", "first_ego", "start_gift", "observe_both", "first_prep", "turn_not_started")]
        if not all(p.exists() for p in files):
            self.skipTest("local double-hole captures not present")
        profiles.use("double_hole")
        self.addCleanup(profiles.use, "normal")
        self.enterContext(patch.object(Screen, "_find_window", return_value=self.region))
        self.enterContext(patch.object(Screen, "_load_locs"))
        self.enterContext(patch("bot.screen.mss.mss"))
        self.enterContext(patch.object(Screen, "grab", side_effect=AssertionError("live grab")))
        s = Screen()
        team, ego, gift, observed, ready, waiting = map(imread_unicode, files)
        self.assertTrue(handlers.team_ok(s, team))
        self.assertFalse(handlers.lobby_navigation(s, team))
        self.assertIsNotNone(hole_battle._named_ego(s, ego, "파우스트"))
        self.assertTrue(hole_battle._start_ready(s, ready))
        self.assertFalse(hole_battle._start_ready(s, waiting))
        s.grab, s.wait_for = Mock(return_value=gift), Mock(return_value=False)
        with patch.object(controls, "hover"):
            handlers.on_ego_keyword(s)
        self.click.assert_called_once()
        self.assertAlmostEqual(self.click.call_args.args[2], 706, delta=10)
        self.click.reset_mock()
        handlers._on_observe_grid(s, observed, profiles.current().observe_gifts)
        self.assertEqual(self.click.call_args.args[1:3], (1650, 862))

    def test_title_guard(self):
        for title, expected in [("화상·진동 #1", True), ("화상·진동 #12", False), ("진동 침잠", False)]:
            with patch.object(ocr, "read", return_value=[ocr.Line(title, 0, 0, 50, 30)]):
                self.assertEqual(handlers.team_ok(self.s, self.frame), expected)

    def test_team_row_clicked_by_name(self):
        # 2026-12-25 13:28: 첫 칸이 y=470인데 고정 간격으로 y=500을 눌러 둘째 칸이 선택됨
        def line(text, y):
            return ocr.Line(text, 140, y - 10, 110, 20)
        rows = [line("「화상찐동#1", 470), line("거울 던전", 521), line("타격·질투·화상·출", 792)]
        for listed, y in ((rows, 470), ([line("화상·진동 #12", 470), line("화상·진동 #1", 521)], 521),
                          ([line("화상·진동 #2", 470)], 500)):
            self.click.reset_mock()
            with patch.object(ocr, "read", return_value=listed), patch.object(handlers, "team_ok", return_value=True), \
                    patch.object(controls, "hover"), patch.object(controls, "scroll"), \
                    patch.object(controls, "to_screen", return_value=(0, 0)):
                self.s.find.return_value = None
                self.assertTrue(handlers.select_team(self.s))
            self.assertEqual(self.click.call_args.args[2], y)

    def test_resume_popup(self):
        popup = [("던전진행도", 960, 352), ("탐사재개", 960, 598), ("탐사중단", 960, 668), ("취소", 960, 739),
                 ("시지프의거울", 1010, 204), ("평행중첩모드OFF", 1580, 517)]
        self.assertEqual(situation.infer(self.s, self.frame, popup), State.POPUP_CONFIRM)
        self.assertEqual(situation.safe_button(popup), ("탐사재개", 960, 598))
        # 재개를 정확히 못 읽으면 중단은 절대 누르지 않고 취소로 빠져나온다
        unread = [p for p in popup if p[0] != "탐사재개"]
        self.assertEqual(situation.safe_button(unread)[0], "취소")
        # 지도 위 진행도 창(진행 현황/포기/계속)은 대상이 아니다
        self.assertIsNone(situation.resume_button(
            [("던전진행도", 960, 352), ("진행현황", 960, 420), ("탐사포기", 860, 690), ("계속", 960, 690)]))

    def test_resume_popup_captures(self):
        paths = sorted(Path("debug/sessions").glob("20261225_132629_*/screens/*generic_취소.png"))
        team = sorted(Path("debug/sessions").glob("20261225_132827_*/screens/*_error.png"))
        if not paths or not team:
            self.skipTest("local captures not present")
        for p in paths:
            lines = situation.read_lines(self.s, imread_unicode(p))
            self.assertEqual(situation.safe_button(lines)[0], "탐사재개", p.name)
            self.assertEqual(situation.infer(self.s, self.frame, lines), State.POPUP_CONFIRM)
        self.assertAlmostEqual(handlers._team_row(self.s, imread_unicode(team[0]))[1], 470, delta=5)

    def _upgrade(self, *, pp, pay, notice="", after=None, budget=291, opened=True):
        """확인 창을 그려 넣고 _upgrade_pp 를 실제로 돌린다. (결과, 누른 버튼들)"""
        self.frame[:] = 20
        for box, lit in ((shop.UPG_PLUS_EDGE, not pp), (shop.UPG_PP_EDGE, pp)):
            x1, y1, x2, _ = box
            self.frame[y1 + 3:y1 + 5, x1:x2] = 90 if lit else 30

        def read(frame, box, **kw):
            text = {shop.UPG_PAY_BOX[0]: f"코스트 {pay}을(를) 소모하여 강화를" if opened else "피해를 입힘",
                    shop.UPG_NOTICE_BOX[0]: notice}.get(box[0], "")
            return [ocr.Line(text, 0, 0, 50, 30)] if text else []
        with patch.object(ocr, "read", side_effect=read), patch.object(shop, "_at") as at, \
                patch.object(shop, "_upg_cost", return_value=after):
            return shop._upgrade_pp(self.s, budget), [c.args[1] for c in at.call_args_list]

    def test_upgrade_never_confirms_plus_when_pp_unaffordable(self):
        # 2026-12-25 15:06:25: 코스트 291, ++ 비용 300 → +만 강화되고 '++ (291 → 19)'로 기록됨
        short = "강화 불가 강화에 필요한 코스트가 부족합니다."
        cancel = ["upg_go", "upg_pp", "upg_cancel"]
        self.assertEqual(self._upgrade(pp=False, pay=100, notice=short), (0, cancel))
        self.assertEqual(self._upgrade(pp=False, pay=100), (0, cancel))          # 안내를 놓쳐도
        self.assertEqual(self._upgrade(pp=True, pay=300), (0, cancel))           # 표시 비용이 보유보다 큼
        self.assertEqual(self._upgrade(pp=True, pay=""), (0, cancel))            # 비용을 못 읽음
        # 확인 창이 안 열렸으면 같은 자리의 '닫기'를 누르지 않는다
        self.assertEqual(self._upgrade(pp=False, pay=0, opened=False), (0, ["upg_go", "upg_pp"]))

    def test_last_shop_settles_for_plus(self):
        """2026-12-26 19:19 5층: 254가 남았는데 ++(300)를 못 해 그대로 나왔다. 마지막 상점에서만 +로 한다."""
        go = ["upg_go", "upg_pp", "upg_pp"]
        for dialogs, budget, expected in (
                ([(True, False, 100)] * 3, 254, (100, go + ["upg_ok"])),
                # 다시 눌러 ++가 골라졌으면 ++
                ([(True, False, 100)] * 2 + [(True, True, 200)], 254, (200, go + ["upg_ok"])),
                # 다시 읽은 비용이 다르거나 창이 닫혔으면 누르지 않는다
                ([(True, False, 100)] * 2 + [(True, False, 180)], 254, (0, go + ["upg_cancel"])),
                ([(True, False, 100)] * 2 + [(False, False, None)], 254, (0, go)),
                # +도 모자라면 취소
                ([(True, False, 100)] * 2, 90, (0, ["upg_go", "upg_pp", "upg_cancel"]))):
            with patch.object(shop, "_upg_dialog", side_effect=dialogs), patch.object(shop, "_at") as at, \
                    patch.object(shop, "_upg_cost", return_value=budget - expected[0]):
                spent = shop._upgrade_pp(self.s, budget, allow_plus=True)
            self.assertEqual((spent, [c.args[1] for c in at.call_args_list]), expected)

    def test_upgrade_burn_plus_only_dialog(self):
        # 같은 상황을 upgrade_burn 전체로 재현: '확인'을 누르지 않고 강화한 것으로 기록하지도 않는다
        self.frame[744:790, 1335:1455] = 61
        self.frame[744:790, 1490:1605] = 40
        shop.run.upgraded.clear()
        self.addCleanup(shop.run.upgraded.clear)

        def read(frame, box=None, **kw):
            return [ocr.Line("코스트 100을(를) 소모하여 강화를", 0, 0, 50, 30)] if box and box[1] > 700 else []
        with patch.object(shop, "cost", return_value=291), patch.object(shop, "_upg_cost", side_effect=[291, 19, 19, 19]), \
                patch.object(shop, "_text", return_value="강화"), patch.object(ocr, "read", side_effect=read), \
                patch.object(shop, "_at") as at, patch.object(controls, "hover"), patch.object(controls, "scroll"), \
                patch.object(controls, "to_screen", return_value=(0, 0)), \
                patch.object(shop, "_upgrade_candidates", return_value=[(1301, 385, 4)]), \
                patch.object(fusion_ui, "read_result_name", return_value="불꽃의 편린"):
            shop.upgrade_burn(self.s)
        self.assertNotIn("upg_ok", [c.args[1] for c in at.call_args_list])
        self.assertEqual(shop.run.upgraded, [])

    def test_upgrade_success_requires_exact_cost(self):
        confirm = ["upg_go", "upg_pp", "upg_ok"]
        self.assertEqual(self._upgrade(pp=True, pay=300, budget=404, after=104), (300, confirm))
        for after in (19, 304, None):
            self.assertEqual(self._upgrade(pp=True, pay=300, budget=404, after=after), (None, confirm))

    def test_upgrade_burn_records_only_verified(self):
        for result, recorded, reported in ((300, 1, False), (0, 0, False), (None, 0, True)):
            shop.run.upgraded.clear()
            self.addCleanup(shop.run.upgraded.clear)
            with patch.object(shop, "cost", return_value=404), patch.object(shop, "_text", return_value="강화"), \
                    patch.object(shop, "_at"), patch.object(controls, "hover"), patch.object(controls, "scroll"), \
                    patch.object(controls, "to_screen", return_value=(0, 0)), \
                    patch.object(shop, "_upgrade_candidates", return_value=[(1163, 385, 4)]), \
                    patch.object(fusion_ui, "read_result_name", return_value="불꽃의 편린"), \
                    patch.object(shop.codes, "report") as report, patch.object(shop.diagnostics, "evidence"), \
                    patch.object(shop, "_upgrade_pp", return_value=result) as pp:
                shop.upgrade_burn(self.s)
            pp.assert_called_once_with(self.s, 404)
            self.assertEqual(len(shop.run.upgraded), recorded)
            self.assertEqual(report.called, reported)

    def test_upgrade_without_candidates_is_reported(self):
        # 2026-12-25 1판 4·5층, 2판 4층: 후보가 없으면 기록도 사진도 없이 창을 닫았다
        dim = self.frame.copy()
        with patch.object(shop, "cost", return_value=501), patch.object(shop, "_text", return_value="강화"), \
                patch.object(shop, "_at") as at, patch.object(controls, "hover"), patch.object(controls, "scroll"), \
                patch.object(controls, "to_screen", return_value=(0, 0)), \
                patch.object(shop.gifticon, "tier", side_effect=lambda f, cx, cy, sc: 4 if (cx, cy) == shop.UPG_SLOTS[0] else 0), \
                patch.object(fusion_ui, "_keyword", return_value="burn"), \
                patch.object(shop.codes, "report") as report:
            self.s.grab.return_value = dim
            shop.upgrade_burn(self.s)
        report.assert_called_once()
        self.assertEqual(report.call_args.args[0], "UPG-101")
        self.assertEqual(report.call_args.args[2:], (501, "어두움 1"))
        self.assertTrue(report.call_args.kwargs["photo"])
        self.assertIn("close", [c.args[1] for c in at.call_args_list])

    def _gift_cell(self, slot, badge, picked):
        """강화 창 칸 하나를 그린다: 배지 그림 + (선택됐으면) 배지에 겹치는 주황 테두리."""
        x, y = slot
        self.frame[y - 50:y + 50, x - 50:x + 50] = 40
        shape = cv2.resize(shop.gifticon._kw_tpl(badge), None, fx=1.3, fy=1.3, interpolation=cv2.INTER_NEAREST)
        h, w = shape.shape
        self.frame[y + 30:y + 30 + h, x + 24:x + 24 + w][shape > 0] = 170
        if picked:
            line = np.int32([(x - 56, y - 54), (x + 54, y - 54), (x + 54, y + 38), (x + 36, y + 56), (x - 56, y + 56)])
            cv2.polylines(self.frame, [line], True, (0, 160, 255), 5)

    def test_upgrade_reads_picked_cell(self):
        # 강화 창을 열면 첫 칸이 자동으로 선택되고, 테두리가 화상 배지를 가려 후보에서 빠졌다 (1판 4·5층은 이 때문으로 추정)
        first, second = shop.UPG_SLOTS[:2]
        with patch.object(shop.gifticon, "tier", side_effect=lambda f, cx, cy, sc: 4 if (cx, cy) in (first, second) else 0), \
                patch.object(fusion_ui, "read_result_name", return_value="") as name:
            for badge, expected in (("burn", [(*first, 4)]), ("vibration", [])):
                self.frame[:] = 0
                self._gift_cell(first, badge, True)
                self.assertNotEqual(fusion_ui._keyword(self.frame, *first, 1.0), "burn")
                self.assertEqual(shop._upgrade_candidates(self.s, self.frame), expected, badge)
            name.assert_not_called()

    def test_upgrade_unclear_picked_cell_needs_name(self):
        slot = shop.UPG_SLOTS[0]
        for score, name, alone, expected in ((0.80, "먼지에서 먼지로", True, True), (0.80, "불꽃의 편린+", True, True),
                                             (0.80, "녹슨 커터 나이프", True, False), (0.80, "", True, False),
                                             (0.80, "먼지에서 먼지로", False, False), (0.70, "먼지에서 먼지로", True, False),
                                             (0.90, "", False, True)):
            with patch.object(shop, "_picked_burn_score", return_value=score), \
                    patch.object(fusion_ui, "read_result_name", return_value=name):
                self.assertEqual(shop._picked_is_burn(self.s, self.frame, *slot, alone), expected, (score, name, alone))

    def test_upgrade_does_not_retry_after_scroll(self):
        # 못 한 기프트는 선택된 채 남는다. 목록이 조금 움직였다고 같은 기프트를 다시 누르면 안 된다
        rng = np.random.default_rng(1)
        x, y = shop.UPG_SLOTS[0]
        art = rng.integers(0, 255, (124, 124, 3), np.uint8)
        frames = []
        for _ in range(40):
            f = rng.integers(0, 60, self.frame.shape, np.uint8)
            f[y - 62:y + 62, x - 62:x + 62] = art
            frames.append(f)
        self.s.grab.side_effect = frames
        self.addCleanup(setattr, self.s.grab, "side_effect", None)
        with patch.object(shop, "cost", return_value=291), patch.object(shop, "_text", return_value="강화"), \
                patch.object(shop, "_at"), patch.object(controls, "hover"), patch.object(controls, "scroll") as scroll, \
                patch.object(controls, "to_screen", return_value=(0, 0)), \
                patch.object(shop, "_upgrade_candidates", return_value=[(x, y, 4)]), \
                patch.object(fusion_ui, "read_result_name", return_value="불꽃의 편린"), \
                patch.object(shop.codes, "report") as report, patch.object(shop, "_upgrade_pp", return_value=0) as pp:
            shop.upgrade_burn(self.s)
        self.assertEqual(pp.call_count, 1)
        self.assertGreater(scroll.call_count, 1)
        report.assert_not_called()

    def test_upgrade_candidate_captures(self):
        root = Path("debug/20261225_3판분석")
        cases = {"upg_picked_1.png": [(1163, 385, 4)], "upg_picked_2.png": [(1163, 385, 3)],
                 "upg_picked_3.png": [(1301, 385, 4)], "upg_picked_dim.png": [(1163, 385, 3)]}
        if not all((root / name).exists() for name in cases):
            self.skipTest("local captures not present")
        for name, expected in cases.items():
            self.assertEqual(shop._upgrade_candidates(self.s, imread_unicode(root / name)), expected, name)

    def test_upgrade_dialog_captures(self):
        root = Path("debug/20261225_3판분석")
        cases = {"upg_143608_228813.png": (True, True, 300), "upg_143607_909376.png": (True, False, 100),
                 "upg_150626_212316.png": (True, False, 100), "upg_150626_527394.png": (True, False, 100),
                 "upg_150627_802624.png": (False, False, None)}
        if not all((root / name).exists() for name in cases):
            self.skipTest("local captures not present")
        for name, expected in cases.items():
            self.s.grab.return_value = imread_unicode(root / name)
            self.assertEqual(shop._upg_dialog(self.s), expected, name)

    def test_clear_slots_until_really_empty(self):
        # 2026-12-25 14:04:04 / 14:36:00: 클릭 하나가 빠지자 남은 재료가 오른쪽 칸으로 옮겨 갔고,
        # 재료가 한 개면 '예상 결과'가 비어 있어 다 비운 것으로 알고 다음 합성을 망쳤다.
        top, left, right = fusion_ui.SLOTS
        for dropped in (None, 0, 1, 2):
            held, clicks = ["I", "I", "II"], []

            def grab():
                frame = np.zeros((1080, 1920, 3), np.uint8)
                for (x, y), _ in zip((right, left, top), held):
                    frame[y - 35:y, x - 35:x + 35] = 200
                return frame

            def click(region, x, y, *a, **kw):
                clicks.append((x, y))
                k = (right, left, top).index((x, y))
                if len(clicks) - 1 != dropped and k < len(held):
                    held.pop(k)
            self.s.grab.side_effect = grab
            with patch.object(controls, "click_at", side_effect=click), \
                    patch.object(fusion_ui, "expected_tier", side_effect=lambda s: 2 if len(held) == 3 else 0):
                fusion_ui.clear_slots(self.s)
            self.assertEqual(held, [], f"dropped={dropped}")
        self.s.grab.side_effect = None

    def test_slot_captures(self):
        root = Path("debug/20261225_3판분석")
        cases = {"fuse_full_1.jpg": 3, "fuse_full_2.jpg": 3, "fuse_left_1.jpg": 1, "fuse_empty.png": 0}
        if not all((root / name).exists() for name in cases):
            self.skipTest("local captures not present")
        for name, count in cases.items():
            self.s.grab.return_value = imread_unicode(root / name)
            self.assertEqual(len(fusion_ui.filled_slots(self.s)), count, name)

    def test_unknown_bench_grade_ignored(self):
        with patch.object(handlers, "read_check_grades", return_value=[2]+[0]*11), \
                patch.object(handlers, "_bench_portraits", return_value=[2]):
            handlers.pick_check_personality(self.s, self.frame)
            self.assertEqual(self.click.call_args_list[0].args[1], handlers.PORTRAIT_X[0])

    def test_zoomed_grade(self):
        line = ocr.Line("매우 높음", handlers.PORTRAIT_X[5]-30, 910, 60, 25)
        with patch.object(ocr, "read", return_value=[line]):
            handlers.pick_check_personality(self.s, self.frame)
        self.assertEqual(self.click.call_args_list[0].args[1], handlers.PORTRAIT_X[5])

    def test_choice_instead_of_blind_pick(self):
        self.s.find.return_value = None
        with patch.object(handlers, "_check_zero_streak", 4), patch.object(events, "choose") as choose, \
                patch.object(ocr, "read", side_effect=[[], [ocr.Line("선택지", 0, 0, 50, 20)]]):
            handlers.pick_check_personality(self.s, self.frame)
            choose.assert_called_once()
            self.click.assert_not_called()

    def test_reward_cooldown_keeps_popup_active(self):
        self.s.has_template.return_value = False
        claim = [ocr.Line("수령포기", 0, 0, 50, 20)]
        ok = [ocr.Line("보상을 수령하시겠습니까", 0, 0, 50, 20)]
        with patch.object(ocr, "read", side_effect=[[], claim, [], ok]):
            for _ in range(3):
                handlers.on_run_complete(self.s)
        self.assertEqual([c.args[1:3] for c in self.click.call_args_list],
                         [handlers.END_REWARD_CLAIM[:2], handlers.END_REWARD_CONFIRM[:2]])

    def test_fusion_realign_and_ambiguity(self):
        icon = np.random.default_rng(2).integers(0, 256, (32, 32), dtype=np.uint8)
        def item(y, image=icon):
            return fusion_ui.Item(1, 1305, y, 2, "burn", image)
        for views, expected in [([[item(391)]], (1305, 391)),
                                ([[item(391, 255-icon)], [item(529)]], (1305, 529)),
                                ([[item(391), item(666)]]*2, None)]:
            with patch.object(fusion_ui, "_down_to"), patch.object(fusion_ui, "_calm_grab"), \
                    patch.object(fusion_ui, "_visible", side_effect=views), patch.object(diagnostics, "evidence"):
                self.assertEqual(fusion_ui._goto(self.s, item(528)), expected)

    def test_black_transition_and_ocr_map(self):
        self.assertEqual(situation.infer(self.s, self.frame, []), State.LOADING)
        with patch.object(navigator, "detect_state", return_value=State.UNKNOWN), \
                patch.object(situation, "infer", side_effect=[State.MAP, State.SHOP]):
            self.assertTrue(navigator.still_on_map(self.s, self.frame))
            self.assertFalse(navigator.still_on_map(self.s, self.frame))
        self.click.assert_not_called()

    def test_zoomed_enter_button(self):
        lines = [("2층탐사중", 160, 140)]
        with patch.object(ocr, "read", return_value=[ocr.Line("기입장", 1650, 800, 50, 25)]):
            self.assertEqual(situation.infer(self.s, self.frame, lines), State.NODE_PANEL)

    def test_pick_fastest_theme_pack(self):
        def row(*names):
            return [ocr.Line(n, 220 + 270 * i, 665, 160, 30) for i, n in enumerate(names)]
        slow = row("박스4 어즈害의 시련")
        split = [ocr.Line("박스4 어즈害의", 220, 650, 160, 30), ocr.Line("시련", 225, 690, 160, 30), *row("", "어느 세계")[1:]]
        for name, floor, reads, expected in (                      # 2026-12-26 로그에서 읽힌 글자 그대로
                ("5판", 4, [row("박스4 어즈害의 시련", "빠져드는 택욕", "초라한 질孼", "가최爹:", "현혹. 방황. 물수")], 2),
                ("3판", 4, [row("현호", "바한", "헛도는 나래", "1-기어오는 심연")], 2),
                ("12판", 4, [row("凸환이직은 마침4", "역어치운 탐식", "어세짙은 오만", "박,택허즈害의 시련")], 1),
                ("9판", 5, [row("라래 엮기", "기어오는 심연", "역어치운 탐식", "시간할인시간")], 2),
                ("4판", 5, [row("심야청소", "7凸위罸i罾호了孑7", "헛도는 나래")], 2),
                ("모르는 팩이 느린 팩보다 나음", 5, [row("심야청소", "7凸위罸i罾호了孑7")], 1),
                ("이름이 두 줄로 나뉨", 4, [split], 1),
                ("처음에 다른 이름을 놓침", 4, [slow, row("박스4 어즈害의 시련", "어느 세계")], 1),
                ("느린 팩뿐", 4, [slow] * 3, 0),
                ("중간에 못 읽음", 4, [slow, [], slow], 0),
                ("층을 모르면 가장 왼쪽", None, [row("박스4 어즈害의 시련", "초라한 질투")], 0)):
            with self.subTest(name), \
                    patch.object(theme, "run", theme.RunState()), \
                    patch.object(theme, "_fresh_frame", return_value=self.frame), \
                    patch.object(theme, "detect_floor", return_value=floor), \
                    patch.object(theme, "current_difficulty", return_value="normal"), \
                    patch.object(theme, "_theme_gone", return_value=True), \
                    patch.object(diagnostics, "evidence"), \
                    patch.object(ocr, "read", side_effect=reads) as read, \
                    patch.object(controls, "drag") as drag:
                theme.on_theme_pack(self.s)
                self.assertEqual(drag.call_args.args[0], 300 + 270 * expected + self.region["left"])
                self.assertEqual(read.call_count, len(reads))
        with patch.object(ocr, "read", return_value=row("박스4 어즈害의 시련", "초라한 질투")):
            self.assertEqual(theme.best_pack_x(self.s, self.frame, 4, False)[:2], (300, 0))
        self.assertFalse(profiles.HARD.fast_packs)
        self.assertFalse(profiles.HOLE.fast_packs)

    def test_pack_names_from_logs(self):
        for floor, read, name in (
                (1, "근-및해쐇*厝", "잊혀진 자들"), (1, "느및해진자들", "잊혀진 자들"), (1, "주하지 못하는", "속하지 못하는"),
                (1, "17지. 통방. 기술", "둥지, 공방, 기술"), (1, "센앙과 침식", "신앙과 침식"), (1, "못과 방치", "못과 망치"),
                (1, "사랑할수없하", "사랑할 수 없는"), (1, "사라6十 ^ 어 “", "사랑할 수 없는"), (1, "Å}랑할 ^ 어느", "사랑할 수 없는"),
                (2, "라6十 ^ 이 -", "사랑할 수 없는"), (2, "후치", "(이름 미확인 B)"), (2, "'•• |}Ⅲ腦티ll테'", "신앙과 침식"),
                (2, "닐스치뇐", "헬스치킨"), (2, "훼뚦을것", "꿰뚫을 것"), (2, "十스라질것", "으스러질 것"),
                (3, "가정에 볼리는", "감정에 홀리는 것"), (3, "절 앞에 게으른 거", "감정 앞에 게으른 것"),
                (3, "남결에 굶주린", "감정에 굶주린 것"), (3, "오픈련", "오픈런"),
                (4, "9!도는나래", "헛도는 나태"), (4, ",적 정오하시련", "자색 정오의 시련"), (4, "하호", "현혹, 방황, 불신"),
                (4, "바한", "현혹, 방황, 불신"), (4, "위호급칼인렛4간", "워프특급 살인사건"), (4, "볼리는것들", "흘리는 것들"),
                (4, "박택 허즈害의 시련", "호박색 어스름의 시련"), (5, "훼고 풂는 이들", "꿰고 뚫는 이들"),
                (5, "十르고 베는 이코", "가르고 베는 이들"), (5, "라래 역기그", "타래 엮기"), (5, "ezü경험 1”", "경험기억")):
            with self.subTest(read):
                found = packs.lookup(ocr.squash(read), floor)
                self.assertEqual(found and found.name, name)
        for floor in range(1, 6):                                # 같은 이름이면 시간 요약에서 합쳐진다
            names = [p.name for p in packs.PACKS if floor in p.floors]
            self.assertEqual(len(names), len(set(names)))
        self.assertIsNone(packs.lookup("절자락준", 5))
        self.assertIsNone(packs.lookup("라래엮기", 4))             # 나오지 않는 층의 값은 쓰지 않는다
        self.assertIsNone(packs.lookup(ocr.squash("자색 어스름의 시련"), 4))

    def test_unconnected_map_clicks(self):
        paths = sorted(Path("debug/sessions").glob("20261219_*/screens/*mapclick_before.png"))
        if not paths:
            self.skipTest("local map captures not present")
        self.enterContext(patch.object(Screen, "_find_window", return_value=self.region))
        self.enterContext(patch.object(Screen, "_load_locs"))
        self.enterContext(patch("bot.screen.mss.mss"))
        screen = Screen()
        for p in paths:
            frame = imread_unicode(p)
            ranked = navigator.neighbours(screen, mapgraph._bright(frame), (705, 428.5), 2)
            linked = [round(y) for strength, _, y in ranked if strength >= mapgraph.LINE_MIN]
            self.assertAlmostEqual(linked[0], 428.5, delta=10)
            self.assertNotIn(748, linked)               # 선이 없는 아래 칸은 누르지 않는다

    def test_map_delayed_panel(self):
        self.s.wait_for.return_value = False
        with patch.object(controls, "cursor", return_value=(0, 0)), \
                patch.object(navigator, "detect_state", return_value=State.NODE_PANEL):
            self.assertTrue(navigator.Navigator()._click(self.s, 1087, 748, 2))
            self.click.assert_called_once()

    def test_hotkey_fallback_cleanup(self):
        with patch.object(runner, "keyboard") as kb, patch.object(runner, "Screen", return_value=self.s), \
                patch.object(runner, "validate_templates"), patch.object(controls, "refresh_rhythm"):
            kb.add_hotkey.side_effect = [AttributeError("blocking_hotkeys"), RuntimeError("registration failed")]
            with self.assertRaisesRegex(RuntimeError, "registration failed"):
                runner.Runner()
            kb.on_press_key.return_value.assert_called_once()
            self.s.close.assert_called_once()

    def test_interrupted_session_is_read_only(self):
        with TemporaryDirectory() as root, patch.object(read_diagnostics, "process_alive", return_value=False):
            folder = Path(root)
            path = folder / "summary.json"
            path.write_text(json.dumps(dict(status="running", pid=55)), encoding="utf8")
            (folder / "trace.jsonl").write_text('{"at":"t","runs_done":2}'+chr(10)+'{"seq":', encoding="utf8")
            summary, _ = read_diagnostics.load(folder)
            self.assertEqual(summary["status"], "interrupted")
            self.assertEqual(summary["runs_done"], 2)
            self.assertEqual(json.loads(path.read_text())["status"], "running")
