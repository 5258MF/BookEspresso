# **BookEspresso**

把一本书（Markdown 格式）喂给 AI，自动产出一整套学习材料：逐章总结、深入浅出的教案、核心知识点，乃至全书长文、有声书文稿和语音。

- **TTS（语音合成）**：使用目前免费的 [小米 MiMo-V2.5-TTS](https://github.com/funny-ck/mimo-v2.5-tts) API（OpenAI 兼容接口），将听感文稿合成为自然流畅的语音
- **OCR（图片替换为文本）**：调用目前免费的 [智谱 GLM-4.1v-thinking-flash](https://open.bigmodel.cn/) 视觉模型自动识别并描述书中的图片内容。

每个阶段都是一个独立的命令行脚本，可以单独运行，也可以串成流水线。底层基于 [Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python) 驱动 agent 逐章读原文、写产物，并可选切换到 Codex 作为后端。

## 示例产出

| 书名 | 产出 |
| --- | --- |
| 西方现代思想讲义 (刘擎) | [examples](examples/) |

## 工作流程

```
原书.md
  ├─ add_ocr        处理md中的图片，插入对图片的文字性描述，没有图片会自动跳过。
  ├─ book_summarize 逐章总结        → summaries/
  ├─ book_teach     生成教案        → <书目录>/NN-章节.md
  ├─ book_keypoints 提炼核心知识点   → keypoints/ + <书目录>/00-全书核心知识点.md
  ├─ book_skeleton  抽取目录骨架      → skeleton/
  ├─ book_breakdown 拆解全书框架      → <书目录>/<书名>_breakdown.md
  ├─ book_article   生成全书长文      → <书目录>/<书名>_article.md   ⚠️ 实验中：脚本当前只把 prompt 复制到剪贴板，需手动跑 agent
  ├─ book_restyle   调整长文文风      → <书目录>/<书名>_restyled.md   ⚠️ 依赖 book_article 产出
  ├─ book_audiobook 改写为听感文稿    → audiobook/NN-章节.md（基于教案）
  └─ book_tts       合成 .wav 语音    → audio/NN-章节.wav（基于听感稿）
```

`summarize` 是其余多数阶段的基础：它会切分章节、生成 `summaries/progress.json`，后续脚本据此定位每章在原文中的行号范围。

## 安装

需要 Python 3.10+。

```bash
pip install -r requirements.txt
```

可选：若需进行文档格式转换（如 HTML/DOCX/EPUB → Markdown），请先安装 pandoc 本体并添加一个 skill：

```bash
# 安装 pandoc 本体
conda install -c conda-forge pandoc

# 安装 pandoc skill（使智能体学会调用 pandoc进行格式转换）
npx -y skills add plinde/claude-plugins --skill pandoc --agent claude-code
```

## 环境变量

在运行前，需要在项目根目录创建 `.env` 文件，或通过环境变量配置以下 API Key：

| 变量名 | 说明 | 获取地址 |
|-------|------|---------|
| `ZHIPU_API_KEY` | 智谱 OCR（GLM-4.1v 视觉模型） | [GLM-4.1V-Thinking - 智谱AI开放文档](https://docs.bigmodel.cn/cn/guide/models/vlm/glm-4.1v-thinking) |
| `MIMO_API_KEY` | 小米 MiMo-V2.5-TTS 文本转语音 | [MiMo-TTS](https://github.com/funny-ck/mimo-v2.5-tts) |

可选配置（按需）：

| 变量名 | 说明 | 默认值 |
|-------|------|-------|
| `ANTHROPIC_AUTH_TOKEN` | Claude Agent SDK 认证 Token | - |
| `ANTHROPIC_BASE_URL` | Claude API 代理地址 | 未设置时走 SDK 内置默认 |
| `BOOK_TUTOR_AGENT_PROVIDER` | Agent 后端：`claude` 或 `codex` | `claude` |
| `LLM_MODEL` | 各阶段使用的 LLM 模型 | `claude-opus-4.7` |
| `BOOK_TUTOR_CODEX_BIN` | Codex CLI 可执行文件路径 | - |
| `BOOK_TUTOR_CODEX_SDK_PYTHON` | Codex SDK Python 路径 | - |

示例 `.env`：

```bash
ZHIPU_API_KEY=your_zhipu_key_here
MIMO_API_KEY=your_mimo_key_here
```

## 用法

只支持 `.md` 输入。一条命令跑完全流程（OCR → 总结 → 教案 → 知识点）：

```bash
# 一键跑完全部阶段
python book.py path/to/book.md

# 只跑总结 + 教案（跳过 OCR 和知识点）
python book.py path/to/book.md --skip-ocr --skip-keypoints

# 只跑教案（跳过 OCR 和总结）
python book.py path/to/book.md --skip-ocr --skip-summarize

# 单独跑某一步
python add_ocr.py "path/to/book.md"          # 只跑 OCR
python book_summarize.py "path/to/book.md"    # 只跑总结
python book_teach.py "path/to/book.md"        # 只跑教案
python book_keypoints.py "path/to/book.md"    # 只跑知识点
```

常用参数（多数脚本通用）：

- `--seqs 1,3,5` —— 只处理指定章节
- `--start-seq N` —— 从第 N 章开始（断点续传）
- `--skip-ocr` —— 跳过图片 OCR 描述
- `--skip-summarize` / `--skip-teach` / `--skip-keypoints` —— 跳过对应阶段
- `--ocr-concurrency N` —— OCR 最大并发数（默认 5）
- `--ocr-retries N` —— OCR 每张图片重试次数（默认 3）

各脚本的完整参数见文件顶部 docstring 或 `python <script>.py -h`。

## 参考来源

- `prompts/book_breakdown_lite.md`（脚本实际加载的版本）改写自 `prompts/book_breakdown.md`，后者基于 [lijigang/ljg-skills](https://github.com/lijigang/ljg-skills) 中的 skill 修改而来。
- 代码部分借鉴[forestpeas/book-tutor](https://github.com/forestpeas/book-tutor#)修改而来。

