"""Dòng lệnh: ticket-triage show|advance --history FILE --cursor FILE."""
from __future__ import annotations

import argparse
import sys

from .cursor import CursorStore
from .errors import CursorError
from .history import MAX_WINDOW_LINES, HistoryReader


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ticket-triage")
    parser.add_argument("--history", required=True, help="file lịch sử JSONL của một nhóm")
    parser.add_argument("--cursor", required=True, help="file cursor JSON")
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="in các tin mới kể từ cursor")
    show.add_argument("--limit", type=int, default=MAX_WINDOW_LINES)
    adv = sub.add_parser("advance", help="dời cursor tới dòng N")
    adv.add_argument("line", type=int)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
        cursor.advance(args.line, history.total_lines())
        print(f"Đã dời cursor tới dòng {args.line}")
        return 0
    except CursorError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
