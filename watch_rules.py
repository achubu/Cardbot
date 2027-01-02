"""Decides whether a listing or sale title is the same card as a watched one."""
import re

import versions

JP = r"japan|\bjpn?\b|\bjap\b"
NEVER = (r"\blots?\b|\(?\b\d+ cards\b|\d (?:card )?set\b|\bsigned\b|proxy|custom|reprint|replica|"
         r"korean|chinese|\berror\b|choose|\bpick\b|empty|read desc")


def same(card, title):
    """card: {"need": [...], "ban": [...]} of regular expressions, where JP means
    any way of writing Japanese. Autograph cards say so in "need"."""
    t = versions.stars(title)
    if versions.different(t, card.get("no"), card.get("year"), " ".join(
            str(card.get(k) or "") for k in ("name", "set", "version"))):
        return False
    fix = lambda p: JP if p == "JP" else p
    return (not re.search(NEVER, t)
            and all(re.search(fix(p), t) for p in card["need"])
            and not any(re.search(fix(p), t) for p in card["ban"]))
