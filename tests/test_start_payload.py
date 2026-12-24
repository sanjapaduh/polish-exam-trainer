import pytest

from polish_exam_trainer.domain.start_payload import StartPayload, parse_start_payload


def test_source_is_parsed() -> None:
    assert parse_start_payload("src_facebook_01") == StartPayload(source="facebook_01")


def test_referral_code_is_parsed() -> None:
    assert parse_start_payload("ref_AB12cd") == StartPayload(referral_code="AB12cd")


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "",
        "garbage",
        "src_",
        "ref_",
        "src_fb<script>",
        "ref_AB 12",
        "src_" + "a" * 61,  # 65 characters, Telegram allows at most 64
    ],
)
def test_invalid_payload_is_ignored(payload: str | None) -> None:
    assert parse_start_payload(payload) == StartPayload()


def test_payload_of_maximum_length_is_accepted() -> None:
    source = "a" * 60  # "src_" + 60 = 64 characters

    assert parse_start_payload("src_" + source) == StartPayload(source=source)
