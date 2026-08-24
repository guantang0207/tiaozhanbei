"""
硬约束验证器

验证变式题的硬约束：
1. 是否有唯一答案
2. 答案是否正确
3. 解析是否正确
4. 是否符合目标 KC
5. 是否符合年级要求
"""

from dataclasses import dataclass
from typing import List

from validation.math_checker import MathChecker


@dataclass
class ValidationResult:
    """验证结果"""
    passed: bool
    message: str
    details: dict = None

    def __post_init__(self):
        if self.details is None:
            self.details = {}


class HardValidator:
    """硬约束验证器"""

    def validate_unique_answer(self, problem_text: str, answer: str) -> ValidationResult:
        """
        检查是否有唯一答案

        对于应用题，通常应该有唯一答案。
        """
        # 检查答案是否包含"多解"、"多种"等词
        ambiguous_words = ['多解', '多种', '不唯一', '可能']
        for word in ambiguous_words:
            if word in answer:
                return ValidationResult(
                    passed=False,
                    message=f"答案不唯一：包含 '{word}'",
                    details={'answer': answer}
                )

        # 检查答案是否为空或太短
        if not answer or len(answer.strip()) < 1:
            return ValidationResult(
                passed=False,
                message="答案为空",
                details={'answer': answer}
            )

        return ValidationResult(
            passed=True,
            message="答案唯一",
            details={'answer': answer}
        )

    def validate_answer_correctness(
        self,
        problem_text: str,
        answer: str,
        solution: str
    ) -> ValidationResult:
        """
        验证答案是否正确（与解析一致）
        """
        success, message = MathChecker.verify_answer_with_solution(answer, solution)

        return ValidationResult(
            passed=success,
            message=message,
            details={
                'answer': answer,
                'solution': solution
            }
        )

    def validate_solution_correctness(self, solution: str) -> ValidationResult:
        """
        验证解析是否正确（计算步骤正确）
        """
        # 提取解析中的计算表达式
        import re

        # 查找类似 "5 × 8 = 40" 的模式
        calc_pattern = r'(\d+(?:\.\d+)?)\s*([+\-*/])\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)'
        matches = re.findall(calc_pattern, solution)

        if not matches:
            return ValidationResult(
                passed=True,  # 没有计算表达式，可能是文字解析
                message="解析中没有找到计算表达式（可能是纯文字解析）",
                details={'solution': solution}
            )

        # 验证每个计算
        errors = []
        for match in matches:
            num1, op, num2, result = match
            num1, num2, result = float(num1), float(num2), float(result)

            # 计算
            if op == '+':
                calc_result = num1 + num2
            elif op == '-':
                calc_result = num1 - num2
            elif op == '*':
                calc_result = num1 * num2
            elif op == '/':
                if num2 == 0:
                    errors.append(f"{num1} / {num2}：除数为零")
                    continue
                calc_result = num1 / num2
            else:
                errors.append(f"不支持的运算符：{op}")
                continue

            # 检查结果
            if abs(calc_result - result) >= 1e-9:
                errors.append(f"{num1} {op} {num2} = {calc_result}，不是 {result}")

        if errors:
            return ValidationResult(
                passed=False,
                message=f"解析中有计算错误：{'; '.join(errors)}",
                details={'errors': errors, 'solution': solution}
            )

        return ValidationResult(
            passed=True,
            message="解析计算正确",
            details={'solution': solution}
        )

    def validate_kc_alignment(
        self,
        problem_text: str,
        solution: str,
        target_kc: str,
        knowledge_points: List[str]
    ) -> ValidationResult:
        """
        验证是否符合目标 KC

        检查：
        1. knowledge_points 是否包含 target_kc
        2. 题目内容是否与 KC 相关（关键词检查）
        """
        # 检查 knowledge_points 是否包含 target_kc
        if target_kc not in knowledge_points:
            return ValidationResult(
                passed=False,
                message=f"知识点列表 {knowledge_points} 不包含目标 KC {target_kc}",
                details={
                    'target_kc': target_kc,
                    'knowledge_points': knowledge_points
                }
            )

        # KC 关键词映射（用于检查题目内容）
        kc_keywords = {
            'KC_EQUAL_GROUPS': ['每', '一共', '总共', '相同', '同样'],
            'KC_DIVISION_AS_GROUPING': ['分给', '每', '可以分', '能分'],
            'KC_DIVISION_AS_SHARING': ['平均分', '每人', '每份', '每个'],
            'KC_ADD_SUB_WORD_PROBLEM': ['一共', '还剩', '原有', '又有'],
            'KC_MULTI_STEP_WORD_PROBLEM': ['然后', '接着', '再', '最后'],
            'KC_UNIT_CONVERSION_LENGTH': ['米', '厘米', '分米', '千米', '换算'],
            'KC_DIFFERENCE_RELATION': ['比', '多', '少', '相差'],
        }

        # 检查题目和解析中是否包含 KC 相关关键词
        keywords = kc_keywords.get(target_kc, [])
        if keywords:
            combined_text = problem_text + solution
            has_keyword = any(kw in combined_text for kw in keywords)
            if not has_keyword:
                return ValidationResult(
                    passed=False,
                    message=f"题目内容缺少 KC {target_kc} 的特征关键词 {keywords}",
                    details={
                        'target_kc': target_kc,
                        'keywords': keywords,
                        'problem_text': problem_text
                    }
                )

        return ValidationResult(
            passed=True,
            message=f"符合目标 KC {target_kc}",
            details={
                'target_kc': target_kc,
                'knowledge_points': knowledge_points
            }
        )

    def validate_grade_level(
        self,
        problem_text: str,
        solution: str,
        difficulty: int
    ) -> ValidationResult:
        """
        验证是否符合年级要求（三年级）

        检查：
        1. 难度是否在 1-5 范围内
        2. 题目内容是否超出三年级范围
        """
        # 检查难度范围
        if difficulty < 1 or difficulty > 5:
            return ValidationResult(
                passed=False,
                message=f"难度 {difficulty} 不在 1-5 范围内",
                details={'difficulty': difficulty}
            )

        # 检查是否超出三年级范围的内容
        advanced_keywords = [
            '方程', '函数', '微积分', '概率', '统计图',  # 高年级内容
            '分数', '小数', '百分数',  # 虽然是三年级内容，但复杂的可能超出
            '二次', '根号', '对数',  # 高中内容
        ]

        combined_text = problem_text + solution
        advanced_found = [kw for kw in advanced_keywords if kw in combined_text]

        if advanced_found:
            return ValidationResult(
                passed=False,
                message=f"题目包含超出三年级范围的内容：{advanced_found}",
                details={
                    'advanced_keywords': advanced_found,
                    'problem_text': problem_text
                }
            )

        return ValidationResult(
            passed=True,
            message=f"符合三年级要求（难度 {difficulty}）",
            details={'difficulty': difficulty}
        )

    def validate_all(
        self,
        problem_text: str,
        answer: str,
        solution: str,
        target_kc: str,
        knowledge_points: List[str],
        difficulty: int
    ) -> dict:
        """
        执行所有硬约束验证

        Returns:
            {
                'all_passed': bool,
                'results': {
                    'unique_answer': ValidationResult,
                    'answer_correctness': ValidationResult,
                    'solution_correctness': ValidationResult,
                    'kc_alignment': ValidationResult,
                    'grade_level': ValidationResult,
                }
            }
        """
        results = {
            'unique_answer': self.validate_unique_answer(problem_text, answer),
            'answer_correctness': self.validate_answer_correctness(problem_text, answer, solution),
            'solution_correctness': self.validate_solution_correctness(solution),
            'kc_alignment': self.validate_kc_alignment(problem_text, solution, target_kc, knowledge_points),
            'grade_level': self.validate_grade_level(problem_text, solution, difficulty),
        }

        all_passed = all(r.passed for r in results.values())

        return {
            'all_passed': all_passed,
            'results': results
        }
