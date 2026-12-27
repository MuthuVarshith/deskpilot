"""The short film shows only what passed, and says when it is faster."""

from evals.demo_cut import cuts


def mark(at, what, **more):
    return {"at": at, "what": what, **more}


MARKS = [mark(1, "begin", part="plan"), mark(5, "model"), mark(9, "shown"), mark(12, "yes"),
         mark(30, "done"), mark(33, "end", part="plan"),
         mark(34, "begin", part="book"), mark(50, "asked", text="Enter the sign-in code"),
         mark(90, "done"), mark(94, "end", part="book")]


def test_a_failed_part_is_not_shown():
    got = cuts(MARKS, {"plan"}, 100)
    assert got and max(b for _, b, _, _ in got) == 33
    assert cuts(MARKS, set(), 100) == []


def test_pieces_follow_each_other_and_a_question_is_shown_at_its_own_speed():
    got = cuts(MARKS, {"plan", "book"}, 92)
    assert all(a[1] <= b[0] for a, b in zip(got, got[1:], strict=False))
    assert next(s for a, _, s, _ in got if a == 50) == 1
    assert got[-1][1] == 92                         # not past the end of the film


def test_the_full_window_comes_first():
    got = cuts([mark(0, "begin", part="window"), mark(5, "started"), mark(9, "done"),
                mark(14, "settings"), mark(20, "end", part="window"),
                *({**m, "at": m["at"] + 20} for m in MARKS)], {"window", "plan"}, 200)
    assert [x[:2] for x in got[:4]] == [(0, 5), (5, 9), (9, 14), (14, 20)]
    assert got[4][0] == 21
