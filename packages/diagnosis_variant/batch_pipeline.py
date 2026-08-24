"""批量运行完整流水线并验证"""
import sys
import json
import subprocess
from pathlib import Path

sys.path.insert(0, '/home/gxr/new-data/gxr/project/tiaozhanbei')

# 配置
samples_dir = Path('/home/gxr/new-data/gxr/project/tiaozhanbei/samples')
output_dir = Path('/home/gxr/new-data/gxr/project/tiaozhanbei/outputs')
api_key = 'sk-1c84e5489be94f18af387977f9b634c7'

# 查找所有样本文件
sample_files = sorted(samples_dir.glob('math_g*.json'))

print(f"找到 {len(sample_files)} 个样本文件")
print(f"输出目录：{output_dir}")
print()

# 创建输出目录
output_dir.mkdir(exist_ok=True)

# 对每个样本运行完整流水线
success_count = 0
failed_samples = []

for i, sample_file in enumerate(sample_files, 1):
    print(f"[{i}/{len(sample_files)}] 处理 {sample_file.name}...")

    # 输出文件名
    output_prefix = sample_file.stem
    variant_output = output_dir / f"variant_{output_prefix}.json"

    # 运行完整流水线
    env = {**subprocess.os.environ, 'DASHSCOPE_API_KEY': api_key}

    cmd = [
        '.venv/bin/python', '-m', 'pipeline.full_pipeline',
        '--input', str(sample_file),
        '--output-dir', str(output_dir)
    ]

    try:
        result = subprocess.run(
            cmd,
            cwd='/home/gxr/new-data/gxr/project/tiaozhanbei',
            env=env,
            capture_output=True,
            text=True,
            timeout=120
        )

        if result.returncode == 0:
            print(f"  ✓ 流水线运行成功")
            # 查找生成的变式题文件
            variant_files = list(output_dir.glob(f'*{output_prefix}*variant*.json'))
            if variant_files:
                print(f"  ✓ 生成变式题：{variant_files[0].name}")
                success_count += 1
            else:
                print(f"  ⚠ 未找到变式题文件")
                failed_samples.append(sample_file.name)
        else:
            print(f"  ✗ 流水线运行失败")
            print(f"  错误：{result.stderr[:200]}")
            failed_samples.append(sample_file.name)

    except subprocess.TimeoutExpired:
        print(f"  ✗ 超时（>120秒）")
        failed_samples.append(sample_file.name)
    except Exception as e:
        print(f"  ✗ 异常：{str(e)}")
        failed_samples.append(sample_file.name)

    print()

print("=" * 60)
print(f"流水线运行完成：{success_count}/{len(sample_files)} 成功")
if failed_samples:
    print(f"失败的样本：{', '.join(failed_samples)}")
print("=" * 60)

# 列出所有生成的变式题文件
print("\n生成的变式题文件：")
variant_files = sorted(output_dir.glob('variant_*.json'))
for vf in variant_files:
    print(f"  - {vf.name}")
