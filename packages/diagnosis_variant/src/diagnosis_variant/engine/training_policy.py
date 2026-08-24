"""Deterministic training controls derived from a diagnosis verdict."""

from diagnosis_variant.schemas import DiagnosticProblem, DiagnosisVerdict, GenerationControl


ERROR_ADJUSTMENTS = {
    "concept_misunderstanding": dict(concept=0, calculation=-1, reading_load=-1, reasoning_steps=0, distractors=-1),
    "fact_recall_error": dict(concept=-1, calculation=0, reading_load=-1, reasoning_steps=-1, distractors=-1),
    "reasoning_error": dict(concept=0, calculation=-1, reading_load=0, reasoning_steps=-1, distractors=0),
    "procedure_error": dict(concept=0, calculation=-1, reading_load=0, reasoning_steps=-1, distractors=0),
    "calculation_error": dict(concept=0, calculation=-1, reading_load=0, reasoning_steps=0, distractors=0),
    "reading_comprehension_error": dict(concept=0, calculation=0, reading_load=-1, reasoning_steps=0, distractors=-1),
    "condition_omission": dict(concept=0, calculation=0, reading_load=-1, reasoning_steps=0, distractors=-1),
    "representation_error": dict(concept=0, calculation=-1, reading_load=0, reasoning_steps=0, distractors=0),
    "expression_error": dict(concept=0, calculation=0, reading_load=-1, reasoning_steps=0, distractors=0),
    "syntax_error": dict(concept=0, calculation=0, reading_load=0, reasoning_steps=-1, distractors=-1),
    "knowledge_transfer_failure": dict(concept=0, calculation=-1, reading_load=0, reasoning_steps=0, distractors=0),
    "careless_error": dict(concept=0, calculation=-1, reading_load=0, reasoning_steps=0, distractors=-1),
    "insufficient_evidence": dict(concept=-1, calculation=-1, reading_load=-1, reasoning_steps=-1, distractors=-1),
    "other": dict(concept=-1, calculation=0, reading_load=-1, reasoning_steps=-1, distractors=-1),
}


class TrainingPolicy:
    """Maps error types to bounded remedial-practice controls without an LLM."""

    def build(self, problem: DiagnosticProblem, verdict: DiagnosisVerdict) -> GenerationControl:
        del problem
        adjustment = ERROR_ADJUSTMENTS.get(verdict.error_type, ERROR_ADJUSTMENTS["other"])
        return GenerationControl(**adjustment)
