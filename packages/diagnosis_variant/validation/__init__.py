"""
验证模块

提供变式题的质量验证功能：
- 硬约束验证：答案正确性、KC一致性、年级匹配等
- 软评分验证：针对性、难度匹配、结构性、自然度等
"""

from validation.hard_validator import HardValidator, ValidationResult
from validation.math_checker import MathChecker
from validation.soft_validator import SoftValidator, SoftScoreResult

__all__ = [
    'HardValidator', 'ValidationResult',
    'MathChecker',
    'SoftValidator', 'SoftScoreResult',
]
