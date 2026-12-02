import unittest

from ticket_triage.rules import classify_followup, file_ticket_drafts, make_title, standard_title, unit_from_filename


def file_msg(name, mid="f1", sender="u1"):
    return (0, {"message_id": mid, "from_id": sender, "from_name": "Khách", "text": name, "type": "share.file"})


class RulesTest(unittest.TestCase):
    def test_don_vi_tu_ten_file(self):
        self.assertEqual(unit_from_filename("Danh sách GV THPT Hướng Hóa.xlsx"), "THPT Hướng Hóa")
        self.assertEqual(unit_from_filename("danh_sach_tao_tai_khoan_THCS_A.xls"), "THCS A")
        self.assertEqual(unit_from_filename("anh.png"), "")

    def test_tieu_de_chuan(self):
        self.assertEqual(make_title("THPT A", "create_account", "ds.xlsx"), "[THPT A] Tạo tài khoản: ds.xlsx")
        self.assertEqual(make_title("", "reset_password"), "[Chưa rõ đơn vị] Đặt lại mật khẩu")
        self.assertEqual(standard_title("Tạo tài khoản từ tệp Excel", "THPT A", "create_account"), "[THPT A] Tạo tài khoản: từ tệp Excel")
        self.assertEqual(standard_title("Khách không vào được", "", "other"), "[Chưa rõ đơn vị] Hỗ trợ: Khách không vào được")
        self.assertEqual(standard_title("[Cần xem] K: x", "", "other"), "[Cần xem] K: x")

    def test_file_ds_thanh_ticket(self):
        (d,) = file_ticket_drafts([file_msg("Danh sách THPT A.xlsx")], frozenset())
        self.assertEqual((d.unit, d.request_type, d.anchor_message_id), ("THPT A", "create_account", "f1"))

    def test_file_cua_nhan_vien_hoac_khong_phai_ds_bi_bo(self):
        self.assertEqual(file_ticket_drafts([file_msg("a.xlsx", sender="s1")], frozenset({"s1"})), [])
        self.assertEqual(file_ticket_drafts([file_msg("anh.png")], frozenset()), [])

    def test_chot_va_mo_lai(self):
        c = lambda t: classify_followup({"type": "chat.text", "text": t})
        self.assertEqual(c("Đã xong rồi, cảm ơn"), "close")
        self.assertEqual(c("Em vẫn lỗi ạ"), "reopen")
        self.assertEqual(c("Cảm ơn nhưng vẫn chưa được"), "reopen")
        self.assertIsNone(c("Anh ơi cho em hỏi"))


if __name__ == "__main__":
    unittest.main()
