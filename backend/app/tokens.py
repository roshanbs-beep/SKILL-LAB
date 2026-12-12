from __future__ import annotations

try:
    import tiktoken

    _ENCODER = tiktoken.get_encoding("cl100k_base")
    TOKEN_METHOD = "tiktoken cl100k_base (approximation)"
except Exception:
    _ENCODER = None
    TOKEN_METHOD = "char/4 heuristic (tiktoken cl100k_base offline fallback)"


def count_tokens(text: str) -> int:
    if not text:
        return 0
    if _ENCODER is not None:
        try:
            return len(_ENCODER.encode(text))
        except Exception:
            pass
    return max(1, (len(text) + 3) // 4)


def compute_reduction_pct(raw_tokens: int, condensed_tokens: int) -> float:
    if raw_tokens <= 0:
        return 0.0
    raw_pct = ((raw_tokens - condensed_tokens) / raw_tokens) * 100.0
    return round(max(0.0, min(100.0, raw_pct)), 1)
