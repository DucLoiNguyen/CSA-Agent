"""Dòng lệnh: ticket-triage show|advance --history FILE --cursor FILE."""
from __future__ import annotations

import argparse
import json
import sys

from .cursor import CursorStore
from .errors import CursorError, LlmError
from .history import MAX_WINDOW_LINES, HistoryReader
from .inbox import scan_inbox
from .llm import OpenAiCompatClient
from .triage import propose_tickets


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ticket-triage")
    parser.add_argument("--history", help="file lịch sử JSONL của một nhóm (show, advance)")
    parser.add_argument("--cursor", help="file cursor JSON (show, advance)")
    parser.add_argument("--history-dir", help="thư mục chứa <nhóm>.jsonl (status)")
    parser.add_argument("--cursor-dir", help="thư mục chứa <nhóm>.json (status)")
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="in các tin mới kể từ cursor")
    show.add_argument("--limit", type=int, default=MAX_WINDOW_LINES)
    adv = sub.add_parser("advance", help="dời cursor tới dòng N")
    adv.add_argument("line", type=int)
    propose = sub.add_parser("propose", help="gọi model đề xuất ticket cho các tin mới (chỉ in, không ghi sổ, không dời cursor)")
    propose.add_argument("--limit", type=int, default=MAX_WINDOW_LINES)
    status = sub.add_parser("status", help="liệt kê nhóm còn tin chưa xử lý (im lặng nếu không có)")
    status.add_argument("--all", action="store_true", help="in cả nhóm không có tin chờ")
    return parser


def main(argv: list[str] | None = None, client=None) -> int:
    """`client` chỉ để test truyền model giả; chạy thật thì tạo từ biến môi trường."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "status":
        if not (args.history_dir and args.cursor_dir):
            parser.error("status cần --history-dir và --cursor-dir")
        return _run_status(args)
    if not (args.history and args.cursor):
        parser.error(f"{args.command} cần --history và --cursor")
    history = HistoryReader(args.history)
    cursor = CursorStore(args.cursor)
    try:
        if args.command == "show":
            current = cursor.get()
            messages = history.read_from(current, args.limit)
            print(f"cursor={current} tổng_dòng={history.total_lines()} tin_mới={len(messages)}")
            for number, msg in messages:
                print(f"{number}\t{msg.get('from_name', '?')}\t{msg.get('type', '')}\t{msg.get('text', '')}")
            return 0
        if args.command == "propose":
            window = history.read_from(cursor.get(), args.limit)
            drafts, warnings = propose_tickets(window, client or OpenAiCompatClient.from_env())
            for warning in warnings:
                print(f"CẢNH BÁO: {warning}", file=sys.stderr)
            print(json.dumps([d.to_dict() for d in drafts], ensure_ascii=False, indent=2))
            return 0
        cursor.advance(args.line, history.total_lines())
        print(f"Đã dời cursor tới dòng {args.line}")
        return 0
    except (CursorError, LlmError) as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2


def _run_status(args: argparse.Namespace) -> int:
    try:
        statuses = scan_inbox(args.history_dir, args.cursor_dir)
    except CursorError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    for st in statuses:
        if st.pending or args.all:
            print(f"{st.group_id}\tchờ={st.pending}\ttổng={st.total_lines}\tcursor={st.cursor}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
