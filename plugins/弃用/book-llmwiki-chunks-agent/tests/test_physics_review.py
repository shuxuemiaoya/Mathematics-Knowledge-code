import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from physics_review import review_physics


class PhysicsReviewTests(unittest.TestCase):
    def test_physical_constants_are_distinct_from_unit_conversion(self):
        review = {"cards": [], "formulas": {"LC_charge": {"nature": "物理常量", "conditions": "元电荷的SI精确值", "quantities": "e，C"}}}
        result = review_physics(review, {}, {"LC_charge": {"subtype": "formula"}}, {})
        self.assertEqual(result["formulas"]["LC_charge"]["nature"], "物理常量")

    def test_formula_scope_graph_units_and_data_origin_are_required(self):
        review = {
            "cards": [{"local_id": "LE_cart", "kind": "experiment", "title": "小车运动", "page": 36,
                       "knowledge_local_id": "LK_cart", "excerpt": "观察小车", "body": "实验记录。",
                       "purpose": "观察", "apparatus": "小车", "measurement": "时间", "processing": "描点",
                       "uncertainty": "读数偏差", "conclusion": "观察区间呈线性趋势", "data_origin": "blank",
                       "graphs": [{"x": "t", "x_unit": "s", "y": "v", "y_unit": "m/s", "meaning": "斜率为加速度"}]}],
            "formulas": {"LC_velocity": {"nature": "模型推导式", "conditions": "加速度恒定", "quantities": "速度用 m/s"}},
        }
        context = ({"LK_cart": "观察小车"}, {"LC_velocity": {"subtype": "formula"}}, {"source_scope": {"printed_pages": [36, 41]}})
        self.assertEqual(review_physics(review, *context), review)
        for field, pattern in (("conditions", "conditions"), ("y_unit", "y_unit"), ("data_origin", "数据来源")):
            with self.subTest(field=field):
                bad = copy.deepcopy(review)
                target = {"conditions": bad["formulas"]["LC_velocity"], "y_unit": bad["cards"][0]["graphs"][0],
                          "data_origin": bad["cards"][0]}[field]
                target.pop(field)
                with self.assertRaisesRegex(ValueError, pattern):
                    review_physics(bad, *context)

    def test_measured_data_requires_a_traceable_reference(self):
        card = {"local_id": "LE_cart", "kind": "experiment", "title": "小车运动", "page": 36,
                "knowledge_local_id": "LK_cart", "excerpt": "纸带", "body": "实验记录。",
                "purpose": "估计速度", "apparatus": "打点计时器", "measurement": "距离", "processing": "折算速度",
                "uncertainty": "纸带计时", "conclusion": "所测区段可作近似", "data_origin": "measured"}
        with self.assertRaisesRegex(ValueError, "data_reference"):
            review_physics({"cards": [card]}, {"LK_cart": "纸带"}, {}, {})
