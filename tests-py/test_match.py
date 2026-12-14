"""步骤解析 / 锚点匹配 / 预期解析（标准库 unittest）。"""
import unittest

from aatpy.core.annotate import build_html, png_size
from aatpy.core.fill import expected_to_assert
from aatpy.core.match import match, parse_step

ANCHORS = [
    {"id": "anchor-p-1", "role": "button", "name": "查询", "rect": {"x": 10, "y": 20, "w": 60, "h": 24}},
    {"id": "anchor-p-2", "role": "textbox", "name": "订单号", "rect": {"x": 10, "y": 60, "w": 200, "h": 24}},
    {"id": "anchor-p-3", "role": "button", "name": "查询", "rect": {"x": 300, "y": 60, "w": 60, "h": 24}},
    {"id": "anchor-p-4", "role": "button", "name": "翻页下一页", "rect": {"x": 10, "y": 200, "w": 60, "h": 24}},
]


class ParseStepTest(unittest.TestCase):
    def test_click(self):
        self.assertEqual(parse_step("点击「查询」"), {"action": "click", "target": "查询", "value": ""})

    def test_fill_does_not_mistake_输入框_for_verb(self):
        got = parse_step("在订单号输入框输入 DD2026110801")
        self.assertEqual(got["action"], "fill")
        self.assertEqual(got["target"], "订单号")
        self.assertEqual(got["value"], "DD2026110801")

    def test_first_verb_wins(self):
        got = parse_step("状态选择「已审批」后点击查询")
        self.assertEqual(got["action"], "select")
        self.assertEqual(got["target"], "状态")
        self.assertEqual(got["value"], "已审批")

    def test_goto(self):
        self.assertEqual(parse_step("进入「采购管理→订单列表」")["action"], "goto")

    def test_unknown_returns_empty(self):
        self.assertEqual(parse_step("等待页面稳定"), {})


class MatchTest(unittest.TestCase):
    def test_unique_exact_match(self):
        got = match("订单号", "fill", ANCHORS)
        self.assertEqual(got["status"], "matched")
        self.assertEqual(got["anchorId"], "anchor-p-2")

    def test_same_name_is_ambiguous_not_guessed(self):
        got = match("查询", "click", ANCHORS)
        self.assertEqual(got["status"], "ambiguous")
        self.assertIsNone(got["anchorId"], "同名时绝不能自己挑一个")
        self.assertEqual(len(got["candidates"]), 2)
        self.assertTrue(all(c["rect"] for c in got["candidates"]), "候选必须带位置，才能画到截图上")

    def test_role_constraint_filters(self):
        got = match("查询", "fill", ANCHORS)
        self.assertNotEqual(got["status"], "matched", "输入动作不该匹配到按钮")

    def test_missing_when_nothing_close(self):
        got = match("导出报表", "click", ANCHORS)
        self.assertIn(got["status"], ("missing", "weak"))
        self.assertIsNone(got["anchorId"])


class ExpectedTest(unittest.TestCase):
    def test_count(self):
        self.assertEqual(expected_to_assert("列表显示 10 行")["type"], "count")
        self.assertEqual(expected_to_assert("结果仅 1 行")["expected"], 1)

    def test_text(self):
        self.assertEqual(expected_to_assert("提示「订单号不能为空」")["type"], "text")

    def test_url(self):
        self.assertEqual(expected_to_assert("跳转到订单列表")["type"], "url")

    def test_unparsed(self):
        self.assertEqual(expected_to_assert("页面正常"), {})


class AnnotateTest(unittest.TestCase):
    def test_png_size_reads_ihdr(self):
        import struct, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.png"
            sig = b"\x89PNG\r\n\x1a\n"
            ihdr = b"IHDR" + struct.pack(">II", 1280, 720) + b"\x08\x06\x00\x00\x00"
            p.write_bytes(sig + struct.pack(">I", len(ihdr)) + ihdr)
            self.assertEqual(png_size(p), (1280, 720))
            self.assertEqual(png_size(Path(d) / "nope.png"), (1280, 800))

    def test_scaled_width_keeps_boxes_in_same_scale(self):
        from pathlib import Path
        html = build_html(Path("/tmp/x.png"),
                          [{"rect": {"x": 100, "y": 50, "w": 40, "h": 20}, "name": "查询", "role": "button"}],
                          "哪个？", scale=0.5, width=2000)
        self.assertIn('width="1000"', html)     # 图片按 0.5 缩放
        self.assertIn("left:50px", html)        # 框按同一比例
        self.assertIn("top:25px", html)

    def test_html_marks_each_candidate_with_number(self):
        html = build_html(__import__("pathlib").Path("/tmp/x.png"),
                          [{"rect": {"x": 5, "y": 6, "w": 20, "h": 10}, "name": "查询", "role": "button"}],
                          "哪个是「查询」？")
        self.assertIn("1. button · 查询", html)
        self.assertIn("left:5px", html)
        self.assertIn("哪个是「查询」？", html)


if __name__ == "__main__":
    unittest.main()
