"""A token containing non-ASCII characters must be refused with 403, not
crash the request with a 500 (hmac.compare_digest raises TypeError on
non-ASCII text)."""

from app.api import routes
from app.api.server import OrionAPIServer
from app.security_compare import tokens_match
from app.televisions.manager import TelevisionManager


print("=" * 60)
print("TOKEN COMPARISON TEST")
print("=" * 60)
print()

# ---- The helper -----------------------------------------------------------

assert tokens_match("abc123", "abc123") is True
assert tokens_match("abc123", "abc124") is False
assert tokens_match("abc123", "abc12") is False
assert tokens_match("", "") is True
assert tokens_match("", "abc") is False
assert tokens_match(None, "abc") is False
assert tokens_match("abc", None) is False
assert tokens_match(None, None) is True
assert tokens_match("café", "café") is True
assert tokens_match("café", "cafe") is False
assert tokens_match("☃", "abc") is False
assert tokens_match("abc", "☃") is False
assert tokens_match("\ud800", "abc") is False
assert tokens_match(b"abc", "abc") is True
assert tokens_match(12345, "12345") is True

print("✓ tokens_match: equal, unequal, empty, None and non-ASCII cases")

# ---- Routes ---------------------------------------------------------------

client = OrionAPIServer().app.test_client()

NON_ASCII = "café-☃-д"

# Form-token routes: audio override, Setup receiver check, player detection
# and the discovered-service add route all compare a submitted token.
for path, data in (
    ("/audio-guidance/override", {"format": "DTS:X"}),
    ("/setup/receiver-input-check", {"receiver_adapter": "none"}),
    ("/players/detect", {}),
    ("/services/discovered/anything/add", {}),
    ("/setup/restart", {}),
):
    with_ascii = client.post(path, data={**data, "token": "wrong"})
    assert with_ascii.status_code == 403, (path, with_ascii.status_code)

    with_unicode = client.post(path, data={**data, "token": NON_ASCII})
    assert with_unicode.status_code == 403, (path, with_unicode.status_code)

print("✓ A non-ASCII token gets 403, not 500, on the token-protected routes")

# History delete forms use a cookie + form value.
client.set_cookie(routes.history_token_cookie, NON_ASCII, path="/history")
history = client.post(
    "/history/anything/delete", data={"token": NON_ASCII}
)
assert history.status_code == 403, history.status_code

print("✓ A non-ASCII history token gets 403")


# ---- Television manager ---------------------------------------------------

class _Store:

    def get(self, key, default=None):
        return default


manager = TelevisionManager.__new__(TelevisionManager)
manager.access_token = lambda: "ascii-token"
assert manager.verify_access_token("ascii-token") is True
assert manager.verify_access_token("other") is False
assert manager.verify_access_token(NON_ASCII) is False
assert manager.verify_access_token(None) is False

print("✓ The television pairing token check handles non-ASCII input")

print()
print("✓ Token comparison test passed")
