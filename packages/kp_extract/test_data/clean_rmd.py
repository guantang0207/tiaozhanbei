"""将 Rmd 格式清理为纯 Markdown，用于管道测试"""
import re, sys

def clean_rmd(text: str) -> str:
    # 1. 移除 R 代码块
    text = re.sub(r"```\{r[^}]*\}.*?```", "", text, flags=re.DOTALL)
    # 2. 移除 \` ` r ... ` 内联 R
    text = re.sub(r"`r\s+[^`]+`", "", text)
    # 3. LaTeX 引用 → 中文占位
    text = re.sub(r"\\@ref\([^)]*\)", "[引用]", text)
    text = re.sub(r"\\[a-z]+ref\{[^}]*\}", "[引用]", text)
    # 4. 移除 LaTeX 命令
    text = re.sub(r"\\newpage", "", text)
    text = re.sub(r"\\\\newpage", "", text)
    text = re.sub(r"\\\[.*?\\\]", "", text, flags=re.DOTALL)
    # 5. 移除 R 图表引用 (knitr::)
    text = re.sub(r"knitr::[^(]+\([^)]*\)", "", text)
    # 6. 把 `# (PART) ... {-}` 转为普通标题
    text = re.sub(r"# \(PART\).*\{-\}", "", text)
    # 7. 移除 {#sec-xxx} 等标签
    text = re.sub(r"\{#[^}]*\}", "", text)
    # 8. 清理多余空行
    text = re.sub(r"\n{3,}", "\n\n", text)
    # 9. 清理 \\'\\' 转义
    text = text.replace("\\\\'", "'")

    return text.strip()

if __name__ == "__main__":
    inp = sys.argv[1] if len(sys.argv) > 1 else None
    if inp is None:
        print("Usage: python clean_rmd.py <input.rmd>")
        sys.exit(1)
    raw = open(inp, encoding="utf-8").read()
    clean = clean_rmd(raw)
    out = inp.replace(".Rmd", ".md").replace(".rmd", ".md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(clean)
    print(f"Cleaned: {len(raw)} → {len(clean)} chars → {out}")
