"""Dòng lệnh: ticket-triage show|advance --history FILE --cursor FILE."""
from __future__ import annotations

import argparse
import json
import os
import sys

from .cursor import CursorStore
from .errors import CursorError, LedgerError, LlmError
from .history import MAX_WINDOW_LINES, HistoryReader
from .exporter import export_csv
from .guards import REVIEW_PREFIX
from .inbox import scan_inbox
from .ledger import TicketLedger
from .roster import load_roster
from .pipeline import process_group
from .llm import OpenAiCompatClient
from .triage import propose_tickets


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ticket-triage")
    parser.add_argument("--history", help="file lịch sử JSONL của một nhóm (show, advance)")
    parser.add_argument("--cursor", help="file cursor JSON (show, advance)")
    parser.add_argument("--history-dir", help="thư mục chứa <nhóm>.jsonl (status)")
    parser.add_argument("--cursor-dir", help="thư mục chứa <nhóm>.json (status, run)")
    parser.add_argument("--ledger", help="file sổ ticket ledger.jsonl (run, tickets)")
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="in các tin mới kể từ cursor")
    show.add_argument("--limit", type=int, default=MAX_WINDOW_LINES)
    adv = sub.add_parser("advance", help="dời cursor tới dòng N")
    adv.add_argument("line", type=int)
    propose = sub.add_parser("propose", help="gọi model đề xuất ticket cho các tin mới (chỉ in, không ghi sổ, không dời cursor)")
    propose.add_argument("--limit", type=int, default=MAX_WINDOW_LINES)
    run = sub.add_parser("run", help="xử lý mọi nhóm còn tin: model đề xuất -> ghi sổ -> dời cursor")
    run.add_argument("--limit", type=int, default=MAX_WINDOW_LINES)
    run.add_argument("--dry-run", action="store_true", help="gọi model nhưng không ghi sổ, không dời cursor")
    tk = sub.add_parser("tickets", help="liệt kê ticket trong sổ")
    tk.add_argument("--review", action="store_true", help="chỉ ticket [Cần xem] còn mở")
    tk.add_argument("--csv", metavar="FILE", help="xuất toàn bộ ticket ra file CSV (mở được bằng Excel)")
    sub.add_parser("jira-push", help="đẩy ticket trong sổ lên Jira (cần JIRA_ENABLED=1; mặc định tắt)")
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
    if args.command == "run":
        if not (args.history_dir and args.cursor_dir and args.ledger):
            parser.error("run cần --history-dir, --cursor-dir và --ledger")
        return _run_all(args, client)
    if args.command == "jira-push":
        if not args.ledger:
            parser.error("jira-push cần --ledger")
        return _run_jira(args, client)
    if args.command == "tickets":
        if not args.ledger:
            parser.error("tickets cần --ledger")
        return _run_tickets(args)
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


def _run_all(args: argparse.Namespace, client) -> int:
    """Mỗi nhóm một cửa sổ. Lỗi ở một nhóm không chặn nhóm khác; có lỗi thì thoát mã 1."""
    from pathlib import Path

    try:
        statuses = [s for s in scan_inbox(args.history_dir, args.cursor_dir) if s.pending]
        if not statuses:
            return 0
        client = client or OpenAiCompatClient.from_env()
    except (CursorError, LlmError) as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    ledger = TicketLedger(args.ledger)
    failed = False
    internal = {x.strip() for x in os.environ.get("TICKET_INTERNAL_GROUPS", "").split(",") if x.strip()}
    roster = load_roster(args.history_dir, internal, os.environ.get("TICKET_ROSTER_FILE") or Path(args.cursor_dir).parent / "roster.json")
    quiet = float(os.environ.get("TICKET_QUIET_SECONDS", "120"))
    # ID Zalo nhân viên (cách nhau dấu phẩy) để không gắn "[Cần xem]" cho tin của họ
    staff_ids = frozenset(x.strip() for x in os.environ.get("TICKET_STAFF_IDS", "").split(",") if x.strip())
    for st in statuses:
        try:
            res = process_group(
                st.group_id,
                Path(args.history_dir) / f"{st.group_id}.jsonl",
                Path(args.cursor_dir) / f"{st.group_id}.json",
                ledger, client, args.limit, args.dry_run,
                staff_ids=staff_ids, roster=roster, quiet_seconds=quiet,
            )
        except (CursorError, LlmError, LedgerError) as exc:
            print(f"LỖI nhóm {st.group_id}: {exc} (cursor giữ nguyên)", file=sys.stderr)
            failed = True
            continue
        if res.skipped:
            print(f"{st.group_id}\tbỏ lượt: {res.skipped}")
        for warning in res.warnings:
            print(f"CẢNH BÁO nhóm {st.group_id}: {warning}", file=sys.stderr)
        print(f"{st.group_id}\ttạo={len(res.created)} {' '.join(res.created)}\ttrùng={len(res.duplicates)}\tcursor->{res.advanced_to}")
    return 1 if failed else 0


def _run_tickets(args: argparse.Namespace) -> int:
    try:
        tickets = TicketLedger(args.ledger).tickets()
        if args.csv:
            export_csv(tickets, args.csv)
            print(f"Đã xuất {len(tickets)} ticket ra {args.csv}")
            return 0
        if args.review:
            tickets = [t for t in tickets if t["title"].startswith(REVIEW_PREFIX) and t["status"] == "open"]
        for t in tickets:
            print(f"{t['key']}\t{t['status']}\t{t['group_id']}\t{t['request_type']}\t{t['title']}")
    except LedgerError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    return 0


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




def _form_builder():
    """Dựng mẫu Jira (giống bản Windows) khi biết thư mục lịch sử; không thì dùng mẫu đơn giản."""
    from pathlib import Path

    from .jira_form import DEFAULT_SLA_MINUTES, build_form, group_names

    hist = os.environ.get("ZALO_HISTORY_DIR")
    if not hist:
        return None
    hist_dir = Path(hist)
    db = Path(os.environ.get("ZALO_DB_FILE") or hist_dir.parent / "zalo-logs.db")
    names = group_names(db)
    internal = {x.strip() for x in os.environ.get("TICKET_INTERNAL_GROUPS", "").split(",") if x.strip()}
    sla = int(os.environ.get("TICKET_SLA_MINUTES", DEFAULT_SLA_MINUTES))
    return lambda t: build_form(t, hist_dir, names, internal, sla)


def _run_jira(args: argparse.Namespace, api) -> int:
    from .jira import JiraConfig, JiraError, client_from_env, push_tickets

    try:
        cfg = JiraConfig.from_env()
        if not cfg.enabled:
            print("Jira đang TẮT (đặt JIRA_ENABLED=1 để bật).")
            return 0
        builder = _form_builder()
        rep = push_tickets(TicketLedger(args.ledger), api or client_from_env(), cfg, form_builder=builder)
    except (JiraError, LedgerError) as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 2
    print(f"Jira: tạo={len(rep.created)} {' '.join(rep.created)} đóng={len(rep.closed)} mở lại={len(rep.reopened)} lỗi={len(rep.errors)}")
    for e in rep.errors:
        print(f"CẢNH BÁO: {e}", file=sys.stderr)
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
