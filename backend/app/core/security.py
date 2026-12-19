"""Pseudonymisation for the shared cross-bank view.

HMAC-SHA256 with a secret key gives every account a stable pseudonymous ID, so banks can
pool transactions and still link the same account across contributions. This is
pseudonymisation, not anonymisation: anyone holding the secret, or enough side
information, can re-identify accounts.
"""

import hashlib
import hmac


def pseudonymize(account_id: str, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), account_id.encode("utf-8"), hashlib.sha256)
    return "PSN-" + digest.hexdigest()[:24]
