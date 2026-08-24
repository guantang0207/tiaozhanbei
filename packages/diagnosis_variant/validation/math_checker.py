"""
数学验算工具

验证数学表达式的正确性，支持基本的四则运算。
"""

import re
from typing import Optional, Tuple

from sympy import sympify, Rational
from sympy.parsing.sympy_parser import parse_expr


class MathChecker:
    """数学验算器"""

    @staticmethod
    def normalize_expression(expr: str) -> str:
        """
        标准化数学表达式

        - 去除空格
        - 转换中文数字符号
        - 转换中文运算符号
        """
        # 去除空格
        expr = expr.strip()

        # 转换中文运算符号
        replacements = {
            '加': '+',
            '减': '-',
            '乘': '*',
            '除': '/',
            '等于': '=',
            '乘以': '*',
            '除以': '/',
        }

        for cn, en in replacements.items():
            expr = expr.replace(cn, en)

        return expr

    @staticmethod
    def extract_numbers_and_ops(text: str) -> Tuple[list, list]:
        """
        从文本中提取数字和运算符

        返回: (数字列表, 运算符列表)
        """
        # 提取数字（支持小数）
        numbers = re.findall(r'\d+(?:\.\d+)?', text)

        # 提取运算符
        ops = re.findall(r'[+\-*/]', text)

        return [float(n) for n in numbers], ops

    @staticmethod
    def verify_calculation(
        expression: str,
        expected_result: Optional[float] = None
    ) -> Tuple[bool, Optional[float], str]:
        """
        验证数学计算

        Args:
            expression: 数学表达式（如 "5 + 3" 或 "5 + 3 = 8"）
            expected_result: 期望结果（可选）

        Returns:
            (是否成功, 计算结果, 错误信息)
        """
        try:
            # 标准化表达式
            expr = MathChecker.normalize_expression(expression)

            # 检查是否有等号
            if '=' in expr:
                parts = expr.split('=')
                if len(parts) != 2:
                    return False, None, "表达式格式错误：多个等号"

                calc_part, result_part = parts
                calc_part = calc_part.strip()
                result_part = result_part.strip()

                # 计算左边
                result = float(sympify(calc_part))

                # 检查右边
                expected = float(result_part)

                if abs(result - expected) < 1e-9:
                    return True, result, "计算正确"
                else:
                    return False, result, f"计算错误：{calc_part} = {result}，不是 {expected}"
            else:
                # 没有等号，直接计算
                result = float(sympify(expr))

                if expected_result is not None:
                    if abs(result - expected_result) < 1e-9:
                        return True, result, "计算正确"
                    else:
                        return False, result, f"计算错误：结果是 {result}，不是 {expected_result}"
                else:
                    return True, result, "计算成功"

        except Exception as e:
            return False, None, f"计算失败：{str(e)}"

    @staticmethod
    def verify_answer_with_solution(
        answer: str,
        solution: str
    ) -> Tuple[bool, str]:
        """
        验证答案是否与解析一致

        Args:
            answer: 答案（如 "40支" 或 "40"）
            solution: 解析（如 "5盒表示5个8支，5 × 8 = 40"）

        Returns:
            (是否一致, 错误信息)
        """
        try:
            # 提取答案中的数字
            answer_nums, _ = MathChecker.extract_numbers_and_ops(answer)
            if not answer_nums:
                return False, "答案中没有数字"

            answer_num = answer_nums[0]

            # 从解析中提取计算表达式
            # 查找类似 "5 × 8 = 40" 的模式
            calc_pattern = r'(\d+(?:\.\d+)?)\s*([+\-*/])\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)'
            match = re.search(calc_pattern, solution)

            if not match:
                # 尝试其他模式
                # 查找纯数字结果
                solution_nums, _ = MathChecker.extract_numbers_and_ops(solution)
                if solution_nums:
                    # 假设最后一个数字是结果
                    solution_result = solution_nums[-1]
                    if abs(answer_num - solution_result) < 1e-9:
                        return True, "答案与解析一致"
                    else:
                        return False, f"答案 {answer_num} 与解析结果 {solution_result} 不一致"
                return False, "解析中没有找到计算表达式"

            # 验证计算
            num1, op, num2, result = match.groups()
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
                    return False, "除数为零"
                calc_result = num1 / num2
            else:
                return False, f"不支持的运算符：{op}"

            # 检查结果
            if abs(calc_result - result) < 1e-9:
                # 解析中的计算正确，检查答案是否匹配
                if abs(answer_num - result) < 1e-9:
                    return True, "答案与解析一致"
                else:
                    return False, f"答案 {answer_num} 与解析结果 {result} 不一致"
            else:
                return False, f"解析中的计算错误：{num1} {op} {num2} = {calc_result}，不是 {result}"

        except Exception as e:
            return False, f"验证失败：{str(e)}"
