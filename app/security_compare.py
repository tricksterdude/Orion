import hmac


def tokens_match(supplied, expected):

    # hmac.compare_digest raises TypeError when given text containing
    # characters outside ASCII, which a browser (or a script on another
    # web page) can send as a token - that turned a plain "wrong token"
    # into an HTTP 500. Comparing UTF-8 bytes gives the same constant-time
    # answer for ASCII and a clean "no" for everything else.
    return hmac.compare_digest(
        _as_bytes(supplied),
        _as_bytes(expected),
    )


def _as_bytes(value):

    if value is None:
        return b""

    if isinstance(value, (bytes, bytearray)):
        return bytes(value)

    # "surrogatepass" so a lone surrogate from a malformed request is
    # still just a different value, never an encoding error.
    return str(value).encode("utf-8", "surrogatepass")
