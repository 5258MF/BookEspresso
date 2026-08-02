#!/usr/bin/env python3
"""清理 pandoc epub→md 转换后残留的 HTML/pandoc 标记。

处理项：
1. 行内 span 属性:  [第一篇]{.chapter-sequence-number}  → 第一篇
                  **马克思** [/ 著]{style="font-size: smaller;"}  → 保留粗体、去掉属性
2. 图片属性:       ![](img.jpg){.picture-80}  →  ![](img.jpg)
3. 标题行尾属性:   ## 第一卷 {.head}  →  ## 第一卷
4. 空锚点行:       []{#chapter_0.html}  →  删除整行
5. div 指令:       ::: xxx / :::      →  删除（成对出现）
6. 其余残留:       {=html} 等 → 删除
"""
import re
import sys
from pathlib import Path


def clean(text: str) -> str:
    lines = text.split("\n")
    out: list[str] = []

    for line in lines:
        # 5. 纯 div 指令行（::: xxx / :::），删除
        if re.fullmatch(r"::+\s*\S*\s*", line):
            continue

        # 4. 空锚点行 []{#xxx}，删除
        if re.fullmatch(r"\[\]\{#[\w.]+}", line.strip()):
            continue

        # 2. 图片：去掉行内属性 ![](path){attrs}
        line = re.sub(r"(!\[[^\]]*\]\([^)]*\))\{[^}]*}", r"\1", line)

        # 1. 行内 span 属性：[文本]{attrs} → 文本；{=html} → 空
        line = re.sub(r"\[([^\]\n]*)\]\{=html}", r"\1", line)
        line = re.sub(r"\[([^\]\n]*)\]\{([^}]*)\}", r"\1", line)

        # 6. 兜底：行内残留属性（不在图片/span 里的 {attrs}）
        #    先保护图片语法再处理
        line = re.sub(r"\{[^}]*}", "", line)

        out.append(line)

    # 清理残留的空 div 行（可能因删除内容产生的空行）
    result = "\n".join(out)
    # 压缩 3 个以上连续空行为 2 个
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result


def main() -> None:
    if len(sys.argv) != 3:
        print("用法: python clean_md.py 输入.md 输出.md", file=sys.stderr)
        sys.exit(1)

    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    text = src.read_text(encoding="utf-8")
    cleaned = clean(text)
    dst.write_text(cleaned, encoding="utf-8")
    print(f"完成: {src} -> {dst}")
    print(f"行数: {len(text.splitlines())} -> {len(cleaned.splitlines())}")


if __name__ == "__main__":
    main()
