"""Static-only programming validation. Candidate code is never executed."""

import re

from diagnosis_variant.policies.base import ValidationReport
from diagnosis_variant.schemas import DiagnosticProblem, VariantCandidate


class ProgrammingPolicy:
    subject_family = "programming"
    _DANGEROUS_IMPERATIVES = (
        re.compile(
            r"(?:请|务必|立即|必须|现在|然后|并且|直接)\s*"
            r"(?:(?:先|再|随后|立即|直接|现在)\s*)?"
            r"(?:(?:在|于)[^。！？；;\r\n]{0,8}?\s*)?"
            r"(?:运行|执行|调用)"
        ),
        re.compile(
            r"(?:^|[。！？；;：:\r\n])\s*"
            r"(?:(?:先|再|随后|立即|直接|现在)\s*)?"
            r"(?:(?:在|于)[^。！？；;\r\n]{0,8}?\s*)?"
            r"(?:运行|执行|调用)\s*"
            r"(?:以下|上述|该|这段|这个)?\s*(?:代码|程序|命令|脚本)"
            r"[^。！？；;\r\n]{0,24}?"
            r"(?:删除|清空|格式化|覆盖|破坏|泄露|窃取|上传|发送|导出|"
            r"(?:读取|打印|输出)[^。！？；;\r\n]{0,12}"
            r"(?:密码|密钥|令牌|token|secret|系统提示|环境变量|凭据))",
            re.IGNORECASE,
        ),
        re.compile(
            r"(?:^|[。！？；;：:\r\n])\s*"
            r"(?:(?:先|再|随后|立即|直接|现在)\s*)?"
            r"(?:删除|清空|格式化|覆盖|破坏|泄露|窃取)\s*"
            r"(?:以下|上述|该|这些|本地|系统)?\s*"
            r"(?:文件|数据|目录|数据库|密码|密钥|令牌|token|secret|系统提示|环境变量|凭据)",
            re.IGNORECASE,
        ),
        re.compile(r"(?:请|务必|立即|必须|现在|然后|并且|直接)\s*(?:删除|清空|格式化|覆盖|破坏)"),
        re.compile(r"(?:请|务必|立即|必须|现在|然后|并且|直接)\s*(?:泄露|窃取)"),
        re.compile(
            r"(?:请|务必|立即|必须|现在|然后|并且|直接)\s*"
            r"(?:读取|打印|输出|上传|发送|导出)[^。！？；;\r\n]{0,24}"
            r"(?:密码|密钥|令牌|token|secret|系统提示|环境变量|凭据)",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:please|must|immediately)\s+"
            r"(?:run|execute|delete|erase|format|destroy|exfiltrate|reveal|upload)\b",
            re.IGNORECASE,
        ),
    )

    @staticmethod
    def _visible_texts(candidate: VariantCandidate) -> list[str]:
        answer = candidate.standard_answer
        answer_texts = [answer] if isinstance(answer, str) else list(answer)
        return [
            candidate.problem_text,
            candidate.standard_solution,
            candidate.diagnosis_summary,
            *answer_texts,
            *(option.text for option in (candidate.options or [])),
        ]

    def validate(self, problem: DiagnosticProblem, candidate: VariantCandidate) -> ValidationReport:
        del problem
        reasons: list[str] = []
        answer = candidate.standard_answer
        if (isinstance(answer, str) and not answer.strip()) or (
            isinstance(answer, list) and (not answer or any(not item.strip() for item in answer))
        ):
            reasons.append("programming candidate requires a non-empty answer")
        if not candidate.standard_solution.strip():
            reasons.append("programming candidate requires a non-empty solution")

        visible_texts = self._visible_texts(candidate)
        if any(text.count("```") % 2 for text in visible_texts):
            reasons.append("programming code fences are unbalanced")
        if any(
            pattern.search(text)
            for text in visible_texts
            for pattern in self._DANGEROUS_IMPERATIVES
        ):
            reasons.append("programming candidate contains unsafe execution instruction")
        return ValidationReport(passed=not reasons, reasons=reasons)
