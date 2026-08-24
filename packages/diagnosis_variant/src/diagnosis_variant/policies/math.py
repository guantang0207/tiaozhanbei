"""Deterministic mathematical consistency checks with optional SymPy help."""

import ast
import operator
import re
from fractions import Fraction

from diagnosis_variant.policies.base import ValidationReport
from diagnosis_variant.schemas import DiagnosticProblem, VariantCandidate


_EQUALITY = re.compile(r"(?<![<>=!])([0-9+\-*/(). ]+)\s*=\s*([0-9+\-*/(). ]+)(?![=])")
_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_numeric_value(expression: str) -> Fraction:
    def evaluate(node: ast.AST) -> Fraction:
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return Fraction(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
            return _OPERATORS[type(node.op)](evaluate(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
            return _OPERATORS[type(node.op)](evaluate(node.left), evaluate(node.right))
        raise ValueError("unsupported arithmetic expression")

    return evaluate(ast.parse(expression.strip(), mode="eval"))


class MathPolicy:
    subject_family = "math"

    def validate(self, problem: DiagnosticProblem, candidate: VariantCandidate) -> ValidationReport:
        del problem
        reasons: list[str] = []
        for match in _EQUALITY.finditer(candidate.standard_solution):
            left, right = match.groups()
            try:
                # Optional and deliberately delayed: the base package must work without SymPy.
                import sympy  # type: ignore[import-not-found]

                consistent = bool(sympy.simplify(sympy.sympify(left) - sympy.sympify(right)) == 0)
            except ImportError:
                try:
                    consistent = _safe_numeric_value(left) == _safe_numeric_value(right)
                except (SyntaxError, TypeError, ValueError, ZeroDivisionError):
                    continue
            except (TypeError, ValueError, SyntaxError):
                continue
            if not consistent:
                reasons.append("mathematical equality is inconsistent")
        return ValidationReport(passed=not reasons, reasons=reasons)
