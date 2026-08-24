"""Runtime registry for pluggable algorithm implementations."""

from typing import cast

from app.algorithms.contracts import (
    AlgorithmNotConfigured,
    KnowledgeExtractor,
    PracticePlanner,
    VariantGenerator,
)


class UnconfiguredKnowledgeExtractor:
    def extract_and_split(self, **_: object):
        raise AlgorithmNotConfigured("知识提取与切分算法尚未注册")


class UnconfiguredPracticePlanner:
    def generate(self, **_: object):
        raise AlgorithmNotConfigured("练习规划与题目生成算法尚未注册")


class UnconfiguredVariantGenerator:
    def generate(self, **_: object):
        raise AlgorithmNotConfigured("变式练习算法尚未注册")


knowledge_extractor = cast(KnowledgeExtractor, UnconfiguredKnowledgeExtractor())
practice_planner = cast(PracticePlanner, UnconfiguredPracticePlanner())
variant_generator = cast(VariantGenerator, UnconfiguredVariantGenerator())


def algorithm_status() -> dict[str, bool]:
    return {
        "knowledge_extraction": not isinstance(
            knowledge_extractor, UnconfiguredKnowledgeExtractor
        ),
        "practice_planning": not isinstance(practice_planner, UnconfiguredPracticePlanner),
        "variant_generation": not isinstance(variant_generator, UnconfiguredVariantGenerator),
    }


def register_knowledge_extractor(implementation: KnowledgeExtractor) -> None:
    if not isinstance(implementation, KnowledgeExtractor):
        raise TypeError("knowledge extractor must implement extract_and_split")
    global knowledge_extractor
    knowledge_extractor = implementation


def register_practice_planner(implementation: PracticePlanner) -> None:
    if not isinstance(implementation, PracticePlanner):
        raise TypeError("practice planner must implement generate")
    global practice_planner
    practice_planner = implementation


def register_variant_generator(implementation: VariantGenerator) -> None:
    if not isinstance(implementation, VariantGenerator):
        raise TypeError("variant generator must implement generate")
    global variant_generator
    variant_generator = implementation
