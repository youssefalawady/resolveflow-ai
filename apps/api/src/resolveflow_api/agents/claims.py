"""Verbatim customer claims, separate from case facts and authorization."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from resolveflow_api.domain.fingerprint import normalize_reference

# Classify each mention with its local context before resolving the whole turn.
NUMBER = re.compile(r"(?<!\w)\d+(?!\w)")
ORDER = re.compile(
    r"(?:\bord(?:er|re|r)?|(?:ال)?(?:أوردر|اوردر|طلب))"
    r"(?:\s+(?:id|number|no|num|هو|رقم|بتاعي|بتاعى|الصحيح|الصح|الجديد|is|was))*"
    r"[\s.:#=-]*(?:ord[- ]?)?$"
)
REJECT = re.compile(
    r"(?:\bnot|\binstead of|\brather than|\bwrong|\bمش|\bمو|\bليس|\bغلط|\bبدل)"
    r"(?:\s+(?:the|my|رقم|هو|ده))*[\s:،,=-]*$"
)
REPLACE = re.compile(r"(?:\bi (?:mean|meant)|\bcorrection|قصدي|اقصد|أقصد|تصحيح|الصح)[\s:،,=-]*$")
OTHER = re.compile(
    r"(?:price|amount|total|paid|cost|egp|usd|eur|gbp|quantity|qty|phone|mobile|tel|"
    r"product|model|sku|item|tracking|date|سعر|ثمن|مبلغ|دفعت|جنيه|كمية|عدد|تليفون|"
    r"هاتف|موبايل|منتج|موديل|تاريخ)(?:\s+(?:is|was|id|number|رقم|هو|بتاعي))*[\s:#=-]*$"
)
UNIT = re.compile(
    r"^\s*(?:egp|usd|eur|gbp|pounds?|dollars?|units?|pieces?|items?|pcs|جنيه|دولار|قطعة|قطع)\b"
    r"|^\s*[$€£]|^[./,:-]\d"
)
LIST = re.compile(r"(?:\bor|\band|أو|او|ولا|و|[,،/])\s*$")
NAME = re.compile(
    r"(?:\bmy (?:real |correct )?name (?:is|['’]s)|\bcall me|\bاسمي|\bإسمي)"
    r"[\s:]+",
    re.I,
)
INTRO = re.compile(r"^(?:(?:hi|hello|أهلا|اهلا)[,،! ]+)?(?:i am|i['’]m|أنا|انا)\s+", re.I)
STOP = re.compile(
    r"[\n,،.!?؟:;]|\s+(?:and|but|my|order|ورقم|رقم|و|الأوردر|الاوردر|عايز|عندي|معايا|والطلب|وطلب|والأوردر|والاوردر)\b",
    re.I,
)


def introduced_name(text: str, existing: str | None) -> str | None:
    explicit = NAME.search(text)
    intro = explicit or (INTRO.match(text.strip()) if not existing else None)
    if not intro:
        return None
    if re.search(r"(?:don't|do not|not|مش|ما)\s*$", intro.string[: intro.start()], re.I):
        return None
    name = STOP.split(intro.string[intro.end() :], maxsplit=1)[0].strip()
    words = name.split()
    if not 1 <= len(words) <= 5 or len(name) > 80:
        return None
    if not all(re.fullmatch(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", word) for word in words):
        return None
    if words[0].casefold() in {"not", "back", "later", "when", "at", "on", "مش", "بعد", "على"}:
        return None
    # Bare "I am" is weak evidence. Only use a short, name-like introduction
    # when the caller has not already supplied a name.
    if not explicit:
        if re.fullmatch(r"[ء-ي]+(?: [ء-ي]+){0,2}", name):
            if re.match(r"لسه|مستني|عايز|مش|عندي|بطلب|منتظر|محتاج|متضايق|بستنى", name):
                return None
        elif any(not word.istitle() for word in words):
            return None
    return name


def order_change(text: str) -> tuple[str | None, bool]:
    """Return one accepted order, or signal that selection must be suspended."""
    plain = normalize_reference(text)
    positive: set[str] = set()
    negative: set[str] = set()
    uncertain = False
    matches = list(NUMBER.finditer(plain))
    if re.fullmatch(r"\d{4,8}(?:\s*(?:or|and|أو|او|و|[,،/])\s*\d{4,8})+", plain):
        return None, True
    for index, token in enumerate(matches):
        number = token.group()
        left = plain[matches[index - 1].end() if index else 0 : token.start()]
        right = plain[token.end() :]
        label = ORDER.search(left)
        prefix = left[: label.start()] if label else left
        denied = bool(
            REJECT.search(prefix)
            or re.match(r"^\s+(?:(?:is|was)\s+(?:wrong|incorrect)|غلط)\b", right)
        )
        if (
            UNIT.search(right)
            or OTHER.search(left)
            or re.search(r"[$€£+]\s*$", left)
            or (index and re.fullmatch(r"[./:-]", left))
        ):
            if label:
                uncertain = True
            continue
        bare = bool(re.fullmatch(r"\d{4,8}[.!،]?", plain))
        correction = REPLACE.search(left) and re.match(
            r"(?:[\s.!،,?؟]*$|\s*[,،]|\s+(?:not|مش|instead of)\b)", right
        )
        alternative = LIST.search(left) and (positive or negative)
        paired = len(matches) == 2 and (
            (index == 0 and re.match(r"^[\s,،]*(?:not|مش|بدل|instead of)\b", right))
            or (negative and re.fullmatch(r"[\s,،]*(?:but|بل|لكن|ده)?\s*", left))
        )
        if not (label or denied or bare or correction or alternative or paired):
            continue
        if not 4 <= len(number) <= (40 if label else 8):
            uncertain = True
            continue
        (negative if denied else positive).add(number)
    if uncertain or len(positive) > 1 or positive & negative:
        return None, True
    if positive:
        return next(iter(positive)), False
    malformed = re.search(
        r"\bord-\d+\w*[a-z]|(?:order|طلب|اوردر|أوردر)\s+(?:id\s+)?\d+[a-z]", plain
    )
    if CHANGE.search(plain) and re.search(r"\border\b|رقم (?:ال)?(?:طلب|أوردر|اوردر)", plain):
        return None, True
    return None, bool(negative or malformed)


def reference(text: str) -> str | None:
    return order_change(text)[0]


QUESTION = re.compile(
    r"what (?:is|was|did)|what's|which (?:is|order)|remember|remind|name and order"
    r"|فاكر|تفتكر|فكرني|قولتلك|قلتلك|اسمي (?:ايه|إيه)|رقم .*كام",
    re.I,
)
SUBJECT = re.compile(r"name|order|اسمي|إسمي|أوردر|اوردر|طلب|رقم", re.I)
CHANGE = re.compile(
    r"correct|i meant|instead|actually|قصدي|اقصد|أقصد|تصحيح|الصحيح|الصح|مش ده", re.I
)


DETAIL = re.compile(
    r"what (?:is|was) my (?:complaint|issue|problem)|what did i (?:report|complain about)"
    r"|remember my complaint|شكوتي (?:ايه|إيه)|مشكلتي (?:ايه|إيه)|فاكر (?:شكوتي|مشكلتي)",
    re.I,
)


def is_recall(text: str) -> bool:
    if re.search(r"status|tracking|where|تتبع|فين|حالة", text, re.I):
        return False
    return bool(
        (DETAIL.search(text) or (QUESTION.search(text) and SUBJECT.search(text)))
        and not reference(text)
    )


def clarify(text: str) -> str:
    if re.search("[ء-ي]", text):
        return "ممكن تكتب رقم الطلب الصحيح لوحده عشان أتأكد؟"
    return "Please give just the correct order number so I can check it."


class Claims(BaseModel):
    name: str | None = None
    order: str | None = None
    superseded: list[str] = Field(default_factory=list, max_length=8)
    needs_reference: bool = False
    issue: str | None = None
    product: str | None = None
    requested: Literal["refund", "replacement"] | None = None

    def observe(self, text: str) -> bool:
        """Return true when a previous selection must be reconsidered."""
        if is_recall(text):
            return False
        self.name = introduced_name(text, self.name) or self.name
        number, invalid = order_change(text)
        changed = invalid or (number is not None and number != self.order)
        if changed:
            if self.order:
                self.superseded = [*self.superseded, self.order][-8:]
            self.order = number
            self.needs_reference = invalid
        if re.search(r"damaged|broke|مكسور|بايظ", text, re.I):
            self.issue = "damaged"
        elif re.search(r"missing|ناقص", text, re.I):
            self.issue = "missing_item"
        product = re.search(r"speaker|charger|lamp|سماعة|السماعه|شاحن|لمبة", text, re.I)
        if product:
            self.product = product[0]
        if re.search(r"refund|فلوس|استرد", text, re.I):
            self.requested = "refund"
        elif re.search(r"replac|exchange|استبد|بدل", text, re.I):
            self.requested = "replacement"
        return changed

    def acknowledge(self, text: str, verified: str | None) -> str:
        ar = bool(re.search("[ء-ي]", text))
        parts = []
        if DETAIL.search(text):
            issue = {
                "damaged": "تلف" if ar else "damage",
                "missing_item": "حاجة ناقصة" if ar else "a missing item",
            }.get(self.issue or "")
            detail = " / ".join(value for value in (self.product, issue) if value)
            if detail:
                parts.append(("إنت ذكرت " if ar else "You reported ") + detail + ".")
            else:
                parts.append("ممكن توضح المشكلة؟" if ar else "Could you describe the issue?")
        if self.name:
            parts.append(("قلت إن اسمك " if ar else "You gave the name ") + self.name + ".")
        if self.order:
            parts.append(
                ("قلت إن رقم الطلب " if ar else "You gave order number ") + self.order + "."
            )
            if not verified:
                parts.append("لسه محتاجين نتحقق منه." if ar else "It still needs verification.")
        if self.needs_reference:
            parts.append(clarify(text))
        if not parts:
            return (
                "ممكن تقول لي الاسم ورقم الطلب؟"
                if ar
                else "Please give your name and order number."
            )
        return " ".join(parts)
