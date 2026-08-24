"""
配置加载模块

从 config/settings.toml 加载配置，结合环境变量。
"""

import os
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        raise ImportError(
            "Python < 3.11 需要安装 tomli: pip install tomli"
        )

from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    """LLM 相关配置。"""

    api_key_env: str = Field(
        default="DASHSCOPE_API_KEY",
        description="API Key 所在的环境变量名",
    )
    base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        description="OpenAI 兼容 API base URL",
    )
    default_model: str = Field(
        default="qwen-plus",
        description="默认使用的 LLM 模型",
    )
    verdict_model: str | None = Field(
        default=None,
        description="裁决 Agent 使用的模型（不指定则用 default_model）",
    )


class TemperatureConfig(BaseModel):
    """各 Agent 的温度配置。"""

    alignment: float = Field(default=0.0, ge=0.0, le=2.0)
    hypothesis: float = Field(default=0.3, ge=0.0, le=2.0)
    verdict: float = Field(default=0.0, ge=0.0, le=2.0)


class RetryConfig(BaseModel):
    """重试配置。"""

    max_retries: int = Field(default=2, ge=0)


class Settings(BaseModel):
    """总配置。"""

    llm: LLMConfig = Field(default_factory=LLMConfig)
    temperature: TemperatureConfig = Field(default_factory=TemperatureConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)

    def get_api_key(self) -> str | None:
        """从环境变量获取 API Key。"""
        return os.environ.get(self.llm.api_key_env)


def load_settings(config_path: str | Path | None = None) -> Settings:
    """
    加载配置。

    优先级：
    1. 传入的 config_path
    2. 环境变量 TIAOZHANBEI_CONFIG
    3. 默认路径 config/settings.toml（相对于项目根目录）

    Args:
        config_path: 配置文件路径（可选）

    Returns:
        Settings 实例
    """
    if config_path is None:
        config_path = os.environ.get("TIAOZHANBEI_CONFIG")

    if config_path is None:
        # 默认路径
        project_root = Path(__file__).parent.parent
        config_path = project_root / "config" / "settings.toml"

    config_path = Path(config_path)

    if not config_path.exists():
        # 配置文件不存在，使用默认配置
        return Settings()

    with open(config_path, "rb") as f:
        data = tomllib.load(f)

    return Settings.model_validate(data)
