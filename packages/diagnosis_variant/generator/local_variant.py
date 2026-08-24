"""
本地微调模型变式题生成器

使用 LoRA 微调后的 Qwen 模型直接推理生成变式题。
接口与 VariantGenerator 完全一致，可作为 drop-in 替换。

用法：
    generator = LocalVariantGenerator(
        base_model_path="/path/to/Qwen2.5-7B-Instruct",
        lora_path="saves/qwen-variant-gen/lora",
    )
    variant = generator.generate(problem, control)

特性：
- 模型懒加载：首次 generate 调用时才加载（节省内存）
- 单例缓存：同一配置只加载一次
- 批处理：支持 generate_batch 批量生成
"""

import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import structlog
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from schemas.generation import GenerationControl
from schemas.input import InputProblem
from schemas.variant import VariantQuestion

logger = structlog.get_logger(__name__)

# 默认模型路径（使用项目中已有的 Qwen2.5-7B-Instruct）
DEFAULT_BASE_MODEL = "/new-data/cyb/BigModel/qwen2/qwen2.5/Qwen2.5-7B-Instruct"
DEFAULT_LORA_PATH = "saves/qwen-variant-gen/lora"


class LocalVariantGenerator:
    """
    本地微调模型变式题生成器

    模型采用懒加载 + 单例缓存，首次调用 generate() 时才加载。
    """

    # 类级别的模型缓存：(base_path, lora_path) → (model, tokenizer)
    _cache: dict[tuple[str, str], tuple[Any, Any]] = {}
    _cache_lock = threading.Lock()

    def __init__(
        self,
        base_model_path: str | Path = DEFAULT_BASE_MODEL,
        lora_path: str | Path = DEFAULT_LORA_PATH,
        device: str = "cuda:0",
        temperature: float = 0.7,
        max_new_tokens: int = 512,
    ):
        """
        初始化本地生成器（不立即加载模型）。

        Args:
            base_model_path: 基础模型路径
            lora_path: LoRA 适配器路径
            device: 推理设备
            temperature: 采样温度
            max_new_tokens: 最大生成长度
        """
        self.base_model_path = str(base_model_path)
        self.lora_path = str(lora_path)
        self.device = device
        self.temperature = temperature
        self.max_new_tokens = max_new_tokens

        self._model = None
        self._tokenizer = None

        logger.info(
            "local_generator_initialized",
            base_model=self.base_model_path,
            lora=self.lora_path,
            device=self.device,
        )

    def _load_model(self) -> None:
        """懒加载模型（线程安全）。"""
        cache_key = (self.base_model_path, self.lora_path)

        # 检查是否已在缓存中
        with self._cache_lock:
            if cache_key in self._cache:
                self._model, self._tokenizer = self._cache[cache_key]
                logger.info("model_loaded_from_cache")
                return

            logger.info("loading_model_start")

            # 加载 tokenizer
            self._tokenizer = AutoTokenizer.from_pretrained(
                self.base_model_path,
                trust_remote_code=True,
            )

            # 加载基础模型
            base_model = AutoModelForCausalLM.from_pretrained(
                self.base_model_path,
                torch_dtype=torch.bfloat16,
                device_map=self.device,
                trust_remote_code=True,
            )

            # 加载 LoRA 适配器
            self._model = PeftModel.from_pretrained(base_model, self.lora_path)
            self._model.eval()

            # 存入缓存
            self._cache[cache_key] = (self._model, self._tokenizer)

            logger.info(
                "loading_model_done",
                trainable_params=sum(p.numel() for p in self._model.parameters() if p.requires_grad),
            )

    def _build_prompt(
        self,
        problem: InputProblem,
        control: GenerationControl,
    ) -> str:
        """构造推理 prompt（使用 chat template）。"""
        system_prompt = (
            "你是一位小学数学变式题生成专家。请根据「生成控制条件」，为给定的「原题」生成一道新的变式题。"
            "必须：1. 考察 target_kc 指定的知识点 2. 使用指定数字范围 3. 更换题目情境 4. 保持原题的知识结构和运算类型 "
            "5. 输出 JSON 格式，包含 problem_text, standard_answer, standard_solution, knowledge_points 字段"
        )

        user_content = f"""=== 原题 ===
题目：{problem.problem_text}
标准答案：{problem.standard_answer}
标准解析：{problem.standard_solution}

=== 生成控制条件 ===
target_kc: {control.target_kc}
training_focus: {control.error_context.training_focus}
number_range: {control.constraints.number_range}
require_context_change: true
preserve_structure: true"""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

        return self._tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )

    def _parse_response(self, response_text: str) -> dict[str, Any]:
        """从模型输出中解析 JSON。"""
        import json
        import re

        # 尝试直接解析
        try:
            return json.loads(response_text)
        except json.JSONDecodeError:
            pass

        # 尝试提取 ```json ... ``` 块
        match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", response_text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        # 尝试提取最外层 {...}
        match = re.search(r"\{.*\}", response_text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass

        raise ValueError(f"无法从模型输出中解析 JSON: {response_text[:200]}...")

    def generate(
        self,
        problem: InputProblem,
        control: GenerationControl,
        variant_index: int = 1,
    ) -> VariantQuestion:
        """
        生成单个变式题。

        Args:
            problem: 原题输入数据
            control: 生成控制 JSON
            variant_index: 变式题序号

        Returns:
            VariantQuestion: 生成的变式题
        """
        # 懒加载模型
        if self._model is None:
            self._load_model()

        logger.info(
            "local_generation_start",
            source_problem_id=problem.problem_id,
            target_kc=control.target_kc,
            variant_index=variant_index,
        )

        # 构造 prompt
        prompt = self._build_prompt(problem, control)
        inputs = self._tokenizer(prompt, return_tensors="pt").to(self.device)

        # 生成
        with torch.no_grad():
            outputs = self._model.generate(
                **inputs,
                max_new_tokens=self.max_new_tokens,
                temperature=self.temperature,
                top_p=0.8,
                top_k=20,
                do_sample=True,
            )

        # 解码新生成部分
        generated = outputs[0][inputs["input_ids"].shape[1]:]
        response_text = self._tokenizer.decode(generated, skip_special_tokens=True)

        # 解析 JSON
        parsed = self._parse_response(response_text)

        # 构造 VariantQuestion
        variant = VariantQuestion(
            problem_id=f"var_{problem.problem_id}_{variant_index:03d}",
            source_problem_id=problem.problem_id,
            problem_text=parsed["problem_text"],
            standard_answer=parsed["standard_answer"],
            standard_solution=parsed["standard_solution"],
            knowledge_points=parsed.get("knowledge_points", [control.target_kc]),
            difficulty=parsed.get("difficulty", control.original_difficulty),
            generated_at=datetime.now().isoformat(),
            generation_config=control.model_dump(),
        )

        logger.info(
            "local_generation_done",
            variant_id=variant.problem_id,
            difficulty=variant.difficulty,
        )

        return variant

    def generate_batch(
        self,
        problem: InputProblem,
        control: GenerationControl,
        count: int = 1,
    ) -> list[VariantQuestion]:
        """批量生成变式题。"""
        variants = []
        for i in range(1, count + 1):
            try:
                variant = self.generate(problem, control, variant_index=i)
                variants.append(variant)
            except Exception as e:
                logger.error(
                    "local_generation_failed",
                    variant_index=i,
                    error=str(e),
                )
                continue

        logger.info(
            "local_batch_done",
            source_problem_id=problem.problem_id,
            total_count=count,
            success_count=len(variants),
        )

        return variants

    def unload(self) -> None:
        """卸载模型释放显存。"""
        if self._model is not None:
            del self._model
            del self._tokenizer
            self._model = None
            self._tokenizer = None
            torch.cuda.empty_cache()
            logger.info("model_unloaded")


def get_local_generator(**kwargs) -> LocalVariantGenerator:
    """获取本地生成器实例（便捷函数）。"""
    return LocalVariantGenerator(**kwargs)
