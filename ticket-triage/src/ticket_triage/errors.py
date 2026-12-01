"""Các lỗi riêng của ticket-triage."""


class TicketTriageError(Exception):
    """Lỗi gốc của gói."""


class CursorError(TicketTriageError):
    """Cursor bị dời sai (ngoài khoảng cho phép) hoặc file cursor hỏng."""


class LlmError(TicketTriageError):
    """Không gọi được model hoặc phản hồi không dùng được."""


class LedgerError(TicketTriageError):
    """Sổ ticket bị hỏng hoặc không ghi được."""
