"""
本地微调模型推理封装

提供两种部署方式：
1. vLLM 方式（推荐）：启动 OpenAI 兼容 API 服务，直接复用现有 LLMClient
2. transformers 方式：直接加载模型（适合调试）

用法：
    # vLLM 方式（推荐）
    # 先启动服务（见 start_vllm_server 函数）
    client = create_local_client(base_url="http://localhost:8000/v1")

    # 直接用于 VariantGenerator
    generator = VariantGenerator(llm_client=client)
    variant = generator.generate(problem, control)
"""

import subprocess
from pathlib import Path
from typing import Any

import structlog

from agents.llm_client import LLMClient

logger = structlog.get_logger(__name__)


def create_local_client(
    base_url: str = "http://localhost:8000/v1",
    api_key: str = "EMPTY",
    model_name: str = "default",
) -> LLMClient:
    """
    创建本地推理客户端（vLLM OpenAI 兼容）。

    vLLM 启动后对外暴露 OpenAI 兼容 API，所以可以直接复用 LLMClient。

    Args:
        base_url: vLLM 服务地址（默认 http://localhost:8000/v1）
        api_key: API key（vLLM 默认可以设任意值）
        model_name: 模型名称

    Returns:
        LLMClient 实例（指向本地服务）
    """
    return LLMClient(
        api_key=api_key,
        base_url=base_url,
        default_model=model_name,
    )


def start_vllm_server(
    model_path: str | Path,
    port: int = 8000,
    tensor_parallel_size: int = 1,
    max_model_len: int = 4096,
    gpu_memory_utilization: float = 0.9,
) -> subprocess.Popen:
    """
    启动 vLLM 服务。

    Args:
        model_path: 模型路径（合并后的完整模型或 LoRA adapter）
        port: 服务端口
        tensor_parallel_size: 张量并行数（多卡时使用）
        max_model_len: 最大序列长度
        gpu_memory_utilization: GPU 显存利用率

    Returns:
        子进程句柄

    Example:
        server = start_vllm_server("saves/qwen-8b-variant-generation/merged")
        # 等待服务启动...
        client = create_local_client()
        # 使用 client...
        server.terminate()
    """
    model_path = str(model_path)

    cmd = [
        "python", "-m", "vllm.entrypoints.openai.api_server",
        "--model", model_path,
        "--port", str(port),
        "--tensor-parallel-size", str(tensor_parallel_size),
        "--max-model-len", str(max_model_len),
        "--gpu-memory-utilization", str(gpu_memory_utilization),
        "--trust-remote-code",
    ]

    logger.info(
        "starting_vllm_server",
        model_path=model_path,
        port=port,
        tensor_parallel_size=tensor_parallel_size,
    )

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    logger.info("vllm_server_started", pid=process.pid)
    return process


# ============================================================
# 预设的本地模型配置
# ============================================================

# 4 卡 TITAN RTX 配置（你的环境）
TITAN_RTX_4CARD_CONFIG = {
    "tensor_parallel_size": 4,  # 4 张 TITAN RTX
    "max_model_len": 4096,
    "gpu_memory_utilization": 0.9,
    # 每张卡 24GB，总共 96GB
    # Qwen 8B 全精度约 16GB，LoRA adapter 小
    # 4 卡张量并行非常宽裕
}

# 单卡 TITAN RTX 配置（LoRA only）
TITAN_RTX_1CARD_CONFIG = {
    "tensor_parallel_size": 1,
    "max_model_len": 4096,
    "gpu_memory_utilization": 0.9,
    # 单卡 24GB 可以跑 8B 模型 + LoRA
}


def get_recommended_config() -> dict[str, Any]:
    """
    根据当前环境推荐 vLLM 配置。

    通过 nvidia-smi 检测 GPU 数量和型号。
    """
    try:
        import subprocess
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode != 0:
            raise RuntimeError("nvidia-smi failed")

        gpus = [line.strip() for line in result.stdout.strip().split("\n") if line.strip()]
        gpu_count = len(gpus)

        logger.info("detected_gpus", count=gpu_count, gpus=gpus)

        if gpu_count >= 4:
            return TITAN_RTX_4CARD_CONFIG
        else:
            return TITAN_RTX_1CARD_CONFIG

    except Exception as e:
        logger.warning("gpu_detection_failed", error=str(e))
        return TITAN_RTX_1CARD_CONFIG


# ============================================================
# 便捷函数
# ============================================================


def setup_local_generation(
    model_path: str | Path | None = None,
    use_vllm: bool = True,
    port: int = 8000,
) -> LLMClient:
    """
    一键设置本地生成环境。

    Args:
        model_path: 模型路径（不指定则用默认）
        use_vllm: 是否使用 vLLM（推荐）
        port: vLLM 服务端口

    Returns:
        LLMClient 实例
    """
    if use_vllm:
        if model_path is None:
            # 默认路径
            model_path = Path(__file__).parent.parent / "saves" / "qwen-8b-variant-generation" / "merged"

        config = get_recommended_config()

        # 启动 vLLM 服务
        server = start_vllm_server(
            model_path=model_path,
            port=port,
            **config,
        )

        # 等待服务启动（简单 sleep，实际应轮询健康检查）
        import time
        logger.info("waiting_for_server", seconds=30)
        time.sleep(30)

        return create_local_client(base_url=f"http://localhost:{port}/v1")
    else:
        raise NotImplementedError("transformers 直接加载方式暂未实现，请使用 vLLM")
