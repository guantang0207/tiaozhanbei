"""Provider-independent validation shared by every subject."""

import re
import unicodedata

from diagnosis_variant.policies.base import ValidationReport
from diagnosis_variant.schemas import DiagnosticProblem, GenerationConstraints, VariantCandidate


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"\s+", "", normalized)


def validate_question_answer_contract(candidate: VariantCandidate) -> list[str]:
    reasons: list[str] = []
    selectable = {"choice", "multiple_choice", "true_false"}
    question_type = candidate.question_type
    options = candidate.options
    answer = candidate.standard_answer

    if question_type not in selectable:
        if options is not None:
            reasons.append("non-selectable question must not define options")
        if (isinstance(answer, str) and not answer.strip()) or (
            isinstance(answer, list) and (not answer or any(not item.strip() for item in answer))
        ):
            reasons.append("question requires a non-empty answer")
        return reasons

    if not options:
        reasons.append("selectable question requires options")
        return reasons

    option_keys = [option.key for option in options]
    if len(option_keys) != len(set(option_keys)):
        reasons.append("question option keys must be unique")
    correct_keys = {option.key for option in options if option.correct}
    if not correct_keys:
        reasons.append("selectable question requires a correct option")

    if question_type in {"choice", "true_false"}:
        if not isinstance(answer, str):
            reasons.append("single-answer question requires a string answer")
            submitted = set(answer) if isinstance(answer, list) else set()
        else:
            submitted = {answer}
        if len(correct_keys) != 1:
            reasons.append("single-answer question requires exactly one correct option")
    else:
        if not isinstance(answer, list):
            reasons.append("multiple-choice question requires a list answer")
            submitted = {answer} if isinstance(answer, str) else set()
        else:
            submitted = set(answer)
            if len(answer) != len(submitted):
                reasons.append("multiple-choice answer keys must be unique")
    if correct_keys != submitted:
        reasons.append("answer must match options marked correct")
    return reasons


class UniversalValidator:
    def validate(
        self,
        problem: DiagnosticProblem,
        candidate: VariantCandidate,
        constraints: GenerationConstraints,
    ) -> ValidationReport:
        reasons: list[str] = []
        if normalize_text(candidate.problem_text) == normalize_text(problem.problem_text):
            reasons.append("candidate stem duplicates original")

        candidate_kps = candidate.knowledge_point_keys
        candidate_chunks = candidate.source_chunk_keys
        if len(candidate_kps) != len(set(candidate_kps)):
            reasons.append("duplicate candidate knowledge point")
        if len(candidate_chunks) != len(set(candidate_chunks)):
            reasons.append("duplicate candidate source chunk")

        allowed_kps = {concept.key for concept in problem.knowledge_concepts}
        allowed_chunks = {chunk.key for chunk in problem.source_evidence}
        candidate_kp_set = set(candidate_kps)
        candidate_chunk_set = set(candidate_chunks)
        if not candidate_kp_set <= allowed_kps:
            reasons.append("unknown knowledge point")
        if not candidate_chunk_set <= allowed_chunks:
            reasons.append("unknown source chunk")
        if constraints.same_knowledge_points and not candidate_kp_set.intersection(allowed_kps):
            reasons.append("candidate lost every original knowledge point")
        if abs(candidate.difficulty - problem.difficulty) > constraints.difficulty_delta:
            reasons.append("difficulty delta exceeds constraint")
        reasons.extend(validate_question_answer_contract(candidate))
        return ValidationReport(passed=not reasons, reasons=reasons)
