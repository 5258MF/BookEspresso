"""OCR 图片描述 → 逐章总结 → 生成教案 → 提炼知识点 → 教案合集 EPUB：一条命令跑完。

Usage:
    python book.py <book.md> [--ratio 0.4] [--output-dir path]
                             [--start-seq N] [--seqs 1,3,5]
                             [--skip-ocr] [--skip-summarize] [--skip-teach]
                             [--keypoints-dir path] [--skip-keypoints] [--skip-unify]
                             [--skip-epub]
"""

import argparse
import asyncio
import os
import sys

from add_ocr import run_ocr
from book_epub import epub_book
from book_keypoints import keypoints_book
from book_summarize import parse_ratio, summarize_book
from book_teach import detect_summary_dir, teach_book


async def run(
    book_path: str,
    ratio: float,
    output_dir: str,
    start_seq: int,
    seqs: list[int] | None,
    skip_ocr: bool,
    skip_summarize: bool,
    skip_teach: bool,
    keypoints_dir: str,
    skip_keypoints: bool,
    skip_unify: bool,
    ocr_concurrency: int,
    ocr_retries: int,
    ocr_provider: str,
    skip_epub: bool,
) -> None:
    if not skip_ocr:
        await run_ocr(book_path, ocr_concurrency, ocr_retries, overwrite=False, provider=ocr_provider)

    if not skip_summarize:
        await summarize_book(book_path, ratio, output_dir, start_seq, seqs)

    summary_dir = detect_summary_dir(book_path) or output_dir

    if not skip_teach:
        await teach_book(summary_dir, book_path, seqs, start_seq if start_seq > 1 else None)

    if not skip_keypoints:
        await keypoints_book(
            summary_dir,
            book_path,
            keypoints_dir,
            seqs,
            start_seq if start_seq > 1 else None,
            skip_unify,
        )

    if not skip_epub:
        epub_book(book_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="OCR → 总结 → 教案 → 知识点：一条命令跑完")
    parser.add_argument("book_path", help="书文件路径（.md 格式）")
    parser.add_argument("--ratio", default="0.4", help="压缩比: 总结 token = 本章原文 × ratio (默认 0.4，范围 0.05~1.0)")
    parser.add_argument("--output-dir", default=None, help="总结输出目录")
    parser.add_argument("--start-seq", type=int, default=1, help="从第 N chunk 开始 (各阶段共用)")
    parser.add_argument("--seqs", type=str, default=None, help="只处理指定chunk，逗号分隔")
    parser.add_argument("--skip-ocr", action="store_true", help="跳过图片 OCR 步骤")
    parser.add_argument("--skip-summarize", action="store_true", help="跳过章节总结步骤")
    parser.add_argument("--skip-teach", action="store_true", help="跳过教案生成步骤")
    parser.add_argument("--keypoints-dir", default=None, help="知识点输出目录")
    parser.add_argument("--skip-keypoints", action="store_true", help="跳过知识点提炼步骤")
    parser.add_argument("--skip-unify", action="store_true", help="跳过知识点统一合并步骤")
    parser.add_argument("--skip-epub", action="store_true", help="跳过教案合集 EPUB 转换步骤")
    parser.add_argument("--ocr-concurrency", type=int, default=5, help="OCR 最大并发请求数 (默认 5)")
    parser.add_argument("--ocr-retries", type=int, default=3, help="OCR 每张图片最大重试次数 (默认 3)")
    parser.add_argument("--ocr-provider", default="zhipu", choices=["zhipu", "mimo"],
                        help="OCR 服务商: zhipu (默认) / mimo")
    args = parser.parse_args()

    if not args.book_path.endswith(".md"):
        print("Error: 只支持 .md 文件", file=sys.stderr)
        sys.exit(1)

    if not os.path.isfile(args.book_path):
        print(f"Error: file not found: {args.book_path}", file=sys.stderr)
        sys.exit(1)

    book_path = args.book_path
    ratio = parse_ratio(args.ratio)
    book_dir = os.path.dirname(os.path.abspath(book_path))
    output_dir = args.output_dir or os.path.join(book_dir, "summaries")
    keypoints_dir = args.keypoints_dir or os.path.join(book_dir, "keypoints")
    seqs = [int(c) for c in args.seqs.split(",")] if args.seqs else None

    try:
        asyncio.run(
            run(
                book_path,
                ratio,
                output_dir,
                args.start_seq,
                seqs,
                args.skip_ocr,
                args.skip_summarize,
                args.skip_teach,
                keypoints_dir,
                args.skip_keypoints,
                args.skip_unify,
                args.ocr_concurrency,
                args.ocr_retries,
                args.ocr_provider,
                args.skip_epub,
            )
        )
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        os._exit(130)


if __name__ == "__main__":
    main()
