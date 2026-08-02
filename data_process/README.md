# EPUB → Markdown 转换流水线（pandoc + 清理）

把 EPUB 转成干净的 Markdown，供 BookEspresso 流水线使用。

## 一键转换（推荐）

```bash
bash data_process/epub2md.sh "example1/资本论 作者：马克思.epub"
# 输出: 与 epub 同目录、同名 .md + Images/；可加第二个参数指定输出路径
```

脚本内部依次完成：pandoc 转换 → 抽取图片 → 修正图片路径 → 清理 HTML 残留。

## 分步命令

### 1. 转换 + 抽取图片

```bash
PANDOC="D:/anaconda/envs/book-tutor/Library/bin/pandoc.exe"   # book-tutor 环境里的 pandoc 3.10

"$PANDOC" "example1/资本论 作者：马克思.epub" \
  -t markdown \
  --wrap=none \
  --markdown-headings=atx \
  --extract-media=example1 \
  -o "example1/资本论 作者：马克思.md"
```

**注意**：

- 图片路径已由脚本统一修正为 `Images/xxx`（相对路径或绝对路径输入均适用），旧命令中 `--extract-media` 多出一级目录的问题不再需要手动 sed
- pandoc 3.10 中 `--atx-headers` 已改名为 `--markdown-headings=atx`（旧参数会报 `Unknown option`）

### 2. 清理 HTML/pandoc 残留

```bash
python data_process/clean_md.py "example1/资本论 作者：马克思.md" "example1/资本论 作者：马克思.md"
```

清理项（全部验证为 0 残留）：

| 残留类型 | 示例 | 处理 |
| --- | --- | --- |
| 空锚点行 | `[]{#chapter_0.html}` | 整行删除 |
| div 指令 | `::: duokan-image-single` / `:::` | 整行删除 |
| 行内 span | `[第一篇]{.chapter-sequence-number}` | 保留正文去标记 |
| 图片属性 | `![](img.jpg){.picture-80}` | 去掉 `{...}` |
| 标题属性 | `## 第一卷 {.head}` | 去掉 `{...}` |
| 其他标记 | `{=html}`、`{style="..."}` | 去掉 |

已知小坑：转换后可能残留一行带尾随空格的 `::: `（如"著者"div 后），脚本已处理成对 div，但该行由 4 个冒号+空格构成、正则漏网时需手动 `sed -i 'Nd'` 删除。

### 3. 验证

```bash
# 图片引用全部有效
grep -oE 'Images/[^)"'"'"']+' "example1/资本论 作者：马克思.md" | sort -u | wc -l
ls example1/Images/ | wc -l   # 两者应相等

# 无任何 {xxx} 残留
grep -cE '\{[^}]*\}' "example1/资本论 作者：马克思.md"   # 应为 0
```

## 本项目实测数据（资本论）

| 项 | 值 |
| --- | --- |
| EPUB 图片总数 | 65 张（64 jpg + 1 logo.png，logo 未被正文引用） |
| md 引用图片 | 64 张，全部提取成功 |
| 标题数 | 39 |
| 清理前后行数 | 17707 → 17531 |
| 耗时 | 秒级 |

> pandoc 路径查找优先级见 `book_epub.py` 的 `find_pandoc()`（conda book-tutor 环境 → 系统 PATH → `PANDOC_PATH`）。
