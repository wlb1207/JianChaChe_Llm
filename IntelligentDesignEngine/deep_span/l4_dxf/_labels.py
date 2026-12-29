"""Remove organization names from section labels and desktop messages."""
from __future__ import annotations

from hashlib import sha256
import re

# Retain the old redaction contract for unqualified names without embedding
# those customer labels in source, generated documents or new test fixtures.
_RETIRED_ALIASES = {
    2: "ba6510b7389fa5f233c40bdc2a87d5f4b05ac9de50f207d73f43fb353000a46a",
    6: "80bb566d0cb2952666c3c4a399067ca6c48c2e03105bfbaf22c4010159d92141",
}
_CORPORATE = re.compile(
    r"[\u3400-\u9fffA-Za-z0-9]{0,32}(?:股份有限公司|有限公司|机械集团|\u91cd\u5de5)"
    r"|(?:[A-Za-z0-9_-]+\s+){0,3}\b(?:Co\.?\s*,?\s*Ltd|Corp|Inc|GmbH|LLC)\b\.?", re.I)


def neutral_label(text):
    """For display labels only. Never rewrite a filesystem path used for I/O."""
    text = _CORPORATE.sub("项目单位", text)
    output, i = [], 0
    while i < len(text):
        n = 6 if text[i].isascii() else 2
        token = text[i:i+n]
        if (len(token) == n and token.isalpha() and
                sha256(token.casefold().encode("utf8")).hexdigest() == _RETIRED_ALIASES[n]):
            output.append("项目单位")
            i += n
        else:
            output.append(text[i])
            i += 1
    return "".join(output)
