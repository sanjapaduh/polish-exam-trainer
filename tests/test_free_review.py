"""The first mistakes are reviewed in full for everyone; the rest need an invited friend."""

from polish_exam_trainer.services.review import DetailedReview, ReviewItem, visible_items
from tests.factories import make_settings


def review_with(count: int) -> DetailedReview:
    items = [
        ReviewItem(
            position=n,
            question_text=f"q{n}",
            selected_option_text=None,
            correct_option_text="c",
            explanation="e",
            source_url="https://example.org",
        )
        for n in range(1, count + 1)
    ]
    return DetailedReview(attempt_id=1, items=items)


def test_three_mistakes_are_free_by_default() -> None:
    assert make_settings().free_review_items == 3


def test_locked_review_shows_the_first_three() -> None:
    shown, hidden = visible_items(review_with(5), unlocked=False, free_items=3)

    assert [item.position for item in shown] == [1, 2, 3]
    assert hidden == 2


def test_unlocked_review_shows_everything() -> None:
    shown, hidden = visible_items(review_with(5), unlocked=True, free_items=3)

    assert len(shown) == 5
    assert hidden == 0


def test_few_mistakes_are_all_free() -> None:
    shown, hidden = visible_items(review_with(2), unlocked=False, free_items=3)

    assert len(shown) == 2
    assert hidden == 0


def test_free_count_is_configurable() -> None:
    shown, hidden = visible_items(review_with(5), unlocked=False, free_items=1)

    assert len(shown) == 1
    assert hidden == 4
