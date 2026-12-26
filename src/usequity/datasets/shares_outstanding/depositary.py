"""What one American depositary share represents, as a filing cover's 12(b) title states it."""

from __future__ import annotations

import re

_UNITS = {
    w: i
    for i, w in enumerate(
        "one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen".split(),
        1,
    )
}
_TENS = {
    w: 10 * i
    for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
}
_SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000}
_PARTS = {
    "half": 2,
    "third": 3,
    "quarter": 4,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "eighth": 8,
    "tenth": 10,
    "twentieth": 20,
    "fortieth": 40,
    "fiftieth": 50,
    "hundredth": 100,
}
_WORDS = sorted([*_UNITS, *_TENS, *_SCALES, *_PARTS, "and"], key=len, reverse=True)
#: Without spaces "ten thousand" starts like "tenth" and "eight hundred" like "eighth".
_WORD = re.compile("|".join(rf"{w}(?!ousand|undred)" if w in _PARTS else w for w in _WORDS))
_DIGITS = re.compile(r"(\d+(?:\.\d+)?)(?:/(\d+))?")
#: Filers lose spaces ("representingtenordinary"), so titles are read without any.
_NOISE = re.compile(r"[^a-z0-9./]+")
_REPRESENTS = re.compile(
    r"represent(?:ing|edby|s)?"
    r"(?:therightstoreceive|therighttoreceive|aninterestin|beneficialownershipof)?"
)
_EVERY = re.compile(r"(?:every|each)")
_SHARE = re.compile(
    r"a?(?:$|\d+p|of|fully|paid|new|registered|bearer|nonvoting|voting|class|series|ordinary|common"
    r"|equity|preferred|preference|deposited|[a-z&]{0,24}?share)"
)


def american(title: str) -> bool:
    """Whether a title names American depositary shares (not a bank's preferred depositary shares)."""
    lower = title.lower()
    joined = re.sub(r"\s+", "", lower)
    return bool(re.search(r"americandeposit[ao]ry", joined) or re.search(r"\bad[sr]s?\b", lower))


def _number(text: str) -> tuple[float, int] | None:
    """The number *text* starts with, and where it ends: ``twelve``, ``five(5)``, ``1/2``."""
    if found := _DIGITS.match(text):
        value = float(found[1]) / (float(found[2]) if found[2] else 1.0)
        return (value, found.end()) if value > 0 else None
    total, current, whole, at, seen = 0.0, 0.0, 0.0, 0, False
    while found := _WORD.match(text, at):
        word = found[0]
        if word == "and":
            if not seen or not _WORD.match(text, found.end()):
                break
            whole = total + current
        elif word in _PARTS:
            if not seen and word != "half":
                return None
            # "four and one half": the part after "and" is the fraction.
            part = (total + current - whole) if seen else 1.0
            total, current = whole, part / _PARTS[word]
            seen, at = True, found.end()
            break
        elif word in _SCALES:
            current = (current or 1.0) * _SCALES[word]
            if word != "hundred":
                total, current = total + current, 0.0
        else:
            current += _UNITS.get(word) or _TENS[word]
        seen, at = True, found.end()
    if not seen:
        return None
    value = total + current
    # A numeral repeated in brackets, "five (5)", has to agree with the word.
    again = _DIGITS.match(text, at)
    if again and not text.startswith("p", again.end()):  # not a par value, "four 25p shares"
        if float(again[1]) / (float(again[2]) if again[2] else 1.0) != value:
            return None
        at = again.end()
    return value, at


def ratio(title: str) -> float | None:
    """Shares one ADS represents, or null when *title* does not say.

    ``each representing five ordinary shares`` is 5; ``every two ADSs representing
    three shares`` is 1.5.
    """
    text = _NOISE.sub("", title.lower().replace(",", ""))
    text = re.sub(r"(?<!\d)[./]|[./](?!\d)", "", text)
    values = set()
    for found in _REPRESENTS.finditer(text):
        number = _number(text[found.end() :])
        if number is None:
            continue
        value, end = number
        if not _SHARE.match(text, found.end() + end):
            continue
        for every in _EVERY.finditer(text, 0, found.start()):
            several = _number(text[every.end() :])
            if several and re.match(r"american|ads", text[every.end() + several[1] :]):
                value /= several[0]
                break
        values.add(value)
    return values.pop() if len(values) == 1 else None


def per_security(own: list[str] | None, every: list[str] | None, *, typed: bool) -> float | None:
    """What one security represents: 1 for a plain share, null for an ADS of unknown ratio.

    *own* are the titles beside the security's ticker, *every* all the cover's
    (read when there is none of its own); *typed* says the security master has it
    as an ADR, whatever the cover calls it.
    """
    for titles in (own or [], every or []):
        named = [title for title in titles if american(title)]
        ratios = {found for found in map(ratio, named) if found is not None}
        if len(ratios) == 1:
            return ratios.pop()
        # "Ordinary Shares" beside the same ticker: the ADSs became, or are, one share each.
        if titles and not typed:
            return None if len(named) == len(titles) or ratios else 1.0
        if named and titles is own:
            return None
    return None if typed else 1.0
