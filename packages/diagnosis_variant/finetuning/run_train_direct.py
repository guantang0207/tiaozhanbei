"""
直接通过 Python API 启动 LLaMA-Factory 训练，绕开 CLI 的 torchrun 路径问题。
"""

import os
os.environ["CUDA_VISIBLE_DEVICES"] = "0"  # 单卡训练

from llamafactory.train.tuner import run_exp
from llamafactory.hparams.parser import get_train_args

# 使用配置文件
import sys
sys.argv = [
    "train.py",
    "--config", "finetuning/train_config_local.yaml",
]

# 启动训练
run_exp()
