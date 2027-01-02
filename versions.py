"""Signs in a title that it is not the same card. Used for every card, on top of the
words each card needs. The private inventory repository keeps a copy of this file."""
import re

FOREIGN = (r"\b(french|fran[cç]ais|german|deutsch|italian|italiano|spanish|espa[nñ]ol|portuguese|dutch|"
           r"polish|russian|thai|indonesian)\b")
OTHER = (r"\bjumbo\b|\boversized?\b|\btopps\b(?=.*pok[eé]mon)|\bmetal card\b|\bgold[- ]plated\b|"
         r"\bclassic collection\b|\b25th anniversary\b|\bcelebrations\b|\bdecklist\b|\bworld championship deck\b")
CODE = r"(?<![a-z0-9-])([a-z]{1,4}\d{0,2})\s?-\s?(\d{2,3})(?!\d)"
trim = lambda s: s.lstrip("0") or "0"


def plain(title):
    return str(title or "").lower().replace("é", "e")


def stars(text):
    """Dragon Ball sellers write the alternate art as "SCR*" or "1 star"."""
    t = plain(text)
    if not re.search(r"dragon ?ball|\bdbs?\b|fusion world|\bf[bps]\d|\bsb\d", t):
        return t
    return re.sub(r"\b(scr|sec|sr|uc|r|l|c)\s?[*\u2605\u2606](?![*\u2605\u2606])|\b1 star\b|\bscr star\b", r"\1 alt art ", t)


def super_art(text):
    """Dragon Ball's "Super Alt Art" is a far rarer card than the alternate art."""
    t = re.sub(r"(dragon ?ball|db|ball|z) super|super (card game|pre[- ]?release|rare|saiyan|hero)", " ", plain(text))
    return bool(re.search(r"\bsuper\b", t))


def other_number(number, title):
    """True if the title gives card numbers and none of them is this card's."""
    no, t = plain(number).strip(" #"), plain(title)
    m = re.fullmatch(r"([a-z]{1,4}\d{0,2})-(\d{2,3})", no)
    if m:
        codes = [(a, trim(b)) for a, b in re.findall(CODE, t) if a not in ("psa", "cgc", "bgs", "sgc", "ver", "vol", "no")]
        if codes:
            return (m[1], trim(m[2])) not in codes
        last = trim(m[2])
    elif re.fullmatch(r"\d{1,3}[a-z]?(/\d{2,3})?", no):
        last, _, size = no.partition("/")
        last = trim(last)
        full = [(trim(a), trim(b)) for a, b in re.findall(r"(?<![\d/])(\d{1,3}[a-z]?)\s?/\s?(\d{2,3})(?![\d/])", t)]
        if size and full:
            return (last, trim(size)) not in full
    else:
        return False
    marked = [trim(x) for x in re.findall(r"#\s?(\d{1,3}[a-z]?)(?![\w/-])", t)]
    return bool(marked) and last not in marked


def other_year(year, title):
    """True if every year in the title is far off, as with reprints. Sellers often miss by a few."""
    years = [int(y) for y in re.findall(r"(?<![\d#/-])(19[89]\d|20[0-4]\d)(?![\d/])", plain(title))]
    return str(year or "").isdigit() and bool(years) and all(abs(y - int(year)) > 3 for y in years)


def different(title, number="", year="", mine=""):
    """Why this title is another card, or "". "mine" is the card's own full description."""
    t, mine = plain(title), plain(mine)
    if re.search(FOREIGN, t) and not re.search(FOREIGN, mine):
        return "other language"
    if re.search(OTHER, t) and not re.search(OTHER, mine):
        return "other version"
    if re.search(r"dragon ?ball|\bdbs?\b|fusion world|\bf[bp]\d|\bsb\d", t + " " + mine) and super_art(t) != super_art(mine):
        return "other version"
    return "other number" if other_number(number, t) else "other year" if other_year(year, t) else ""
