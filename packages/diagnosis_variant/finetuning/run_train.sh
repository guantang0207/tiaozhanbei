#!/bin/bash
# Qwen 8B 变式题生成模型微调脚本
# 使用 LLaMA-Factory 框架

set -e

# ============================================================
# 配置
# ============================================================
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
TRAIN_CONFIG="$SCRIPT_DIR/train_config.yaml"

# LLaMA-Factory 路径（根据实际安装位置修改）
LLAMAFACTORY_DIR="${LLAMAFACTORY_DIR:-$HOME/LLaMA-Factory}"

# ============================================================
# 前置检查
# ============================================================
echo "=== 前置检查 ==="

# 检查 LLaMA-Factory 是否安装
if [ ! -d "$LLAMAFACTORY_DIR" ]; then
    echo "❌ LLaMA-Factory 未安装"
    echo "请运行："
    echo "  git clone --depth 1 https://github.com/hiyouga/LLaMA-Factory.git"
    echo "  cd LLaMA-Factory"
    echo "  pip install -e '.[torch,metrics]'"
    exit 1
fi

# 检查训练数据
if [ ! -f "$SCRIPT_DIR/data/train.json" ]; then
    echo "❌ 训练数据不存在: $SCRIPT_DIR/data/train.json"
    echo "请先运行: python -m finetuning.prepare_data --output finetuning/data/train.json"
    exit 1
fi

# 检查 GPU
echo "GPU 状态："
nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv

# ============================================================
# 链接训练数据到 LLaMA-Factory
# ============================================================
echo ""
echo "=== 链接训练数据 ==="
# 复制 dataset_info.json 到 LLaMA-Factory
cp "$SCRIPT_DIR/dataset_info.json" "$LLAMAFACTORY_DIR/data/dataset_info.json"

# 创建数据符号链接
mkdir -p "$LLAMAFACTORY_DIR/data"
ln -sf "$SCRIPT_DIR/data/train.json" "$LLAMAFACTORY_DIR/data/train.json"
echo "✅ 训练数据已链接"

# ============================================================
# 开始训练
# ============================================================
echo ""
echo "=== 开始训练 ==="
echo "配置文件: $TRAIN_CONFIG"
echo "输出目录: saves/qwen-8b-variant-generation/lora"
echo ""

cd "$LLAMAFACTORY_DIR"

# 启动训练
llamafactory-cli train "$TRAIN_CONFIG"

echo ""
echo "✅ 训练完成！"
echo "模型保存在: $LLAMAFACTORY_DIR/saves/qwen-8b-variant-generation/lora"

# ============================================================
# 合并 LoRA 权重（可选）
# ============================================================
echo ""
read -p "是否合并 LoRA 权重？(y/n) " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo "=== 合并 LoRA 权重 ==="
    llamafactory-cli export \
        --model_name_or_path Qwen/Qwen2.5-7B-Instruct \
        --adapter_name_or_path saves/qwen-8b-variant-generation/lora \
        --template qwen \
        --finetuning_type lora \
        --export_dir saves/qwen-8b-variant-generation/merged \
        --export_size 2 \
        --export_legacy_format false
    echo "✅ 合并完成: saves/qwen-8b-variant-generation/merged"
fi
