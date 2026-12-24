from polish_exam_trainer.domain.start_payload import REFERRAL_PREFIX


def referral_link(bot_username: str, referral_code: str) -> str:
    """Deep link that opens the bot with the inviter's code: t.me/<bot>?start=ref_<code>."""
    return f"https://t.me/{bot_username}?start={REFERRAL_PREFIX}{referral_code}"
