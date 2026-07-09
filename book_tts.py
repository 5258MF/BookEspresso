"""把 book_audiobook.py 产出的听感稿转成 .wav 语音。

使用小米 MiMo-V2.5-TTS API（OpenAI 兼容接口）进行语音合成。

Usage:
    python book_tts.py <book_path> [--audiobook-dir path] [--output-dir path]
"""

import argparse
import base64
import json
import os
import re
import sys
import time

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

MIMO_API_URL = "https://api.xiaomimimo.com/v1"
MIMO_MODEL = "mimo-v2.5-tts"

DEFAULT_VOICE = "冰糖"
DEFAULT_STYLE = "温柔沉稳，像老师在讲课，语速适中"
MAX_CHUNK_CHARS = 4000
MAX_RETRIES = 6
RETRY_BACKOFF_SECONDS = [5, 15, 45, 90, 180, 500]


def build_client() -> OpenAI:
    api_key = os.environ.get("MIMO_API_KEY")
    if not api_key:
        print("Error: 缺少 MIMO_API_KEY，请在 .env 中设置", file=sys.stderr)
        sys.exit(1)
    return OpenAI(
        api_key=api_key,
        base_url=MIMO_API_URL,
        default_headers={"api-key": api_key},
    )


def detect_summary_dir(book_path: str) -> str | None:
    summary_dir = os.path.join(os.path.dirname(os.path.abspath(book_path)), "summaries")
    if os.path.exists(os.path.join(summary_dir, "progress.json")):
        return summary_dir
    return None


def load_audiobook_files(
    summary_dir: str, audiobook_dir: str, seqs: list[int] | None = None
) -> list[str]:
    """按 progress.json 顺序在 audiobook_dir 下找听感稿。"""
    with open(os.path.join(summary_dir, "progress.json"), encoding="utf-8") as f:
        progress = json.load(f)

    files: list[str] = []
    for seq_str in sorted(progress.keys(), key=int):
        seq = int(seq_str)
        if seqs and seq not in seqs:
            continue
        file_name = progress[seq_str]["file_name"]
        stem = os.path.splitext(file_name)[0]
        name = f"{seq:02d}-{stem}.md"
        audio_path = os.path.join(audiobook_dir, name)
        if not os.path.isfile(audio_path):
            print(f"Warning: 听感稿不存在，跳过: {audio_path}", file=sys.stderr)
            continue
        files.append(audio_path)
    return files


def split_text(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """先按空行切段落，再把超长段落按句号/问号/感叹号/分号拆，最后按 max_chars 贪心合并。"""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]

    pieces: list[str] = []
    for para in paragraphs:
        if len(para) <= max_chars:
            pieces.append(para)
            continue
        sentences = re.split(r"(?<=[。！？；!?;])", para)
        buf = ""
        for s in sentences:
            if not s:
                continue
            if len(s) > max_chars:
                if buf:
                    pieces.append(buf)
                    buf = ""
                for i in range(0, len(s), max_chars):
                    pieces.append(s[i : i + max_chars])
                continue
            if len(buf) + len(s) > max_chars:
                pieces.append(buf)
                buf = s
            else:
                buf += s
        if buf:
            pieces.append(buf)

    chunks: list[str] = []
    buf = ""
    for p in pieces:
        if not buf:
            buf = p
        elif len(buf) + 1 + len(p) <= max_chars:
            buf += "\n\n" + p
        else:
            chunks.append(buf)
            buf = p
    if buf:
        chunks.append(buf)

    return chunks


def synthesize_chunk(
    client: OpenAI,
    text: str,
    output_path: str,
    voice: str,
    style: str | None,
) -> tuple[bool, str, int]:
    """调用 MiMo-V2.5-TTS 合成单个 chunk，写入 wav 文件。

    返回 (成功标志, 错误信息, retry_after秒数)。
    当遇到 429 Rate Limit 时，retry_after 为服务端建议等待秒数（>0）。
    """
    messages = []
    if style:
        messages.append({"role": "user", "content": style})
    messages.append({"role": "assistant", "content": text})

    try:
        completion = client.chat.completions.create(
            model=MIMO_MODEL,
            messages=messages,
            audio={"format": "wav", "voice": voice},
        )
        message = completion.choices[0].message
        audio_bytes = base64.b64decode(message.audio.data)
        with open(output_path, "wb") as f:
            f.write(audio_bytes)
        return True, "", 0
    except Exception as e:
        # P1: 检测 429 Rate Limit，提取 Retry-After
        retry_after = 0
        resp = getattr(e, "response", None)
        if resp is not None and getattr(resp, "status_code", 0) == 429:
            ra = resp.headers.get("retry-after") or resp.headers.get("Retry-After")
            if ra:
                try:
                    retry_after = max(int(ra), 0)
                except (ValueError, TypeError):
                    pass
        return False, str(e), retry_after


def synthesize_file(
    client: OpenAI,
    text_path: str,
    output_path: str,
    voice: str,
    style: str | None,
    idx: int,
    total: int,
) -> bool:
    print(f"\n[{idx}/{total}] 开始: {os.path.basename(text_path)}")
    print(f"  输入: {text_path}")
    print(f"  输出: {output_path}")

    with open(text_path, encoding="utf-8") as f:
        text = f.read().strip()
    if not text:
        print("  跳过: 空文件", file=sys.stderr)
        return False

    chunks = split_text(text)
    n = len(chunks)
    print(f"  切分: {len(text)} 字符 -> {n} 段 (上限 {MAX_CHUNK_CHARS}/段)")

    stem = os.path.splitext(output_path)[0]
    part_paths: list[str] = []
    start_time = time.time()

    for i, chunk in enumerate(chunks, 1):
        part_path = output_path if n == 1 else f"{stem}.part{i:03d}.wav"
        part_paths.append(part_path)

        if os.path.exists(part_path) and os.path.getsize(part_path) > 0:
            print(f"  [{i}/{n}] 段已存在，跳过 | {os.path.getsize(part_path)/1024:.0f} KB")
            continue

        last_err = ""
        for attempt in range(1, MAX_RETRIES + 1):
            ok, err, retry_after = synthesize_chunk(client, chunk, part_path, voice, style)
            if ok:
                print(f"  [{i}/{n}] 段完成 | {len(chunk)} 字符 | {os.path.getsize(part_path)/1024:.0f} KB"
                      + (f" | 重试 {attempt - 1} 次" if attempt > 1 else ""))
                break
            last_err = err
            if os.path.exists(part_path):
                os.remove(part_path)
            if attempt < MAX_RETRIES:
                # P1: 429 Rate Limit 使用服务端建议的等待时间，否则用预设退避
                sleep_s = retry_after if retry_after > 0 else RETRY_BACKOFF_SECONDS[attempt - 1]
                reason = "Rate Limit (429)" if retry_after > 0 else "段合成失败"
                print(f"  [{i}/{n}] {reason} (第 {attempt}/{MAX_RETRIES} 次): {err}，{sleep_s}s 后重试",
                      file=sys.stderr)
                time.sleep(sleep_s)
        else:
            print(f"  [{i}/{n}] 段合成失败，已重试 {MAX_RETRIES} 次，放弃本章: {last_err}", file=sys.stderr)
            print(f"  已生成的 part 文件保留在: {os.path.dirname(output_path)}，下次运行会续传",
                  file=sys.stderr)
            return False

    if n > 1:
        import numpy as np
        import soundfile as sf
        all_audio = []
        sample_rate = None
        for p in part_paths:
            data, sr = sf.read(p)
            all_audio.append(data)
            sample_rate = sr
        merged = np.concatenate(all_audio)
        sf.write(output_path, merged, sample_rate)
        for p in part_paths:
            os.remove(p)

    elapsed = time.time() - start_time
    size_kb = os.path.getsize(output_path) / 1024
    print(f"[{idx}/{total}] 完成: {os.path.basename(text_path)} | 耗时: {elapsed:.1f}s | {size_kb:.0f} KB")
    return True


def tts_book(
    book_path: str,
    audiobook_dir: str,
    output_dir: str,
    summary_dir: str | None,
    voice: str,
    style: str | None,
    seqs: list[int] | None = None,
) -> None:
    book_path = os.path.abspath(book_path)
    audiobook_dir = os.path.abspath(audiobook_dir)
    output_dir = os.path.abspath(output_dir)

    summary_dir = summary_dir or detect_summary_dir(book_path)
    if not summary_dir:
        print("Error: 无法自动检测总结目录 (期望 <book_dir>/summaries/progress.json)，请用 --summary-dir 指定", file=sys.stderr)
        sys.exit(1)
    summary_dir = os.path.abspath(summary_dir)
    if not os.path.isfile(os.path.join(summary_dir, "progress.json")):
        print(f"Error: progress.json 不存在: {summary_dir}", file=sys.stderr)
        sys.exit(1)

    if not os.path.isdir(audiobook_dir):
        print(f"Error: 听感稿目录不存在: {audiobook_dir}", file=sys.stderr)
        sys.exit(1)

    audiobook_files = load_audiobook_files(summary_dir, audiobook_dir, seqs)
    if not audiobook_files:
        hint = f" (筛选 seqs={seqs})" if seqs else ""
        print(f"Error: progress.json 中没有可用的听感稿{hint} (检查 {audiobook_dir})", file=sys.stderr)
        sys.exit(1)

    os.makedirs(output_dir, exist_ok=True)
    client = build_client()

    total = len(audiobook_files)
    print(f"原书: {book_path}")
    print(f"听感稿目录: {audiobook_dir}")
    print(f"音频输出目录: {output_dir}")
    print(f"音色: {voice}")
    print(f"style: {style or '(无)'}")
    print(f"找到 {total} 份听感稿")

    book_start = time.time()
    succeeded = 0
    skipped = 0
    for idx, text_path in enumerate(audiobook_files, 1):
        stem = os.path.splitext(os.path.basename(text_path))[0]
        output_path = os.path.join(output_dir, f"{stem}.wav")
        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            print(f"\n[{idx}/{total}] 跳过 (已存在): {os.path.basename(text_path)} | {os.path.getsize(output_path)/1024:.0f} KB")
            succeeded += 1
            skipped += 1
            continue
        if synthesize_file(client, text_path, output_path, voice, style, idx, total):
            succeeded += 1

    total_elapsed = time.time() - book_start
    print(f"\n{'='*60}")
    print(f"全部完成! 成功 {succeeded}/{total} 份 (跳过 {skipped} 份已存在) | 总耗时: {total_elapsed:.1f}s | 输出: {output_dir}")
    print(f"{'='*60}")


def _default_audiobook_dir(book_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(book_path)), "audiobook")


def _default_output_dir(book_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(book_path)), "audio")


def main() -> None:
    parser = argparse.ArgumentParser(description="把听感稿目录里的所有 .md 转成 MiMo TTS .wav")
    parser.add_argument("book_path", help="原书 Markdown 文件路径 (用来定位听感稿和输出目录)")
    parser.add_argument("--summary-dir", default=None,
                        help="总结目录路径 (默认: <book_dir>/summaries/)")
    parser.add_argument("--audiobook-dir", default=None,
                        help="听感稿目录 (默认: <book_dir>/audiobook/)")
    parser.add_argument("--output-dir", default=None,
                        help="音频输出目录 (默认: <book_dir>/audio/)")
    parser.add_argument("--voice", default=DEFAULT_VOICE,
                        help=f"音色名称 (默认: {DEFAULT_VOICE}，可选: 茉莉/苏打/白桦)")
    parser.add_argument("--style", default=DEFAULT_STYLE,
                        help=f"风格指令，自然语言描述 (默认: {DEFAULT_STYLE})")
    parser.add_argument("--seqs", type=str, default=None,
                        help="只处理指定 seq 的听感稿，逗号分隔 (e.g. 1 或 1,3,5)")
    args = parser.parse_args()

    if not args.book_path.endswith(".md"):
        print("Error: 只支持 .md 文件", file=sys.stderr)
        sys.exit(1)

    book_path = os.path.abspath(args.book_path)
    if not os.path.isfile(book_path):
        print(f"Error: 原书文件不存在: {book_path}", file=sys.stderr)
        sys.exit(1)

    audiobook_dir = os.path.abspath(args.audiobook_dir or _default_audiobook_dir(book_path))
    output_dir = os.path.abspath(args.output_dir or _default_output_dir(book_path))
    if output_dir == audiobook_dir:
        print("Error: 输出目录不能与听感稿目录相同", file=sys.stderr)
        sys.exit(1)

    seqs = [int(c) for c in args.seqs.split(",")] if args.seqs else None
    style = args.style or None

    try:
        tts_book(book_path, audiobook_dir, output_dir, args.summary_dir,
                 args.voice, style, seqs)
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        os._exit(130)


if __name__ == "__main__":
    main()
