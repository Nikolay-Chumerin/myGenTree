"""Kinship terms: how one person is related to another, in English and Russian.

Self-contained (standard library only) so it can be copied into other projects. The family graph
is passed in as four callables::

    kin = Kinship(focus, parents=..., children=..., partners=..., sex=...)
    found = kin.find(other)              # a Kin, or None for the focus person and unrelated people
    describe(found, sex_of_other, "ru")  # «двоюродная сестра», «свояк», «сват»…

``parents(pid)`` yields ``(parent_id, relation)`` pairs, relation being "birth", "adopted",
"foster" or "step"; ``children(pid)`` and ``partners(pid)`` yield ids; ``sex(pid)`` returns "M",
"F" or "" (unknown).

Terms follow the usual definitions (ru.wikipedia «Свойство (родство)», «Родство»; en.wikipedia
"Affinity (law)", "Cousin", "Sibling", "Sibling-in-law"): parents-in-law (свёкор, тёща…),
siblings-in-law (деверь, золовка, шурин, свояченица, свояк), co-parents-in-law (сват, сватья),
half-siblings (единокровный, единоутробный), step relatives (отчим, сводный брат), cousins by
degree and removal ("second cousin once removed", «троюродный брат») and genealogical "greats"
("3rd great-grandfather" = great-great-great-grandfather).
"""

import re
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Kin:
    """Path from the focus person to someone else.

    ``via`` is one of:

    - "blood": through the nearest common ancestor; ``up``/``down`` count generations from the focus
      to it and from it to the relative (father 1/0, son 0/1, nephew 1/2, first cousin 2/2);
    - "spouse": the focus person's partner;
    - "relative_spouse": partner of a blood relative ``up``/``down`` away (son-in-law, aunt's husband);
    - "spouse_relative": blood relative ``up``/``down`` away from the focus's partner (mother-in-law);
    - "spouse_relative_spouse": partner of such a relative (свояк, wife's aunt's husband);
    - "step_sibling": child of a parent's partner;
    - "co_parent_in_law": parent of a child's partner (сват, сватья).

    ``relation`` is the adopted/foster/step flag of a direct parent–child link; ``half`` the sex of
    the only shared parent of half-siblings (None for full siblings); ``spouse_sex`` the sex of the
    focus person's partner on the path; ``relative_sex`` the sex of the person the relative is
    attached to (the blood relative or in-law they married, or the child-in-law whose parent they are).
    """
    via: str
    up: int = 0
    down: int = 0
    relation: str = "birth"
    half: str | None = None
    spouse_sex: str = ""
    relative_sex: str = ""


class Kinship:
    def __init__(self, focus, parents, children, partners, sex):
        self.focus = focus
        self.parents, self.children, self.partners, self.sex = parents, children, partners, sex
        self._ancestors = {}

    def ancestors(self, pid):
        """{ancestor: generations up}, including the person at 0."""
        if pid not in self._ancestors:
            found, queue = {pid: 0}, deque([pid])
            while queue:
                current = queue.popleft()
                for parent, _rel in self.parents(current):
                    if parent not in found:
                        found[parent] = found[current] + 1
                        queue.append(parent)
            self._ancestors[pid] = found
        return self._ancestors[pid]

    def blood(self, a, b):
        """(up, down) from ``a`` to ``b`` through their nearest common ancestor, or None."""
        mine, theirs = self.ancestors(a), self.ancestors(b)
        common = mine.keys() & theirs.keys()
        if not common:
            return None
        nearest = min(common, key=lambda c: (mine[c] + theirs[c], mine[c]))
        return mine[nearest], theirs[nearest]

    def find(self, pid):
        """The closest ``Kin`` of ``pid``, or None for the focus person and unrelated people."""
        if pid == self.focus:
            return None
        if path := self.blood(self.focus, pid):
            return self._blood_kin(pid, path)
        spouses = list(self.partners(self.focus))
        if pid in spouses:
            return Kin("spouse")
        options = [Kin("relative_spouse", *path, relative_sex=self.sex(partner))
                   for partner in self.partners(pid) if (path := self.blood(self.focus, partner))]
        options += [Kin("spouse_relative", *path, spouse_sex=self.sex(spouse))
                    for spouse in spouses if (path := self.blood(spouse, pid))]
        if options:
            return _nearest(options)
        if self._is_step_sibling(pid):
            return Kin("step_sibling")
        options = [Kin("spouse_relative_spouse", *path, spouse_sex=self.sex(spouse), relative_sex=self.sex(partner))
                   for partner in self.partners(pid) for spouse in spouses
                   if partner != spouse and (path := self.blood(spouse, partner))]
        if options:
            return _nearest(options)
        for child in self.children(pid):
            if any(self.blood(self.focus, x) == (0, 1) for x in self.partners(child)):
                return Kin("co_parent_in_law", relative_sex=self.sex(child))
        return None

    def _parent_ids(self, pid):
        return {parent for parent, _rel in self.parents(pid)}

    def _blood_kin(self, pid, path):
        if path in ((1, 0), (0, 1)):
            child, parent = (self.focus, pid) if path == (1, 0) else (pid, self.focus)
            relation = next((rel for p, rel in self.parents(child) if p == parent), "birth")
            return Kin("blood", *path, relation=relation)
        if path == (1, 1):
            mine, theirs = self._parent_ids(self.focus), self._parent_ids(pid)
            shared = mine & theirs
            if len(shared) == 1 and mine - shared and theirs - shared:
                return Kin("blood", 1, 1, half=self.sex(shared.pop()))
        return Kin("blood", *path)

    def _is_step_sibling(self, pid):
        mine = self._parent_ids(self.focus)
        step_parents = {partner for parent in mine for partner in self.partners(parent)} - mine
        return bool(self._parent_ids(pid) & step_parents)


def _nearest(options):
    return min(options, key=lambda kin: kin.up + kin.down)


def describe(kin, sex, lang="en"):
    """Kinship term for a person of ``sex`` related by ``kin``."""
    return _russian(kin, sex) if lang == "ru" else _english(kin, sex)


def _pick(sex, male, female, neutral=""):
    return male if sex == "M" else female if sex == "F" else neutral


# ---------- English ----------

_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_EN_PARENT_FLAG = {"adopted": "adoptive ", "foster": "foster ", "step": "step"}
_EN_CHILD_FLAG = {"adopted": "adopted ", "foster": "foster ", "step": "step"}


def _ordinal(n):
    """1st, 2nd, 3rd, 4th… 11th, 12th, 13th… 21st."""
    suffix = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _greats(k):
    """Genealogical convention: great-, great-great-, then "3rd great-", "4th great-"…"""
    return "great-" * k if k <= 2 else f"{_ordinal(k)} great-"


def _en_blood(up, down, sex, relation="birth", half=None):
    if down == 0:
        if up == 1:
            return _EN_PARENT_FLAG.get(relation, "") + _pick(sex, "father", "mother", "parent")
        return _greats(up - 2) + _pick(sex, "grandfather", "grandmother", "grandparent")
    if up == 0:
        if down == 1:
            return _EN_CHILD_FLAG.get(relation, "") + _pick(sex, "son", "daughter", "child")
        return _greats(down - 2) + _pick(sex, "grandson", "granddaughter", "grandchild")
    if up == down == 1:
        return ("half-" if half is not None else "") + _pick(sex, "brother", "sister", "sibling")
    if down == 1:
        return _greats(up - 2) + _pick(sex, "uncle", "aunt", "uncle or aunt")
    if up == 1:
        return _greats(down - 2) + _pick(sex, "nephew", "niece", "nephew or niece")
    degree, removed = min(up, down) - 1, abs(up - down)
    text = (_ORDINALS[degree - 1] if degree <= len(_ORDINALS) else _ordinal(degree)) + " cousin"
    if removed:
        text += " " + {1: "once", 2: "twice"}.get(removed, f"{removed} times") + " removed"
    return text


def _english(kin, sex):
    key, spouse = (kin.up, kin.down), _pick(sex, "husband", "wife", "partner")
    if kin.via == "blood":
        return _en_blood(kin.up, kin.down, sex, kin.relation, kin.half)
    if kin.via == "spouse":
        return spouse
    if kin.via == "step_sibling":
        return _pick(sex, "stepbrother", "stepsister", "stepsibling")
    if kin.via == "co_parent_in_law":
        child_in_law = _pick(kin.relative_sex, "son-in-law", "daughter-in-law", "child-in-law")
        return f"{child_in_law}'s {_pick(sex, 'father', 'mother', 'parent')}"
    sibling_in_law = _pick(sex, "brother-in-law", "sister-in-law", "sibling-in-law")
    if kin.via == "relative_spouse":
        special = {(0, 1): _pick(sex, "son-in-law", "daughter-in-law", "child-in-law"), (1, 1): sibling_in_law,
                   (1, 0): _pick(sex, "stepfather", "stepmother", "stepparent")}
        return special.get(key) or f"{_en_blood(kin.up, kin.down, kin.relative_sex)}'s {spouse}"
    if kin.via == "spouse_relative":
        special = {(1, 0): _pick(sex, "father-in-law", "mother-in-law", "parent-in-law"), (1, 1): sibling_in_law,
                   (0, 1): _pick(sex, "stepson", "stepdaughter", "stepchild")}
        whose = _pick(kin.spouse_sex, "husband", "wife", "partner")
        return special.get(key) or f"{whose}'s {_en_blood(kin.up, kin.down, sex)}"
    if key == (1, 1):  # the spouse of one's spouse's sibling is a sibling-in-law too
        return sibling_in_law
    relative = Kin("spouse_relative", *key, spouse_sex=kin.spouse_sex)
    return f"{_english(relative, kin.relative_sex)}'s {spouse}"


# ---------- Russian ----------

_RU_DEGREE = {2: "двоюродн", 3: "троюродн", 4: "четвероюродн", 5: "пятиюродн", 6: "шестиюродн",
              7: "семиюродн", 8: "восьмиюродн"}
_RU_HALF = {"M": "единокровн", "F": "единоутробн"}  # shared father / shared mother
_RU_GENITIVE = {
    "отец": "отца", "мать": "матери", "сын": "сына", "дочь": "дочери", "брат": "брата", "сестра": "сестры",
    "дядя": "дяди", "тётя": "тёти", "племянник": "племянника", "племянница": "племянницы",
    "дедушка": "дедушки", "бабушка": "бабушки", "внук": "внука", "внучка": "внучки",
    "отчим": "отчима", "мачеха": "мачехи", "пасынок": "пасынка", "падчерица": "падчерицы",
    "свёкор": "свёкра", "свекровь": "свекрови", "тесть": "тестя", "тёща": "тёщи",
    "деверь": "деверя", "золовка": "золовки", "шурин": "шурина", "свояченица": "свояченицы",
    "мужа": "мужа", "жены": "жены", "супруга": "супруга",  # already genitive
}


def _ru_adjective(stem, sex):
    return stem + ("ая " if sex == "F" else "ый ")


def _ru_degree(degree, sex):
    """'' for siblings' lines, «двоюродный », «троюродная »… for cousins' lines."""
    return "" if degree == 1 else _ru_adjective(_RU_DEGREE.get(degree, f"{degree}-юродн"), sex)


def _ru_blood(up, down, sex, relation="birth", half=None):
    """Term for a person of known sex (``M`` or ``F``)."""
    def pick(male, female):
        return _pick(sex, male, female)

    adoptive = pick("приёмный ", "приёмная ") if relation in ("adopted", "foster") else ""
    if down == 0:
        if up == 1:
            return pick("отчим", "мачеха") if relation == "step" else adoptive + pick("отец", "мать")
        return "пра" * (up - 2) + pick("дедушка", "бабушка")
    if up == 0:
        if down == 1:
            return pick("пасынок", "падчерица") if relation == "step" else adoptive + pick("сын", "дочь")
        return "пра" * (down - 2) + pick("внук", "внучка")
    if up == down == 1 and half in _RU_HALF:
        return _ru_adjective(_RU_HALF[half], sex) + pick("брат", "сестра")
    if up == down:
        return _ru_degree(up, sex) + pick("брат", "сестра")
    if up - down == 1:
        return _ru_degree(down, sex) + pick("дядя", "тётя")
    if down - up == 1:
        return _ru_degree(up, sex) + pick("племянник", "племянница")
    if up > down:  # a grandparent's sibling or cousin: «двоюродный дедушка», «троюродная прабабушка»
        return _ru_degree(down + 1, sex) + "пра" * (up - down - 2) + pick("дедушка", "бабушка")
    return _ru_degree(up + 1, sex) + "пра" * (down - up - 2) + pick("внук", "внучка")


def _ru_genitive(phrase):
    words = []
    for word in phrase.split():
        if word.endswith("ый"):
            words.append(word[:-2] + "ого")
        elif word.endswith("ая"):
            words.append(word[:-2] + "ой")
        else:
            pra = re.match(r"(?:пра)*", word).group(0)
            words.append(pra + _RU_GENITIVE[word[len(pra):]])
    return " ".join(words)


def _both_sexes(sex):
    return (sex,) if sex in ("M", "F") else ("M", "F")


def _ru_spouse_of(relative, relative_sex, sex):
    """«муж тёти», «жена деверя»: the spouse of the relative described by ``relative``."""
    whom = " / ".join(dict.fromkeys(_ru_genitive(_russian(relative, s)) for s in _both_sexes(relative_sex)))
    return f"{_pick(sex, 'муж', 'жена')} {whom}"


def _russian(kin, sex):
    if sex not in ("M", "F"):
        return " / ".join(dict.fromkeys(_russian(kin, s) for s in ("M", "F")))

    def pick(male, female):
        return _pick(sex, male, female)

    key = (kin.up, kin.down)
    if kin.via == "blood":
        return _ru_blood(kin.up, kin.down, sex, kin.relation, kin.half)
    if kin.via == "spouse":
        return pick("муж", "жена")
    if kin.via == "step_sibling":
        return pick("сводный брат", "сводная сестра")
    if kin.via == "co_parent_in_law":
        return pick("сват", "сватья")
    if kin.via == "relative_spouse":
        special = {(0, 1): pick("зять", "невестка"), (1, 1): pick("зять", "невестка"), (1, 0): pick("отчим", "мачеха")}
        return special.get(key) or _ru_spouse_of(Kin("blood", *key), kin.relative_sex, sex)
    if kin.via == "spouse_relative":
        if key == (0, 1):
            return pick("пасынок", "падчерица")
        if kin.spouse_sex in ("M", "F") and key in ((1, 0), (1, 1)):
            return {("M", (1, 0)): pick("свёкор", "свекровь"), ("F", (1, 0)): pick("тесть", "тёща"),
                    ("M", (1, 1)): pick("деверь", "золовка"),
                    ("F", (1, 1)): pick("шурин", "свояченица")}[kin.spouse_sex, key]
        whose = {"M": "мужа", "F": "жены"}.get(kin.spouse_sex, "супруга")
        return f"{_ru_blood(kin.up, kin.down, sex)} {whose}"
    if (kin.spouse_sex, kin.relative_sex, key, sex) == ("F", "F", (1, 1), "M"):
        return "свояк"  # husband of the wife's sister
    return _ru_spouse_of(Kin("spouse_relative", *key, spouse_sex=kin.spouse_sex), kin.relative_sex, sex)
