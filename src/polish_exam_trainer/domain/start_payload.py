"""Parsing of the deep-link parameter: t.me/<bot>?start=<payload>.

Supported forms:
    src_<source>  - where the user came from, e.g. src_facebook_01
    ref_<code>    - referral code of the user who sent the invite
"""

import re
from dataclasses import dataclass

# Telegram limits the start parameter to 64 characters from this alphabet.
MAX_PAYLOAD_LENGTH = 64
_VALUE = re.compile(r"[A-Za-z0-9_-]+")

SOURCE_PREFIX = "src_"
REFERRAL_PREFIX = "ref_"


@dataclass(frozen=True)
class StartPayload:
    source: str | None = None
    referral_code: str | None = None


def parse_start_payload(payload: str | None) -> StartPayload:
    if not payload or len(payload) > MAX_PAYLOAD_LENGTH:
        return StartPayload()

    for prefix in (SOURCE_PREFIX, REFERRAL_PREFIX):
        if payload.startswith(prefix):
            value = payload.removeprefix(prefix)
            if not _VALUE.fullmatch(value):
                return StartPayload()
            if prefix == SOURCE_PREFIX:
                return StartPayload(source=value)
            return StartPayload(referral_code=value)

    return StartPayload()
