"""Các lỗi riêng của ticket-triage."""


class TicketTriageError(Exception):
    """Lỗi gốc của gói."""


class CursorError(TicketTriageError):
    """Cursor bị dời sai (ngoài khoảng cho phép) hoặc file cursor hỏng."""
