"""把生成的教案（NN-*.md）拼接并转换为 EPUB 电子书。

从 01 开始拼接（00-全书核心知识点.md 是独立产物，不属于教案，不收录），
流程：拼接全部教案为一个临时 md → 一次性做中文引号修复（英文直引号 →
中文弯引号，见 fix_quotes 函数）→ pandoc 转换为 EPUB。
临时文件在书目录下生成，保证图片相对路径（images/...）正确解析，
转换结束后自动清理；原始教案文件不被修改。

Usage:
    python book_epub.py <book_path> [--output path]
"""

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

DEFAULT_PANDOC_CANDIDATES = [
    # conda 环境的常见位置
    r"D:\anaconda\envs\book-tutor\Library\bin\pandoc.exe",
    # 系统 PATH
    "pandoc",
]

_CJK_RE = re.compile(r"[一-鿿㐀-䶿]")
# 引号内容含 ASCII 字母（如英文词/专名）时保留直引号；其余（中文、纯数字/符号如 9·11）视为中文语境
_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")


def _is_cjk_context(content: str) -> bool:
    """判断引号包裹的内容是否属于中文语境（含中文，或纯数字/符号如 9·11）。"""
    if _CJK_RE.search(content):
        return True
    return not _ASCII_LETTER_RE.search(content)


def fix_quotes(text: str) -> tuple[str, int]:
    """把中文语境下的英文直引号修复为中文弯引号，返回 (新文本, 替换对数)。

    只替换引号包裹内容属于中文语境的引号对（含中文，或纯数字/符号如 9·11），
    纯英文内容（如 "alone"、'privilege'）保留直引号，避免误伤。
    """
    changed = 0

    def repl_double(m: re.Match) -> str:
        nonlocal changed
        content = m.group(1)
        if _is_cjk_context(content):
            changed += 1
            return "“" + content + "”"  # 直引号 → 中文弯引号
        return m.group(0)

    def repl_single(m: re.Match) -> str:
        nonlocal changed
        content = m.group(1)
        if _is_cjk_context(content):
            changed += 1
            return "‘" + content + "’"  # 直单引号 → 中文弯单引号
        return m.group(0)

    text = re.sub(r'"([^"\n]*)"', repl_double, text)
    text = re.sub(r"'([^'\n]*)'", repl_single, text)
    return text, changed


def find_pandoc() -> str:
    """定位 pandoc 可执行文件。"""
    for cand in DEFAULT_PANDOC_CANDIDATES:
        resolved = shutil.which(cand) if "/" not in cand and "\\" not in cand else cand
        if resolved and os.path.isfile(resolved):
            return resolved
    print("Error: 未找到 pandoc，请安装或设置 PANDOC_PATH 环境变量", file=sys.stderr)
    sys.exit(1)


def find_teach_files(book_dir: str) -> list[str]:
    """按编号找到所有教案文件（NN-*.md，跳过 00 开头）。"""
    files = []
    for path in glob.glob(os.path.join(book_dir, "[0-9][0-9]-*.md")):
        name = os.path.basename(path)
        if name.startswith("00-"):
            continue  # 全书核心知识点不是教案
        files.append(path)
    if not files:
        print(f"Error: {book_dir} 下没有教案文件 (NN-*.md)", file=sys.stderr)
        sys.exit(1)

    def sort_key(path: str) -> int:
        m = re.match(r"^(\d+)", os.path.basename(path))
        return int(m.group(1)) if m else 0

    return sorted(files, key=sort_key)


def epub_book(book_path: str, output: str | None = None) -> str:
    """把书目录下的教案（NN-*.md，跳过 00）拼接并转换为 EPUB。

    流程：拼接全部教案为一个临时 md → 一次性引号修复（fix_quotes）→ pandoc 转换。
    返回输出 EPUB 路径。
    """
    if not book_path.endswith(".md"):
        print("Error: 只支持 .md 文件", file=sys.stderr)
        sys.exit(1)

    book_path = os.path.abspath(book_path)
    if not os.path.isfile(book_path):
        print(f"Error: file not found: {book_path}", file=sys.stderr)
        sys.exit(1)

    book_dir = os.path.dirname(book_path)
    teach_files = find_teach_files(book_dir)

    stem = os.path.splitext(os.path.basename(book_path))[0]
    output_path = output or os.path.join(book_dir, f"{stem}_教案合集.epub")

    print(f"找到 {len(teach_files)} 份教案:")
    for f in teach_files:
        print(f"  {os.path.basename(f)}")

    pandoc = find_pandoc()
    print(f"\npandoc: {pandoc}")

    # 第一步：拼接所有教案为一个临时 md（00 已跳过）
    tmp_dir = tempfile.mkdtemp(dir=book_dir, prefix=".epub_tmp_")
    combined_path = os.path.join(tmp_dir, "_combined.md")
    try:
        with open(combined_path, "w", encoding="utf-8") as out:
            for f in teach_files:
                with open(f, encoding="utf-8") as fh:
                    text = fh.read()
                if not text.endswith("\n"):
                    text += "\n"
                out.write(text)
                out.write("\n\n")
        print(f"拼接: {len(teach_files)} 份教案 → {os.path.basename(combined_path)}")

        # 第二步：对拼接后的完整内容做一次引号修复
        with open(combined_path, encoding="utf-8") as fh:
            combined = fh.read()
        fixed, changed = fix_quotes(combined)
        with open(combined_path, "w", encoding="utf-8") as fh:
            fh.write(fixed)
        print(f"引号修复: {changed} 对直引号 → 中文弯引号")

        # 第三步：在书目录下用 pandoc 转换（临时文件在书目录下，图片相对路径可解析）
        cmd = [
            pandoc,
            combined_path,
            "-o", output_path,
            "--metadata", f"title={stem}·教案合集",
            "--metadata", "author=BookEspresso",
        ]
        print(f"输出: {output_path}")
        print("转换中...")
        result = subprocess.run(cmd, cwd=book_dir, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"Error: pandoc 转换失败:\n{result.stderr}", file=sys.stderr)
            sys.exit(1)
    finally:
        # 清理临时文件
        shutil.rmtree(tmp_dir, ignore_errors=True)

    size_kb = os.path.getsize(output_path) / 1024
    print(f"\n完成! {len(teach_files)} 份教案 → {output_path} ({size_kb:.0f} KB)")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="把教案 (NN-*.md) 拼接并转换为 EPUB")
    parser.add_argument("book_path", help="原书 Markdown 文件路径（用于定位教案目录）")
    parser.add_argument("--output", default=None, help="输出 EPUB 路径 (默认: <书目录>/<书名>_教案合集.epub)")
    args = parser.parse_args()

    epub_book(args.book_path, args.output)


if __name__ == "__main__":
    main()
