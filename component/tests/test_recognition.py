"""检查官方素材和有明确图像证据的识别路径。

< Last Update @ 2026-12-05 02:17:51 >

CHANGELOG
    - 2026-11-29 回归原像素觉醒读数及无火苗装备。
    - 2026-11-29 增加上方孤立角标、真实装备待复核及五格锤回归。
    - 2026-11-29 回归完整冰锤、格缝消失和邻格火光。
    - 2026-11-29 回归类别角标有歧义的五格红幡。
    - 2026-11-29 回归首轮不自洽时的棋盘内局部重试。
    - 2026-11-29 回归同形同名装备的阶级识别。
    - 2026-11-28 回归发光红装及装备拆分的独立校核。
    - 2026-11-28 回归被原画遮挡的低置信度占用格。
    - 2026-11-28 核对补齐主图后的真实同形红装配置 ID。
    - 2026-11-27 回归空格分类、同形红装歧义和上方装备配置 ID。
"""
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from component import equipment_identify, equipment_outside
from component.board_recognition import classify_cell, tile_image
from component.common.catalog import Catalog, DEFAULT_CATALOG, GRADES, TILE
from component.common.evidence import read_awakening, read_marker
from component.workflow.explosion import render_equipment_explosion
from component.equipment_identify.field_grouping import single_cell_identity
from component.common.identity import normalize
from component.common import REPOSITORY
from component.common.geometry import pixel_box
from component.common.io import read_image
from component.optimizer.scoring import read_json
from component.optimizer.solver import optimize
from component.workflow import recognize, validate
from component.common.screenshot_archive import INDEX_FILENAME, ScreenshotArchive, archive_screenshot


class RecognitionTests(unittest.TestCase):
    """使用当前本地 APK 素材和截图验证识别契约。

    < Last Update @ 2026-12-05 02:17:51 >

    CHANGELOG
        - 2026-11-27 用人工复核过的实际装备检验身份和占格。
    """

    @classmethod
    def setUpClass(cls):
        """共用 APK 模板，缺本地素材时显示跳过原因。

        < Last Update @ 2026-11-27 19:44:32 >

        CHANGELOG
            - 2026-11-27 显式声明测试数据依赖。
        """
        if not DEFAULT_CATALOG.is_file():
            raise unittest.SkipTest("缺少本地 APK 导出目录")
        cv2.setNumThreads(1)
        cls.catalog = Catalog()

    def test_awakening_notice_only_allows_visible_empty_cells(self):
        """按可见底纹放行空格或锁格，遮到装备时跳过装备识别。

        < Last Update @ 2026-12-03 13:28:00 >

        CHANGELOG
            - 2026-12-03 覆盖右侧提示的五张独立实拍截图。
        """
        folder = REPOSITORY / "Screenshot"
        cases = {
            "19FC06D1": ([], "unavailable", "expandable"),
            "410DE1E9": ([], "unavailable", "unavailable"),
            "4DB35EBE": ([[5, 7]], "available_empty", "available_empty"),
            "874791CB": ([[4, 7], [5, 7]], "occupied", None),
            "CA06A461": ([], "available_empty", "available_empty"),
        }
        if not folder.is_dir():
            self.skipTest("缺少 Screenshot 实拍提示样本")
        for prefix, (blocked, state, subtype) in cases.items():
            with self.subTest(prefix=prefix):
                source = folder / "illegal" if blocked else folder
                path = next(iter(source.glob(prefix + "*.jpg")), None)
                if path is None:
                    self.skipTest(f"缺少 {prefix} 样本")
                image = cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB)
                result = recognize(image, self.catalog)
                self.assertEqual(result["board"]["awakening_notice"]["affected_cells"], [[4, 7], [5, 7]])
                notice = result["board"]["awakening_notice"]
                self.assertEqual(notice["blocked_cells"], blocked)
                self.assertEqual([[cell["row"], cell["col"]] for cell in notice["cell_results"] if cell["state"] is None],
                                 blocked)
                inspected = next(cell for cell in result["board"]["cells"] if (cell["row"], cell["col"]) == (4, 7))
                self.assertEqual((inspected["state"], inspected["subtype"]), (state, subtype))
                if blocked:
                    self.assertEqual(result["verification"]["errors"], ["AWAKENING_NOTICE_OCCLUSION"])
                    self.assertEqual([result[k]["status"] for k in ("inside", "outside")], ["not_run", "not_run"])
                else:
                    self.assertEqual(result["status"], "ok")

    def test_awakening_notice_archive_keeps_illegal_samples_separate(self):
        """将非法原图归档到单独目录，同一原图只保存一次。

        < Last Update @ 2026-12-03 14:11:00 >

        CHANGELOG
            - 2026-12-03 覆盖非法截图归档与正常截图并存。
        """
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            _, image = cv2.imencode(".png", np.zeros((4, 4, 3), dtype=np.uint8))
            content = image.tobytes()
            digest = archive_screenshot(content, directory=folder, illegal=True)
            target = folder / "illegal" / f"capture-{digest}.png"
            self.assertEqual(target.read_bytes(), content)
            self.assertEqual(archive_screenshot(content, directory=folder, illegal=True), digest)
            self.assertEqual(list((folder / "illegal").iterdir()), [target])
            index = folder / INDEX_FILENAME
            self.assertEqual(index.read_text(encoding="ascii").splitlines(), [digest])
            self.assertEqual(set(folder.iterdir()), {target.parent, index})

    def test_archive_loads_index_and_shares_appended_records(self):
        """启动和归档直接查询索引，跨入口调换归档分类时仍按原始哈希去重。

        < Last Update @ 2026-12-05 02:49:36 >

        CHANGELOG
            - 2026-12-05 覆盖重启复用、独立实例补读和中断写入后的登记。
        """
        from hashlib import sha256

        with TemporaryDirectory() as directory, patch.object(Path, "rglob", side_effect=AssertionError("不得扫描截图库")):
            folder = Path(directory)
            old = b"existing image"
            saved = b"archive written before the index"
            old_digest = sha256(old).hexdigest()
            saved_digest = sha256(saved).hexdigest()
            (folder / INDEX_FILENAME).write_bytes(f"{old_digest}\npartial-record".encode("ascii"))
            saved_path = folder / f"capture-{saved_digest}.jpg"
            saved_path.write_bytes(saved)
            first, second = ScreenshotArchive(folder), ScreenshotArchive(folder)
            self.assertEqual(first.add(old), old_digest)
            self.assertFalse((folder / f"capture-{old_digest}.jpg").exists())
            self.assertEqual(first.add(saved, illegal=True), saved_digest)
            fresh_digest = first.add(b"new image", illegal=True)
            self.assertEqual(second.add(b"new image"), fresh_digest)
            self.assertFalse((folder / f"capture-{fresh_digest}.jpg").exists())
            self.assertEqual(ScreenshotArchive(folder).add(b"new image"), fresh_digest)
            self.assertEqual((folder / INDEX_FILENAME).read_text(encoding="ascii").splitlines(),
                             [old_digest, "partial-record", saved_digest, fresh_digest])

    def test_archive_reconciles_file_count_including_duplicates(self):
        """记录数量变化时重建，重复截图按文件数保留记录。"""
        from hashlib import sha256

        with TemporaryDirectory() as directory:
            folder = Path(directory)
            archive = ScreenshotArchive(folder)
            index = folder / INDEX_FILENAME
            illegal = folder / "illegal"
            illegal.mkdir()
            first = folder / "old.JPG"
            second = illegal / "duplicate.png"
            first.write_bytes(b"same")
            second.write_bytes(b"same")
            (folder / "note.txt").write_text("other file")
            digest = sha256(b"same").hexdigest()
            index.write_text(digest + "\n")
            archive.reconcile()
            self.assertEqual(index.read_text().splitlines(), [digest, digest])
            with patch.object(Path, "read_bytes", side_effect=AssertionError("数量一致无需重算")):
                archive.reconcile()
            first.unlink()
            second.unlink()
            archive.reconcile()
            self.assertEqual(index.read_text(), "")
            self.assertEqual(archive.add(b"same"), digest)
            self.assertTrue((folder / f"capture-{digest}.jpg").is_file())

    def screenshot(self, file_name: str):
        """从原图执行三阶段识别，跳过缺失的单个输入。

        < Last Update @ 2026-11-27 19:44:32 >

        CHANGELOG
            - 2026-11-27 测试复用产品入口。
        """
        path = Path(REPOSITORY, "Screenshot", file_name)
        if not path.is_file():
            self.skipTest(f"缺少截图 {file_name}")
        result = recognize(cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB), self.catalog)
        self.assertEqual(result["verification"]["status"], "pass")
        return result

    def test_official_empty_states(self):
        """锁定和扩展都不可放置，可用空格单独输出。

        < Last Update @ 2026-11-30 15:39:24 >

        CHANGELOG
            - 2026-11-30 确定模板角色并复核轻微噪声下的锁格。
            - 2026-11-28 验证轻度失真仍保留平坦锁格状态。
            - 2026-11-27 验证 UI 合成标签。
        """
        for subtype, template in self.catalog.empty.items():
            with self.subTest(subtype=subtype):
                state = classify_cell(np.uint8(np.rint(template)), self.catalog)
                self.assertEqual(state["subtype"], subtype)
                self.assertEqual(state["available"], subtype == "available_empty")
                self.assertFalse(state["state_low_confidence"])

        empty = self.catalog.empty["unavailable"]
        alternating_noise = 18 * (2 * (np.indices((TILE, TILE)).sum(axis=0) % 2) - 1)
        distorted = np.uint8(np.clip(np.rint(empty) + alternating_noise[:, :, None], 0, 255))
        state = classify_cell(distorted, self.catalog)
        self.assertEqual(state["state"], "unavailable")
        self.assertTrue(state["state_low_confidence"])

    def test_full_board_fields_confirm_weak_seams_without_art(self):
        """原图弱格缝可由首末角标、品阶和唯一覆盖直接定组。

        < Last Update @ 2026-11-30 23:53:00 >

        CHANGELOG
            - 2026-11-30 覆盖 11 件免原画识别、原图复算及同字段错 ID。
        """
        from component import board_recognition

        path = REPOSITORY / "Screenshot" / (
            "capture-f8bfe16f8f6f13f8a38a60649b78a41d9fc99c72ca70e33ae430f6ff7e3c5c9e.jpg"
        )
        if not path.is_file():
            self.skipTest(f"缺少截图 {path.name}")
        image = cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB)
        board = board_recognition.recognize(image, self.catalog)
        expected = [
            (130503, [(1, 1), (1, 2), (2, 1)]), (120503, [(1, 3), (1, 4), (2, 3)]),
            (140505, [(1, 6), (2, 5), (2, 6)]), (250503, [(1, 7), (2, 7), (3, 6), (3, 7)]),
            (250504, [(2, 2), (3, 1), (3, 2), (4, 1), (4, 2)]),
            (250504, [(2, 4), (3, 3), (3, 4), (4, 3), (4, 4)]),
            (130501, [(3, 5)]), (120504, [(4, 5), (4, 6), (5, 5), (6, 5)]),
            (140505, [(5, 2), (6, 1), (6, 2)]), (140506, [(5, 3), (5, 4), (6, 3), (6, 4)]),
            (140509, [(5, 6), (6, 6)]),
        ]
        with patch.object(self.catalog, "art", side_effect=AssertionError("直接确认不应读取原画")):
            inside = equipment_identify.identify(image, board, self.catalog)
            actual = [(item["equipment_id"], list(map(tuple, item["cells"]))) for item in inside["equipment"]]
            self.assertEqual(actual, expected)
            self.assertEqual(len(inside["grouping"]["fields_confirmed"]), 11)
            result = {"board": board, "inside": inside, "outside": {"equipment": [], "reasons": []},
                      "image": {"width": image.shape[1], "height": image.shape[0]}}
            self.assertEqual(validate(result, self.catalog, image)["status"], "pass")
            bell = inside["equipment"][2]
            wrong_bell = {**bell, "equipment_id": 150510, "metadata": self.catalog.metadata(150510)}
            wrong_inside = {**inside, "equipment": [*inside["equipment"][:2], wrong_bell, *inside["equipment"][3:]]}
            wrong_report = validate({**result, "inside": wrong_inside}, self.catalog, image)
            self.assertIn("EQUIPMENT_FIELDS_UNVERIFIED", {issue["reason"] for issue in wrong_report["equipment_issues"]})

    def test_close_badge_and_quality_scores_can_cover_without_art(self):
        """共鸣、类别和品阶候选由全盘自洽筛选。

        < Last Update @ 2026-12-01 15:30:20 >

        CHANGELOG
            - 2026-12-01 覆盖共鸣分差过小及多组类别与品阶竞争。
        """
        from component import board_recognition

        for name, expected_count, expected in (
            ("20260914c.jpg", 11, {(1, 7): 120601}),
            ("08da5a46267b1ccbd74d1b94ba621391_720.jpg", 12,
             {(1, 3): 120502, (2, 6): 140507, (4, 3): 150507, (4, 5): 130508, (5, 1): 140507}),
        ):
            with self.subTest(name=name):
                path = REPOSITORY / "Screenshot" / name
                if not path.is_file():
                    self.skipTest(f"缺少截图 {name}")
                image = cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB)
                board = board_recognition.recognize(image, self.catalog)
                with patch.object(self.catalog, "art", side_effect=AssertionError("此图无需装备原画")):
                    inside = equipment_identify.identify(image, board, self.catalog)
                    result = {"board": board, "inside": inside, "outside": {"equipment": [], "reasons": []},
                              "image": {"width": image.shape[1], "height": image.shape[0]}}
                    self.assertEqual(validate(result, self.catalog, image)["status"], "pass")
                    if name == "20260914c.jpg":
                        indexed = {(cell["row"], cell["col"]): cell for cell in board["cells"]
                                   if cell["state"] == "occupied"}
                        tiles = {key: board_recognition.tile_image(image, cell) for key, cell in indexed.items()}
                        readings = {}
                        equipment_identify.cell_readings(tiles, self.catalog, readings)
                        number = readings[(1, 7), "resonance"]
                        number["scores"][6] = number["scores"][4] + .01
                        number.update(value=6, candidate=6)
                        placements, _ = equipment_identify.field_layout(image, indexed, self.catalog, tiles, readings)
                        self.assertEqual(placements[((1, 7),)]["field_matches"]["resonance"], 4)
                actual = {tuple(item["cells"][0]): item["equipment_id"] for item in inside["equipment"]}
                self.assertEqual(len(actual), expected_count)
                self.assertEqual({key: actual[key] for key in expected}, expected)

    def test_resonance_conflict_rechecks_glowing_badge(self):
        """偏亮的共鸣末格要重新参与覆盖，保留旁边单格装备。

        < Last Update @ 2026-12-01 19:42:56 >

        CHANGELOG
            - 2026-12-01 回归炽影长刀错误使用炎脉髓共鸣、无相渡敌钵误组。
        """
        name = "capture-33daf1a48ea74d254cc5c4c9fc9b4e870094e088133b84460763e7c1ba99dc23.jpg"
        result = self.screenshot(name)
        inside = result["inside"]
        self.assertEqual(result["verification"]["status"], "pass")
        equipment = {tuple(map(tuple, i["cells"])): i["equipment_id"] for i in inside["equipment"]}
        self.assertEqual(equipment[((3, 3), (4, 2), (4, 3))], 140407)
        self.assertEqual(equipment[((5, 2), (6, 1), (6, 2))], 140407)
        self.assertEqual(equipment[((5, 3),)], 140401)
        self.assertTrue({140405, 140808}.isdisjoint(equipment.values()))
        self.assertEqual(len(equipment), 12)
        search = inside["grouping"]["field_search"]
        self.assertIn((4, 3), search["resonance_rechecks"])
        self.assertFalse(search.get("recovery_rounds"))

        from component.common.evidence import read_number

        image = cv2.cvtColor(read_image(REPOSITORY / "Screenshot" / name), cv2.COLOR_BGR2RGB)
        with patch("component.equipment_identify.field_grouping.read_number", side_effect=lambda tile, catalog, **_: read_number(tile, catalog)):
            missing = recognize(image, self.catalog)
        self.assertEqual(missing["verification"]["equipment_status"], "partial")
        self.assertIn((5, 3), missing["inside"]["grouping"]["unexplained"])
        self.assertTrue({140405, 140808}.isdisjoint(i["equipment_id"] for i in missing["inside"]["equipment"]))

    def test_field_collision_matches_one_cell_and_recovers_red_square(self):
        """已定占格的同字段红装只复核一格，发光的四格鼎不能拆开。

        < Last Update @ 2026-12-01 15:30:20 >

        CHANGELOG
            - 2026-12-01 核对跨品阶字段选择与新截图右下方的食为天鼎。
        """
        from component.equipment_identify import field_grouping

        for name, key, equipment_id, size, art_count in (
            ("20260915c.jpg", (4, 6), 140403, 3, 3),
            ("capture-5f8f70bde70088951861dfec83a1b706d241e6503f61eef6c2f131f86c79d5f3.jpg",
             (5, 6), 250403, 4, 4),
        ):
            with self.subTest(name=name):
                with patch.object(field_grouping, "art_cell_errors", wraps=field_grouping.art_cell_errors) as compare:
                    result = self.screenshot(name)
                # 每件两个候选，识别和校核各做一次，始终只比较一个位置。
                self.assertEqual(compare.call_count, art_count * 4)
                self.assertTrue(all(len(call.kwargs["keys"]) == 1 for call in compare.call_args_list))
                self.assertEqual(result["verification"]["status"], "pass")
                self.assertEqual(validate(result, self.catalog)["status"], "pass")
                equipment = result["inside"]["equipment"]
                target = next(item for item in equipment if list(key) in item["cells"])
                self.assertEqual((target["equipment_id"], len(target["cells"])), (equipment_id, size))
                localized = [item for item in equipment if item["identity_method"] == "single_cell_art"]
                self.assertEqual(len(localized), art_count)
                self.assertTrue(all(len(item["art_cells"]) == 1 for item in localized))

    def test_attribute_start_can_be_selected_from_close_scores(self):
        """属性难区分时，首格也参与棋盘覆盖排序。

        < Last Update @ 2026-12-01 16:38:22 >

        CHANGELOG
            - 2026-12-01 覆盖真实首格属性分差不足但全盘可自洽的截图。
        """
        from component import board_recognition

        for name, expected_count, expected in (
            ("20261103_qq_1542c42ebbeb6f58.jpg", 11, {(2, 1): 130504}),
            ("20261103_qq_4e1c2fc3a40e817f.jpg", 11, {(2, 1): 130504, (2, 4): 130501}),
            ("2df786d073a7ec5a1dc8ab18543a9694_720.jpg", 13, {(1, 1): 140502, (2, 4): 140507}),
        ):
            with self.subTest(name=name):
                path = REPOSITORY / "Screenshot" / name
                if not path.is_file():
                    self.skipTest(f"缺少截图 {name}")
                image = cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB)
                board = board_recognition.recognize(image, self.catalog)
                with patch.object(self.catalog, "art", side_effect=AssertionError("属性首格不应触发装备原画")):
                    inside = equipment_identify.identify(image, board, self.catalog)
                    result = {"board": board, "inside": inside, "outside": {"equipment": [], "reasons": []},
                              "image": {"width": image.shape[1], "height": image.shape[0]}}
                    self.assertEqual(validate(result, self.catalog, image)["status"], "pass")
                items = {tuple(item["attribute_cell"]): item for item in inside["equipment"]}
                self.assertEqual(len(items), expected_count)
                self.assertEqual({key: items[key]["equipment_id"] for key in expected}, expected)
                if name.startswith("20261103"):
                    self.assertEqual(items[(2, 1)]["field_matches"]["element"], "土")
                    self.assertEqual(items[(2, 1)]["cells"], [[2, 1], [2, 2], [3, 1], [4, 1]])

    def test_equipment_template_cache_survives_new_catalog_and_rebuilds(self):
        """从 PNG 建立二进制缓存，校验跨实例精确读回及损坏后重建。

        < Last Update @ 2026-11-30 16:03:26 >

        CHANGELOG
            - 2026-11-30 核对缓存读回、像素等价和损坏后的重建。
        """
        document = json.loads(DEFAULT_CATALOG.read_bytes())
        families = [family for family in document["equipment"]
                    if any(grade["id"] in (150703, 250703) for grade in family["grades"])]
        red_grades = [grade for family in families for grade in family["grades"]]
        grade = red_grades[0]
        document["equipment"] = [document["equipment"][0], *families]
        with TemporaryDirectory() as directory, patch.object(Catalog, "read", self.catalog.read):
            root = Path(directory)
            (root / "images").mkdir()
            for red in red_grades:
                for cell in red["images"]["main"]["cells"]:
                    copyfile(DEFAULT_CATALOG.parent / cell["path"], root / cell["path"])
            manifest = root / "catalog.json"
            manifest.write_text(json.dumps(document), encoding="utf-8")

            first = Catalog(manifest)
            expected = first._compose_art(grade)
            with patch.object(first, "_compose_art", wraps=first._compose_art) as compose:
                template = first.art(grade["id"])
                self.assertEqual({call.args[0]["id"] for call in compose.call_args_list}, {150703, 250703})
            cached, = (root / ".local").glob("art-*.npy")
            self.assertEqual(template.keys(), expected.keys())
            for key in template:
                np.testing.assert_array_equal(template[key][0], expected[key][0])
                np.testing.assert_array_equal(template[key][1], expected[key][1])

            # 一个初始目录只在确认缓存完全落盘后才公开模板。
            reopened = Catalog(manifest)
            with patch.object(reopened, "_compose_art", side_effect=AssertionError("不应再解码原画")):
                loaded = reopened.art(grade["id"])
                self.assertEqual(loaded.keys(), expected.keys())
                for key in loaded:
                    np.testing.assert_array_equal(loaded[key][0], expected[key][0])
                    np.testing.assert_array_equal(loaded[key][1], expected[key][1])

            corrupt = cached.with_suffix(".broken")
            corrupt.write_bytes(b"invalid NumPy data")
            corrupt.replace(cached)
            rebuilt = Catalog(manifest).art(grade["id"])
            self.assertGreater(cached.stat().st_size, 100)
            self.assertEqual(rebuilt.keys(), expected.keys())
            for key in rebuilt:
                np.testing.assert_array_equal(rebuilt[key][0], expected[key][0])
                np.testing.assert_array_equal(rebuilt[key][1], expected[key][1])

    def test_optimization_keeps_flat_and_expandable_cells_blocked(self):
        """从实际截图识别两种锁格，并核对两个优化模式的输出坐标。

        < Last Update @ 2026-11-30 15:39:24 >

        CHANGELOG
            - 2026-11-30 覆盖两类锁格、两种搜索和旧识别结果。
        """
        catalog = read_json(DEFAULT_CATALOG)
        locked = {(row, 7) for row in range(2, 7)}
        for name, subtype, available in (
            ("20260914b.jpg", "expandable", {(5, 3), (5, 5)}),
            ("20260914c.jpg", "unavailable", {(4, 5), (5, 5)}),
        ):
            with self.subTest(name=name):
                recognition = self.screenshot(name)
                board = recognition["board"]["cells"]
                for mode in ("quick", "deep"):
                    result = optimize(recognition, catalog, mode, "resonance", .05, 1)
                    self.assertEqual(result["board"]["available_cells"], 37)
                    for layout in (result["before"], result["after"]):
                        self.assertTrue(all(layout["grid"][r - 1][c - 1] == "#" for r, c in locked))
                        occupied = {tuple(cell) for item in layout["placements"] for cell in item["cells"]}
                        self.assertTrue(locked.isdisjoint(occupied), locked & occupied)
                self.assertEqual({(c["row"], c["col"]) for c in board if c["state"] == "available_empty"}, available)
                self.assertEqual({(c["row"], c["col"]) for c in board if c["subtype"] == subtype}, locked)
                del recognition["board"]["cell_state_version"]
                for cell in board:
                    if cell["subtype"] in ("available_empty", "unavailable"):
                        old_state = "unavailable" if cell["state"] == "available_empty" else "available_empty"
                        cell.update(state=old_state, subtype=old_state, available=old_state == "available_empty")
                legacy_result = optimize(recognition, catalog, "quick", "resonance", .05, 1)
                legacy_grid = legacy_result["after"]["grid"]
                self.assertEqual({(r, c) for r, row in enumerate(legacy_grid, 1)
                                  for c, state in enumerate(row, 1) if state == "#"}, locked)

    def test_covered_equipment_cell_keeps_occupied_state(self):
        """低置信度格保留占用状态，参与装备分组。

        < Last Update @ 2026-11-28 18:18:00 >

        CHANGELOG
            - 2026-11-28 回归被撼地震魄锤原画覆盖的末格。
        """
        result = self.screenshot("20260919_qq_2fc80b3807540a0e.jpg")
        self.assertEqual(result["board"]["status"], "ok")
        cell = next(cell for cell in result["board"]["cells"] if (cell["row"], cell["col"]) == (3, 1))
        self.assertEqual(cell["state"], "occupied")
        self.assertTrue(cell["state_low_confidence"])
        item = next(item for item in result["inside"]["equipment"] if [3, 1] in item["cells"])
        self.assertEqual(item["equipment_id"], 120504)
        self.assertEqual(item["cells"], [[1, 1], [1, 2], [2, 1], [3, 1]])

    def test_glowing_red_equipment_and_split_verification(self):
        """完整五格可用可见原画确认，拆分后占格全覆盖仍须复核。

        < Last Update @ 2026-11-28 22:47:30 >

        CHANGELOG
            - 2026-11-28 回归巨灵擎天被拆成一格与四格的问题。
        """
        result = self.screenshot("08abf0ddab94dcdf5f87f73f55ed7751_720.jpg")
        self.assertEqual(result["verification"]["equipment_status"], "pass")
        inside = result["inside"]
        item = next(item for item in inside["equipment"] if [3, 6] in item["cells"])
        self.assertEqual(item["equipment_id"], 150806)
        self.assertEqual(item["cells"], [[3, 6], [4, 5], [4, 6], [5, 5], [5, 6]])

        fragments = []
        fragment_owners = {}
        for number, (keys, cells) in enumerate(((item["cells"][:1], item["cell_geometry"][:1]),
                                                (item["cells"][1:], item["cell_geometry"][1:])), 1):
            instance = f"split-{number}"
            fragments.append(dict(item, instance_id=instance, equipment_id=None, metadata=None,
                                  group_supported=False, cells=keys, cell_geometry=cells,
                                  shape=[list(key) for key in normalize(keys)]))
            fragment_owners.update(dict.fromkeys(map(tuple, keys), instance))
        owners = [dict(cell, instance_id=fragment_owners.get((cell["row"], cell["col"]), cell["instance_id"]))
                  for cell in inside["cell_ownership"]]
        split = dict(result, inside=dict(inside, cell_ownership=owners,
                     equipment=[entry for entry in inside["equipment"] if entry is not item] + fragments))
        report = validate(split, self.catalog)
        self.assertEqual(report["structural_status"], "pass")
        self.assertEqual(report["equipment_status"], "partial")
        self.assertEqual(report["status"], "partial")
        self.assertEqual({issue["instance_id"] for issue in report["equipment_issues"]}, set(fragment_owners.values()))

        same_shape_id = 250804
        wrong = dict(item, equipment_id=same_shape_id, metadata=self.catalog.metadata(same_shape_id),
                     identity_method="fields_and_art",
                     candidates=[{"equipment_id": same_shape_id, "art_rmse": 20.}])
        wrong_art = dict(result, inside=dict(inside, equipment=[wrong if entry is item else entry
                                                                for entry in inside["equipment"]]))
        path = REPOSITORY / "Screenshot" / "08abf0ddab94dcdf5f87f73f55ed7751_720.jpg"
        image = cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB)
        report = validate(wrong_art, self.catalog, image)
        self.assertEqual(report["structural_status"], "pass")
        self.assertEqual([issue["reason"] for issue in report["equipment_issues"]], ["EQUIPMENT_ART_UNVERIFIED"])

    def test_ambiguous_resonance_uses_catalog_candidate_evidence(self):
        """独立共鸣有歧义时由覆盖、底色与数值候选确认阶级。

        < Last Update @ 2026-12-01 15:30:20 >

        CHANGELOG
            - 2026-12-01 共鸣和底色参与覆盖，无需读取装备原画。
            - 2026-11-29 回归右上蓝色雷灵珠的配置 ID。
        """
        result = self.screenshot("20260914c.jpg")
        self.assertEqual(len(result["inside"]["equipment"]), 11)
        item = next(item for item in result["inside"]["equipment"] if item["cells"] == [[1, 7]])
        self.assertEqual(item["equipment_id"], 120601)
        self.assertEqual(item["identity_method"], "fields_and_seams")
        self.assertEqual(item["resonance"], {"observed": None, "catalog": 4})
        self.assertEqual(item["field_matches"]["resonance"], 4)
        self.assertEqual(item["compatible_ids"], [120601])
        self.assertEqual(result["verification"]["equipment_status"], "pass")

    def test_unexplained_spear_is_rechecked_and_joined(self):
        """左下两格蕴金枪由合法占格和字段共同确认。

        < Last Update @ 2026-12-01 15:30:20 >

        CHANGELOG
            - 2026-12-01 用字段覆盖核对完整的左下两格。
            - 2026-11-29 回归左下角蕴金枪的分组和重试记录。
        """
        result = self.screenshot("20261021_qq_a6ac61c07739cced.jpg")
        inside = result["inside"]
        matches = [item for item in inside["equipment"] if [5, 1] in item["cells"] or [6, 1] in item["cells"]]
        self.assertEqual([(item["cells"], item["equipment_id"]) for item in matches], [([[5, 1], [6, 1]], 140109)])
        self.assertEqual(matches[0]["identity_method"], "fields_and_seams")
        self.assertEqual(inside["grouping"]["unexplained"], [])
        self.assertIn(((5, 1), (6, 1)), inside["grouping"]["fields_confirmed"])

    def test_ice_hammer_and_missing_seams(self):
        """角标可解释断开的格缝，末格被遮掉时保留未解释的占格。

        < Last Update @ 2026-12-05 02:26:22 >

        CHANGELOG
            - 2026-12-05 断缝重试和校核全程禁用非红装原画。
        """
        name = "20261027_qq_c2024b56b8c1dc4f.jpg"
        result = self.screenshot(name)
        keys = [[1, 1], [1, 2], [2, 1], [3, 1]]
        item = next(item for item in result["inside"]["equipment"] if [1, 1] in item["cells"])
        self.assertEqual((item["cells"], item["equipment_id"]), (keys, 130308))
        self.assertEqual(item["identity_method"], "fields_and_seams")

        board = result["board"]
        image = cv2.cvtColor(read_image(REPOSITORY / "Screenshot" / name), cv2.COLOR_BGR2RGB)
        for gap in board["gap_segments"]:
            left, top, right, bottom = pixel_box(gap["bounds"])
            image[top:bottom, left:right] = self.catalog.board_rgb
        local_board = dict(board, cells=[
            cell if [cell["row"], cell["col"]] in keys else dict(cell, state="unavailable", available=False)
            for cell in board["cells"]])
        with patch.object(self.catalog, "art", side_effect=AssertionError("断缝重试不得读取装备原画")):
            inside = equipment_identify.identify(image, local_board, self.catalog)
            self.assertEqual([(i["cells"], i["equipment_id"]) for i in inside["equipment"]], [(keys, 130308)])
            self.assertTrue(inside["grouping"]["field_search"]["field_recovery_search"]["full_covers"])
            self.assertFalse(inside["equipment"][0]["art_cells"])
            local_result = {"board": local_board, "inside": inside, "outside": {"equipment": [], "reasons": []},
                            "image": {"width": image.shape[1], "height": image.shape[0]}}
            self.assertEqual(validate(local_result, self.catalog, image)["status"], "pass")
            self.assertEqual(validate(local_result, self.catalog)["status"], "pass")

            end = next(cell for cell in local_board["cells"] if [cell["row"], cell["col"]] == keys[-1])
            left, top, right, bottom = pixel_box(end["bounds"])
            width, height = right - left, bottom - top
            image[top:top + round(height * 19 / 64), left + round(width * 45 / 64):right] = self.catalog.board_rgb
            image[top + round(height * 45 / 64):bottom, left + round(width * 45 / 64):right] = self.catalog.board_rgb
            hidden = equipment_identify.identify(image, local_board, self.catalog)
            self.assertEqual(hidden["status"], "partial")
            self.assertEqual(hidden["grouping"]["unexplained"], list(map(tuple, sorted(keys))))

    def test_glow_across_empty_cell_and_neighboring_equipment(self):
        """火光下仍保留旋涡空格和相邻独立装备，红鼎按露出的原画确认。

        < Last Update @ 2026-11-30 15:39:24 >

        CHANGELOG
            - 2026-11-30 核对受光旋涡格可用且保持空置。
            - 2026-11-29 覆盖红鼎受光格及相邻旋涡格。
        """
        result = self.screenshot("20261103_qq_50d6c8259e3af288.jpg")
        cell = next(c for c in result["board"]["cells"] if (c["row"], c["col"]) == (5, 3))
        self.assertEqual((cell["state"], cell["subtype"]), ("available_empty", "available_empty"))
        pots = [i["cells"] for i in result["inside"]["equipment"] if i["equipment_id"] == 250403]
        self.assertEqual(pots, [[[5, 1], [5, 2], [6, 1], [6, 2]], [[5, 6], [5, 7], [6, 6], [6, 7]]])
        self.assertFalse(result["inside"]["grouping"]["unexplained"])

    def test_awakened_art_does_not_claim_neighboring_swirl_cell(self):
        """保留被觉醒光效照亮的旋涡格，并用完整五格识别红装。

        < Last Update @ 2026-12-05 02:17:51 >

        CHANGELOG
            - 2026-12-05 对照相同坐标真正有红装的截图。
        """
        glowing = self.screenshot(
            "capture-9764d459e751aaa11f87608bb6ac1c42b67d86cc13ce7ba2d883257930837ac9.jpg"
        )
        occupied = self.screenshot(
            "capture-a9e514b2a1a6cd5460e54ba7b07dc4a73630bb16070de01ca9b912813c1ad042.jpg"
        )
        for result, expected in ((glowing, "available_empty"), (occupied, "occupied")):
            self.assertEqual(result["verification"]["status"], "pass")
            states = {(c["row"], c["col"]): c["state"] for c in result["board"]["cells"]}
            self.assertEqual([states[row, 3] for row in range(1, 4)], [expected] * 3)
        equipment = glowing["inside"]["equipment"]
        self.assertEqual(len(equipment), 12)
        target = next(item for item in equipment if [1, 4] in item["cells"])
        self.assertEqual(target["equipment_id"], 250404)
        self.assertEqual(target["cells"], [[1, 4], [2, 4], [3, 4], [4, 3], [4, 4]])
        self.assertEqual(target["awakening"]["level"], 2)
        self.assertFalse(glowing["inside"]["grouping"]["recovered"])

    def test_field_recheck_cannot_supply_conflicting_field_values(self):
        """即使棋盘误报已部署，回查也不能用缺失或矛盾角标凑覆盖。

        < Last Update @ 2026-12-05 02:17:51 >

        CHANGELOG
            - 2026-12-05 独立检查误报占格进入字段覆盖时的候选约束。
        """
        from component import board_recognition

        path = REPOSITORY / "Screenshot" / (
            "capture-9764d459e751aaa11f87608bb6ac1c42b67d86cc13ce7ba2d883257930837ac9.jpg"
        )
        if not path.is_file():
            self.skipTest(f"缺少截图 {path.name}")
        image = cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB)
        board = board_recognition.recognize(image, self.catalog)
        cell = next(c for c in board["cells"] if (c["row"], c["col"]) == (2, 3))
        cell.update(state="occupied", subtype=None)
        inside = equipment_identify.identify(image, board, self.catalog)
        self.assertTrue({120103, 130407}.isdisjoint(i["equipment_id"] for i in inside["equipment"]))

    def test_native_awakening_in_artwork_and_on_flame(self):
        """同一红装的红色纹路记为零，真正的细数字从末格原像素读出。

        < Last Update @ 2026-11-29 12:08:02 >

        CHANGELOG
            - 2026-11-29 以实图核对无火苗、细数字及四级火苗。
        """
        for name, instance, level in (("20261017a.jpg", "I002", 0),
                                      ("20261023_qq_bbc85e0dbdfc5077.jpg", "I002", 1),
                                      ("20261029_qq_21f00393209b1243.jpg", "O001", 1),
                                      ("douqiang-261116.jpg", "I001", 4)):
            with self.subTest(name=name):
                result = self.screenshot(name)
                region = "inside" if instance.startswith("I") else "outside"
                item = next(i for i in result[region]["equipment"] if i["instance_id"] == instance)
                awakening = item["awakening"]
                self.assertEqual(awakening["level"], level)
                self.assertEqual(awakening["status"], "recognized" if level else "absent")
                l, t, r, b = pixel_box(item["cell_geometry"][-1]["bounds"])
                self.assertEqual(awakening["cell_size_px"], [r-l, b-t])

    def test_ignore_non_red_flame(self):
        """常规装备上的显示火苗不会成为觉醒读数。

        < Last Update @ 2026-11-29 17:56:00 >

        CHANGELOG
            - 2026-11-29 复核原图有绿色火苗的橙色欢愉短匕。
        """
        result = self.screenshot("022289013a9aac5a8cdc1138425c4621.jpeg")
        item = next(i for i in result["inside"]["equipment"] if i["instance_id"] == "I012")
        self.assertEqual(item["equipment_id"], 140705)
        self.assertEqual((item["awakening"]["status"], item["awakening"]["level"]), ("not_applicable", 0))

    def test_native_flame_without_digit_and_level_five(self):
        """有火苗但缺少数字时保留未知；补入 APK 字形后读回五级。

        < Last Update @ 2026-11-29 12:08:02 >

        CHANGELOG
            - 2026-11-29 同一火苗底图上单独检验未知与五级。
        """
        sprite = self.catalog.awakening["5"]
        for size in (60, 103, 174):
            with self.subTest(size=size):
                cell = np.full((size, size, 3), 100, dtype=np.uint8)
                width = round(size * .32)
                height = round(width * sprite.shape[0] / sprite.shape[1])
                flame = cv2.resize(sprite, (width, height), interpolation=cv2.INTER_AREA)
                alpha = flame[:, :, 3:] / 255
                top = round(.17 * size)
                cell[top:top+height, -width:] = np.rint(alpha * flame[:, :, :3] + (1-alpha) * 100)
                reading = read_awakening(cell, self.catalog)
                self.assertEqual((reading["status"], reading["level"]), ("unknown", None))

                template = self.catalog.digits["awakening"]["5"]
                height = round(.15 * size)
                width = round(height * template.shape[1] / template.shape[0])
                ink = cv2.resize(template, (width, height), interpolation=cv2.INTER_AREA) >= .5
                left, top = round(.85 * size - width/2), round(.52 * size - height/2)
                cell[top:top+height, left:left+width][ink] = 255
                self.assertEqual(read_awakening(cell, self.catalog)["level"], 5)

    def test_ambiguous_type_and_partial_art_confirm_full_banner(self):
        """幡和锤的角标难以独立区分时，保留多候选确认五格红幡。

        < Last Update @ 2026-12-01 15:30:20 >

        CHANGELOG
            - 2026-12-01 用候选类别参与覆盖，核对完整五格。
            - 2026-11-29 回归五雷号令错误拆成四组的截图。
        """
        result = self.screenshot("20261031_qq_f91773731e68dc9f.jpg")
        inside = result["inside"]
        item = next(item for item in inside["equipment"] if [4, 5] in item["cells"])
        self.assertEqual(item["cells"], [[4, 5], [4, 6], [5, 5], [5, 6], [6, 5]])
        self.assertEqual(item["equipment_id"], 150608)
        self.assertEqual(item["identity_method"], "fields_and_seams")
        self.assertIsNone(item["observed"]["type"]["value"])
        self.assertEqual(item["field_matches"]["type"], "幡")
        self.assertEqual(item["metadata"]["type"], "幡")
        self.assertEqual(inside["grouping"]["unexplained"], [])

    def test_evil_spear_recovery_and_red_art_disambiguation(self):
        """核对紫色邪枪占格和两件煞魔血叉的单格原画识别。

        < Last Update @ 2026-12-01 16:38:22 >

        CHANGELOG
            - 2026-12-01 允许原画纹理产生的伪首格落选，红枪只比较单格。
            - 2026-11-28 用正式补齐的两种主图区分煞魔血叉和八风箕伯。
            - 2026-11-27 覆盖上一轮全量测试的首错图。
        """
        result = self.screenshot("022289013a9aac5a8cdc1138425c4621.jpeg")
        items = result["inside"]["equipment"]
        spear = next(item for item in items if item["cells"] == [[4, 6], [5, 6]])
        self.assertEqual(spear["equipment_id"], 130702)
        self.assertEqual(spear["resonance"], {"observed": 12, "catalog": 12})
        self.assertEqual(spear["metadata"]["stats"].keys(), {"攻击力", "生命值", "防御"})
        for col in (1, 3):
            cells = [[row, col] for row in range(2, 6)]
            red_spear = next(item for item in items if item["cells"] == cells)
            self.assertEqual(red_spear["equipment_id"], 150703)
            self.assertEqual(set(red_spear["compatible_ids"]), {150703, 250703})
            self.assertEqual(red_spear["identity_method"], "single_cell_art")
            self.assertEqual(len(red_spear["art_cells"]), 1)

    def test_element_marker_ranks_earth_ahead_of_fire(self):
        """压缩截图中的土属性在色差匹配后仍可参与格形确认。

        < Last Update @ 2026-12-03 01:01:24 >

        CHANGELOG
            - 2026-12-03 回归土和火模板接近时的属性读数。
        """
        path = REPOSITORY / "Screenshot" / "20260919_qq_8722a4fde22ddeb3.jpg"
        if not path.is_file():
            self.skipTest(f"缺少截图 {path.name}")
        image = cv2.cvtColor(read_image(path), cv2.COLOR_BGR2RGB)
        cell = {"bounds": dict(left=328, top=326, right=431, bottom=428)}
        result = read_marker(tile_image(image, cell), self.catalog, "element")
        self.assertEqual(result["value"], "土")
        self.assertGreater(result["scores"]["土"], result["scores"]["火"])

    def test_outside_fixed_pitch_confirms_unique_fields_without_art(self):
        """固定格距下，同形不同字段的上方装备直接确认。

        < Last Update @ 2026-12-03 01:38:00 >

        CHANGELOG
            - 2026-12-03 直认与独立校核均无需原画，校核拒绝被移动的单元格。
        """
        name = "capture-d09da669861cd1d01d8fcd236a546a53a751ce588e1ec7e8ddf3b9d78a97bf82.jpg"
        result = self.screenshot(name)
        image = cv2.cvtColor(read_image(REPOSITORY / "Screenshot" / name), cv2.COLOR_BGR2RGB)
        self.assertEqual(validate(json.loads(json.dumps(result)), self.catalog, image)["status"], "pass")
        with patch.object(self.catalog, "art", side_effect=AssertionError("唯一字段无需盘外原画")):
            outside = equipment_outside.identify(image, result["board"], self.catalog, result["inside"])
            self.assertEqual(equipment_outside.unverified_items(outside["equipment"], image, result["board"],
                                                                result["inside"], self.catalog), [])
        items = {item["equipment_id"]: item for item in outside["equipment"]}
        self.assertEqual(set(items), {120407, 130408})
        self.assertEqual(outside["unexplained_anchors"], [])
        for item in items.values():
            self.assertEqual(item["identity_method"], "outside_fields")
            self.assertEqual(item["art_cells"], [])
        item = items[130408]
        bounds = item["cell_geometry"][-1]["bounds"]
        bounds.update(top=bounds["top"]+.5, bottom=bounds["bottom"]+.5)
        self.assertEqual(equipment_outside.unverified_items([item], image, result["board"],
                                                            result["inside"], self.catalog), [item["instance_id"]])

    def test_outside_ambiguous_red_identity_uses_one_cell(self):
        """上方同字段红装只需要一个判别格。

        < Last Update @ 2026-12-03 01:38:00 >

        CHANGELOG
            - 2026-12-03 保留同形红装的身份和实际原画匹配格。
        """
        result = self.screenshot("20260926_qq_6f725c2a06765b84.jpg")
        item = next(item for item in result["outside"]["equipment"] if item["equipment_id"] == 250203)
        self.assertCountEqual(item["compatible_ids"], [150203, 250203])
        self.assertEqual(item["identity_method"], "outside_single_cell_art")
        self.assertEqual(len(item["art_cells"]), 1)

    def test_outside_character_head_is_not_an_equipment_marker(self):
        """人物头部的局部底色不应产生额外待复核装备。

        < Last Update @ 2026-11-29 11:16:17 >

        CHANGELOG
            - 2026-11-29 使用真实截图及孤立角标、遮住原画的对照检验复核规则。
        """
        name = "20260919_qq_28430c2230fdc2c0.jpg"
        result = self.screenshot(name)
        outside = result["outside"]
        self.assertEqual([item["equipment_id"] for item in outside["equipment"]], [120502])
        self.assertEqual(outside["unexplained_anchors"], [])
        image = cv2.cvtColor(read_image(REPOSITORY / "Screenshot" / name), cv2.COLOR_BGR2RGB)
        top, bottom = (outside["search_bounds"][side] for side in ("top", "bottom"))
        board = result["board"]
        markers, _ = equipment_outside.find_anchors(image, top, bottom, board["board"], self.catalog)
        true_marker = next(m for m in markers if m["label"] == "土" and m["bounds"][0] > 300)
        l, t, r, b = pixel_box(true_marker["bounds"])
        isolated = image.copy()
        isolated[520:520+b-t, 195:195+r-l] = image[t:b, l:r]
        markers, _ = equipment_outside.find_anchors(isolated, top, bottom, board["board"], self.catalog)
        self.assertTrue(any(m["label"] == "土" and abs(m["bounds"][0]-195) < 3 for m in markers))
        result = equipment_outside.identify(isolated, board, self.catalog)
        self.assertEqual(result["unexplained_anchors"], [])
        self.assertEqual([item["equipment_id"] for item in result["equipment"]], [120502])

        # 保留真实底板、首格字形和末格数字，遮住中间装备原画。
        obscured = image.copy()
        for index, cell in enumerate(outside["equipment"][0]["cell_geometry"]):
            l, t, r, b = pixel_box(cell["bounds"])
            tile = obscured[t:b, l:r]
            original = image[t:b, l:r]
            height, width = tile.shape[:2]
            tile[height//8:-height//8, width//8:-width//8] = [40, 180, 100]
            if index == 0:
                tile[:height*2//3, :width//3] = original[:height*2//3, :width//3]
            else:
                tile[-height//3:, -width//3:] = original[-height//3:, -width//3:]
        result = equipment_outside.identify(obscured, board, self.catalog)
        self.assertEqual([m["label"] for m in result["unexplained_anchors"]], ["土"])
        self.assertFalse(result["equipment"])

    def test_outside_red_hammer_with_covered_first_cell(self):
        """首格红底被锤头遮住时，角标与整件五格原画仍可互证。

        < Last Update @ 2026-11-29 11:16:17 >

        CHANGELOG
            - 2026-11-29 核对十方大山的五格、共鸣及配置 ID。
        """
        result = self.screenshot("20261029_qq_21f00393209b1243.jpg")
        outside = result["outside"]
        self.assertCountEqual([item["equipment_id"] for item in outside["equipment"]],
                              [150504, 140501, 140501, 120501])
        hammer = next(item for item in outside["equipment"] if item["equipment_id"] == 150504)
        self.assertEqual(len(hammer["cells"]), 5)
        self.assertEqual(hammer["resonance"]["observed"], 64)
        self.assertFalse(outside["unexplained_bases"])

    def test_outside_elder_background_has_no_equipment_footprint(self):
        """用真实误报投影检验粗搜后的共鸣圆标和外沿。

        < Last Update @ 2026-12-03 01:23:00 >

        CHANGELOG
            - 2026-12-03 长老选择区的背景不得确认成三格装备。
        """
        name = "20260922_qq_06ef2ee3184c0ebb.jpg"
        result = self.screenshot(name)
        items = result["outside"]["equipment"]
        self.assertEqual([item["equipment_id"] for item in items], [120303])
        image = cv2.cvtColor(read_image(REPOSITORY / "Screenshot" / name), cv2.COLOR_BGR2RGB)
        cells = [
            {"row": row, "col": col, "bounds": dict(zip(("left", "top", "right", "bottom"), box))}
            for (row, col), box in zip(
                ((1, 2), (2, 1), (2, 2)),
                ((147, 553, 251, 656), (42, 658, 145, 760), (147, 658, 251, 760)),
                strict=True)
        ]
        sampling = equipment_outside.Sampling(image, self.catalog)
        self.assertFalse(sampling.resonance_present(cells[-1]))
        self.assertFalse(sampling.outline_supported(cells, "purple"))
        real_cells = items[0]["cell_geometry"]
        self.assertTrue(sampling.resonance_present(real_cells[-1]))
        self.assertTrue(sampling.outline_supported(real_cells, "blue"))

    def test_independent_outside_items(self):
        """同一张截图上方两件装备独立定位，并返回各自配置 ID。

        < Last Update @ 2026-11-29 01:34:08 >

        CHANGELOG
            - 2026-11-29 核对上方装备使用独立裁片及分隔线下的目标坐标。
            - 2026-11-27 覆盖横件和凹形装备并存。
        """
        result = self.screenshot("20260914d.jpg")
        items = result["outside"]["equipment"]
        self.assertEqual({item["equipment_id"] for item in items}, {140604, 140609})
        self.assertEqual(len(items), 2)
        self.assertEqual({len(item["cells"]) for item in items}, {2, 4})

        image = cv2.cvtColor(read_image(REPOSITORY / "Screenshot" / "20260914d.jpg"), cv2.COLOR_BGR2RGB)
        picture, layout = render_equipment_explosion(image, result)
        rendered = {o["id"]: o for o in layout["objects"] if o["region"] == "outside"}
        self.assertEqual(set(rendered), {item["instance_id"] for item in items})
        for item in items:
            obj = rendered[item["instance_id"]]
            dx, dy = obj["translation"]
            cells = [part["source_pixels"] for part in obj["parts"] if part["kind"] == "cell"]
            self.assertEqual(sorted(map(tuple, cells)), sorted(pixel_box(c["bounds"]) for c in item["cell_geometry"]))
            for part in obj["parts"]:
                l, t, r, b = part["source_pixels"]
                self.assertGreater(t + dy, layout["divider_y"])
                np.testing.assert_array_equal(image[t:b, l:r], picture[t+dy:b+dy, l+dx:r+dx])

    def test_outside_art_tolerance_with_complete_markers(self):
        """核验浮动位置造成的原画残差及蓝紫同形装备的区分。

        < Last Update @ 2026-11-27 19:44:32 >

        CHANGELOG
            - 2026-11-27 回归水系四件上方装备。
        """
        result = self.screenshot("20260912a.jpg")
        items = result["outside"]["equipment"]
        self.assertEqual(len(items), 4)
        self.assertEqual({item["equipment_id"] for item in items}, {120302, 130302, 130306, 140309})

    def test_identical_fields_require_image_evidence(self):
        """同格形同角标时以逐格主图区分，缺一候选图时保留歧义。

        < Last Update @ 2026-11-27 19:44:32 >

        CHANGELOG
            - 2026-11-27 用合成对照覆盖当前红装素材缺包的分支。
        """
        catalog = Catalog()
        first_id, second_id = 150703, 250703
        family, grade = catalog.entries[first_id]
        shape = tuple(map(tuple, family["cells"]))
        main = {"status": "ok"}
        catalog.shapes = {shape: [first_id, second_id]}
        catalog.entries = {identifier: (family, {**grade, "id": identifier, "images": {"main": main.copy()}})
                           for identifier in (first_id, second_id)}
        alpha = np.ones((TILE, TILE), dtype=np.float32)
        first = np.full((TILE, TILE, 3), 50, dtype=np.float32)
        second = np.full((TILE, TILE, 3), 175, dtype=np.float32)
        artwork = {first_id: dict.fromkeys(shape, (first, alpha)), second_id: dict.fromkeys(shape, (second, alpha))}
        tiles = dict.fromkeys(shape, first.astype(np.uint8))
        with patch.object(catalog, "art", side_effect=artwork.get) as read_art:
            confirmed = single_cell_identity(tiles, catalog, [first_id, second_id])
            self.assertEqual(confirmed[0], first_id)
            self.assertEqual(len(confirmed[1]), 1)
            self.assertEqual(read_art.call_count, 2)
            artwork[second_id] = {}
            self.assertIsNone(single_cell_identity(tiles, catalog, [first_id, second_id]))

            for updated in ({**family, "kind": "regular"}, {**family, "element": "金"}):
                catalog.entries[second_id] = (updated, grade)
                read_art.reset_mock()
                self.assertIsNone(single_cell_identity(tiles, catalog, [first_id, second_id]))
                read_art.assert_not_called()
