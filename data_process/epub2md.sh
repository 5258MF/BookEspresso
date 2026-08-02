#!/bin/bash
# EPUB → Markdown 一键转换 + 清理
# 用法: bash epub2md.sh <输入.epub> [输出.md]
# 示例: bash data_process/epub2md.sh "example1/资本论 作者：马克思.epub"
set -euo pipefail

PANDOC="${PANDOC_PATH:-D:/anaconda/envs/book-tutor/Library/bin/pandoc.exe}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

if [ $# -lt 1 ]; then
  echo "用法: bash epub2md.sh <输入.epub> [输出.md]" >&2
  exit 1
fi

EPUB="$1"
DIR="$(dirname "$EPUB")"
BASE="$(basename "$EPUB" .epub)"
MD="${2:-$DIR/$BASE.md}"

echo "==> pandoc 转换: $EPUB -> $MD"
"$PANDOC" "$EPUB" \
  -t markdown \
  --wrap=none \
  --markdown-headings=atx \
  --extract-media="$DIR" \
  -o "$MD"

# 修正图片引用路径为相对路径 Images/xxx：
#   - 绝对路径输入时 pandoc 会生成 C:/.../Images/xxx 的绝对引用
#   - 相对目录时可能生成 目录名/Images/xxx 的多一级引用
# 统一替换为 Images/xxx
echo "==> 修正图片路径 -> Images/"
sed -i -E 's|([A-Za-z]:/)?[^)]*Images/|Images/|g' "$MD"

echo "==> 清理 HTML 残留"
python "$SCRIPT_DIR/clean_md.py" "$MD" "$MD"

# 处理漏网之鱼：带尾随空格的 "::: " 行
sed -i '/^::: *$/d' "$MD"

echo "==> 完成: $MD"
