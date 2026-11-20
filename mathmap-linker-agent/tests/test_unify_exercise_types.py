from __future__ import annotations

import unittest

from unify_exercise_types import destination


class UnifiedExerciseTypePaths(unittest.TestCase):
    def test_editions_share_the_same_mathematical_type_path(self):
        year_2026 = destination('03-第三章_函数的概念与性质/3.1.1_函数的概念/3.1.1_函数的概念.md')
        year_2027 = destination('03_第三章_函数的概念与性质/3_1_1_函数的概念/3_1_1_函数的概念.md')
        self.assertEqual(year_2026, year_2027)
        self.assertNotIn('必刷题', year_2026)

    def test_mixed_volume_splits_by_actual_mathematical_topic(self):
        sequence = destination('01_第一章/专题_2_数列求和.md')
        calculus = destination('01_第一章/专题_8_曲线的公切线问题.md')
        self.assertIn('/数列/', sequence)
        self.assertIn('/导数/', calculus)

    def test_conics_uses_existing_topic_tree(self):
        path = destination('03-第三章_圆锥曲线的方程/3.1.1_椭圆及其标准方程/3.1.1_椭圆及其标准方程.md')
        self.assertIn('/圆锥曲线/方程/', path)
