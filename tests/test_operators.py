from __future__ import annotations

from lsd.operators import OPERATORS, c_slots


def test_operator_names_in_spec_order():
    assert [n for n, _ in OPERATORS] == [
        "inversion", "transplant", "scaling", "constraint",
        "combine", "absurd", "persona", "worst_first",
    ]
    assert all(desc for _, desc in OPERATORS)


def test_c_slots():
    ops, cur = c_slots(0, set(), 6, 0.4)
    assert ops == ["inversion", "transplant", "scaling", "constraint", "combine", "absurd"] and cur == 6
    ops, _ = c_slots(6, {"scaling", "absurd"}, 6, 0.4)
    assert ops == ["scaling", "absurd", "persona", "worst_first", "inversion", "transplant"]


def test_c_slots_cursor_wraps():
    _, cur = c_slots(6, set(), 6, 0.4)
    assert cur == 4
