"""为 Markdown 书中的图片添加 OCR 文字描述。

默认使用智谱视觉 API (glm-4.1v-thinking-flash)，也可切换为
opencode.ai 的 mimo-v2.5-free 模型。识别图片内容后，
在每个 `![](path)` 图片引用下方插入 `*[Image OCR]...[End OCR]*` 描述块。

Usage:
    python add_ocr.py path/to/book.md [--concurrency 5] [--retries 3] [--ocr-provider zhipu|mimo]
"""

import argparse
import asyncio
import base64
import os
import re
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv
from tqdm.asyncio import tqdm as atqdm

load_dotenv()

# OCR Provider 配置
OCR_PROVIDERS = {
    "zhipu": {
        "url": "https://open.bigmodel.cn/api/paas/v4/chat/completions",
        "model": "glm-4.1v-thinking-flash",
        "api_key_env": "ZHIPU_API_KEY",
    },
    "mimo": {
        "url": "https://opencode.ai/zen/v1/chat/completions",
        "model": "mimo-v2.5-free",
        "api_key_env": "OPENCODE_API_KEY",
    },
}

# 匹配图片引用行：![...](path)
IMAGE_RE = re.compile(r"^!\[.*?\]\((.+?)\)\s*$")
# 匹配已有的 OCR 标记
OCR_MARKER = "*[Image OCR]"

OCR_PROMPT = (
    "请用1到3句中文简要描述这张图片的内容。"
    "如果是图表、流程图、架构图等技术性图片，请描述其关键结构和含义；"
    "如果是照片或示例图，请描述其主要元素和场景。"
    "只输出描述文字，不要加标题或前缀。"
)


def find_images(md_text: str) -> dict[str, list[int]]:
    """提取所有图片引用，返回 {图片路径: [行号列表]} 的映射。"""
    result: dict[str, list[int]] = {}
    lines = md_text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        m = IMAGE_RE.match(line.rstrip())
        if m:
            path = m.group(1)
            result.setdefault(path, []).append(i)
    return result


def has_ocr_below(lines: list[str], img_line: int) -> bool:
    """检查图片引用行下方是否已有 OCR 标记。"""
    # 跳过空行，检查接下来的几行
    for j in range(img_line + 1, min(img_line + 4, len(lines))):
        stripped = lines[j].strip()
        if stripped == "":
            continue
        return stripped.startswith(OCR_MARKER)
    return False


def image_to_base64_url(image_path: str) -> str | None:
    """读取本地图片并转为 data URL。"""
    path = Path(image_path)
    if not path.exists():
        return None
    suffix = path.suffix.lower().lstrip(".")
    # 映射常见格式
    format_map = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "gif": "gif", "webp": "webp"}
    fmt = format_map.get(suffix, "jpeg")
    data = path.read_bytes()
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:image/{fmt};base64,{b64}"


async def ocr_single_image(
    client: httpx.AsyncClient,
    rel_path: str,
    image_path: str,
    api_key: str,
    provider: str,
    semaphore: asyncio.Semaphore,
    retries: int,
) -> tuple[str, str | None]:
    """对单张图片调用 OCR API，返回 (相对路径, 描述文本或 None)。"""
    data_url = image_to_base64_url(image_path)
    if data_url is None:
        print(f"  [跳过] 图片不存在: {rel_path}", file=sys.stderr)
        return rel_path, None

    conf = OCR_PROVIDERS[provider]
    payload = {
        "model": conf["model"],
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": OCR_PROMPT},
                ],
            }
        ],
        "stream": False,
        "temperature": 0.2,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    for attempt in range(1, retries + 1):
        async with semaphore:
            try:
                resp = await client.post(conf["url"], json=payload, headers=headers, timeout=60)
                resp.raise_for_status()
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                # 清理可能的 think 标签
                content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
                return rel_path, content
            except httpx.HTTPStatusError as e:
                # P1: 检测 429 Rate Limit，使用服务端 Retry-After
                if e.response.status_code == 429:
                    ra = e.response.headers.get("retry-after") or e.response.headers.get("Retry-After")
                    sleep_s = int(ra) if ra and ra.isdigit() else (30 * attempt)
                    reason = f"Rate Limit (429)"
                else:
                    sleep_s = 2 * attempt
                    reason = f"HTTP {e.response.status_code}"
                print(f"  [重试 {attempt}/{retries}] {rel_path}: {reason}: {e}", file=sys.stderr)
                if attempt < retries:
                    await asyncio.sleep(sleep_s)
            except Exception as e:
                print(f"  [重试 {attempt}/{retries}] {rel_path}: {e}", file=sys.stderr)
                if attempt < retries:
                    await asyncio.sleep(2 * attempt)

    print(f"  [失败] 超过最大重试次数: {rel_path}", file=sys.stderr)
    return rel_path, None


async def run_ocr(
    md_path: str,
    concurrency: int,
    retries: int,
    overwrite: bool,
    provider: str = "zhipu",
) -> None:
    """读取 .md 文件，为其中所有图片添加 OCR 描述，写回原文件。"""
    if provider not in OCR_PROVIDERS:
        print(f"Error: 未知 OCR provider: {provider} (可选: {', '.join(OCR_PROVIDERS)})", file=sys.stderr)
        sys.exit(1)

    conf = OCR_PROVIDERS[provider]
    api_key = os.environ.get(conf["api_key_env"])
    if not api_key:
        print(f"Error: 请设置环境变量 {conf['api_key_env']} (provider: {provider})", file=sys.stderr)
        sys.exit(1)

    md_file = Path(md_path)
    if not md_file.exists():
        print(f"Error: file not found: {md_path}", file=sys.stderr)
        sys.exit(1)

    md_text = md_file.read_text(encoding="utf-8")
    lines = md_text.splitlines(keepends=True)
    image_refs = find_images(md_text)

    if not image_refs:
        print("未找到图片引用")
        return

    # 去重：只为每个唯一路径调用一次 API
    unique_paths = list(image_refs.keys())
    # 如果不覆盖，过滤掉已有 OCR 标记的图片
    if not overwrite:
        to_process = []
        for path in unique_paths:
            first_line = image_refs[path][0]
            if not has_ocr_below(lines, first_line):
                to_process.append(path)
            else:
                print(f"  [已有OCR] {path}")
        unique_paths = to_process

    print(f"共 {len(image_refs)} 处引用，{len(unique_paths)} 张需处理")

    if not unique_paths:
        print("所有图片已有 OCR 描述，无需处理")
        return

    # 解析图片的绝对路径（相对于 .md 文件所在目录）
    base_dir = md_file.parent
    abs_paths = {}
    for path in unique_paths:
        abs_path = (base_dir / path).resolve()
        abs_paths[path] = str(abs_path)

    # 并发调用 OCR API
    semaphore = asyncio.Semaphore(concurrency)
    results: dict[str, str | None] = {}

    async with httpx.AsyncClient() as client:
        tasks = [
            ocr_single_image(client, p, abs_paths[p], api_key, provider, semaphore, retries)
            for p in unique_paths
        ]
        for coro in atqdm.as_completed(tasks, total=len(tasks), desc="OCR 处理中"):
            rel_path, desc = await coro
            results[rel_path] = desc

    # 将 OCR 描述插入 .md 文件
    insertions: dict[int, str] = {}  # 行号 -> 要插入的文本
    for path, positions in image_refs.items():
        desc = results.get(path)
        if desc is None:
            continue
        for line_num in positions:
            if not overwrite and has_ocr_below(lines, line_num):
                continue
            insertions[line_num] = f"\n{OCR_MARKER}\n{desc}\n[End OCR]*\n"

    # 从后往前处理，避免行号偏移
    new_lines = list(lines)
    for line_num in sorted(insertions.keys(), reverse=True):
        # overwrite 时先删除该图片下方的旧 OCR 块（可能有多份重复），再插入新描述
        if overwrite:
            j = line_num + 1
            while j < len(new_lines) and new_lines[j].strip() == "":
                j += 1
            while j < len(new_lines) and new_lines[j].strip().startswith(OCR_MARKER):
                k = j + 1
                while k < len(new_lines) and "[End OCR]*" not in new_lines[k]:
                    k += 1
                del new_lines[j : k + 1]
                # 继续检查是否有下一份重复的 OCR 块
                while j < len(new_lines) and new_lines[j].strip() == "":
                    j += 1
        text = insertions[line_num]
        # 在图片引用行后插入（保留该行的换行符）
        new_lines.insert(line_num + 1, text)

    output_text = "".join(new_lines)
    md_file.write_text(output_text, encoding="utf-8")

    success_count = sum(1 for v in results.values() if v is not None)
    fail_count = sum(1 for v in results.values() if v is None)
    print(f"\n完成! 成功 {success_count} / 失败 {fail_count} / 总引用 {len(image_refs)}")
    print(f"已写入: {md_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="为 Markdown 书中的图片添加 OCR 文字描述")
    parser.add_argument("book_path", help="Markdown 书文件路径")
    parser.add_argument("--concurrency", type=int, default=5, help="最大并发请求数 (默认 5)")
    parser.add_argument("--retries", type=int, default=3, help="每张图片最大重试次数 (默认 3)")
    parser.add_argument("--overwrite", action="store_true", help="覆盖已有的 OCR 描述")
    parser.add_argument("--ocr-provider", default="zhipu", choices=list(OCR_PROVIDERS.keys()),
                        help="OCR 服务商: zhipu (默认) / mimo")
    args = parser.parse_args()

    if not args.book_path.endswith(".md"):
        print("Error: 只支持 .md 文件", file=sys.stderr)
        sys.exit(1)

    asyncio.run(run_ocr(args.book_path, args.concurrency, args.retries, args.overwrite, args.ocr_provider))


if __name__ == "__main__":
    main()
