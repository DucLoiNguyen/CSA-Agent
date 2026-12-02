import unittest
from datetime import datetime

from ticket_triage.assign import Assigner, open_counts_of

CFG = {"assignees": [
    {"id": "a", "name": "A", "days": [1, 2, 3, 4, 5]},
    {"id": "b", "name": "B", "days": [6, 7]},
]}
WED = datetime(2026, 12, 2)   # thứ Tư
SAT = datetime(2026, 12, 5)


def win(*msgs):
    return [(i, {"message_id": m, "from_id": f}) for i, (m, f) in enumerate(msgs, 1)]


class AssignTest(unittest.TestCase):
    def test_khong_cau_hinh_thi_khong_giao(self):
        self.assertIsNone(Assigner().choose("m1", win(("m1", "u")), {}, WED))

    def test_nguoi_tra_loi_dau(self):
        who = Assigner.from_config(CFG).choose("m1", win(("m1", "u"), ("m2", "x"), ("m3", "b")), {}, WED)
        self.assertEqual(who.id, "b")

    def test_theo_lich_truc(self):
        a = Assigner.from_config(CFG)
        self.assertEqual(a.choose("m1", win(("m1", "u")), {}, WED).id, "a")
        self.assertEqual(a.choose("m1", win(("m1", "u")), {}, SAT).id, "b")

    def test_xoay_vong_khi_khong_co_lich(self):
        a = Assigner.from_config({"assignees": [{"id": "a"}, {"id": "b"}], "assign_order": ["round_robin"]})
        self.assertEqual(a.choose("m1", win(("m1", "u")), {"a": 3, "b": 1}, WED).id, "b")

    def test_dem_ticket_mo(self):
        self.assertEqual(open_counts_of([{"status": "open", "assignee_id": "a"}, {"status": "resolved", "assignee_id": "a"}]), {"a": 1})


if __name__ == "__main__":
    unittest.main()
