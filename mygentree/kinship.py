"""How a person is related to the focus person, in words.

``Kinship(tree, focus_id).find(pid)`` describes the path as a ``Kin``; ``describe(kin, sex, lang)``
names it: "aunt", "second cousin once removed", "nephew's wife", "wife's sister" in English,
«тётя», «троюродный брат», «жена племянника», «свояченица» in Russian. Pure Python.
"""

import re
from collections import deque
from dataclasses import dataclass

from . import tree_ops


@dataclass(frozen=True)
class Kin:
    """Path from the focus person to someone else.

    ``via`` is "blood", "spouse" (the focus person's partner), "relative_partner" (partner of a
    blood relative) or "partner_relative" (blood relative of the focus person's partner).
    ``up``/``down`` count generations from the focus (or their partner) to the closest common
    ancestor and from there to the blood relative: father 1/0, nephew 1/2, first cousin 2/2.
    ``relation`` is the adopted/foster/step flag of a direct parent–child link; ``partner_sex``
    the sex of the partner the path goes through.
    """
    via: str
    up: int = 0
    down: int = 0
    relation: str = "birth"
    partner_sex: str = ""


class Kinship:
    def __init__(self, tree, focus_id):
        self.tree, self.focus = tree, focus_id
        self._ancestors = {}

    def ancestors(self, pid):
        """{ancestor: generations up}, including the person at 0."""
        if pid not in self._ancestors:
            found, queue = {pid: 0}, deque([pid])
            while queue:
                current = queue.popleft()
                for parent, _rel in tree_ops.parents_of(self.tree, current):
                    if parent not in found:
                        found[parent] = found[current] + 1
                        queue.append(parent)
            self._ancestors[pid] = found
        return self._ancestors[pid]

    def blood(self, a, b):
        """(up, down) from ``a`` to ``b`` through their closest common ancestor, or None."""
        mine, theirs = self.ancestors(a), self.ancestors(b)
        common = mine.keys() & theirs.keys()
        if not common:
            return None
        nearest = min(common, key=lambda c: (mine[c] + theirs[c], mine[c]))
        return mine[nearest], theirs[nearest]

    def _sex(self, pid):
        return self.tree["people"].get(pid, {}).get("sex", "")

    def _link_relation(self, child, parent):
        return next((rel for p, rel in tree_ops.parents_of(self.tree, child) if p == parent), "birth")

    def find(self, pid):
        """The closest ``Kin`` of ``pid``, or None for the focus person and unrelated people."""
        if pid == self.focus:
            return None
        path = self.blood(self.focus, pid)
        if path:
            relation = (self._link_relation(self.focus, pid) if path == (1, 0)
                        else self._link_relation(pid, self.focus) if path == (0, 1) else "birth")
            return Kin("blood", *path, relation=relation)
        my_partners = [p for p, _fid in tree_ops.partners_of(self.tree, self.focus)]
        if pid in my_partners:
            return Kin("spouse")
        options = []
        for partner, _fid in tree_ops.partners_of(self.tree, pid):
            path = self.blood(self.focus, partner)
            if path:
                options.append(Kin("relative_partner", *path, partner_sex=self._sex(partner)))
        for partner in my_partners:
            path = self.blood(partner, pid)
            if path:
                options.append(Kin("partner_relative", *path, partner_sex=self._sex(partner)))
        return min(options, key=lambda k: k.up + k.down, default=None)


def describe(kin, sex, lang="en"):
    """Kinship term for a person of ``sex`` related by ``kin``."""
    return _russian(kin, sex) if lang == "ru" else _english(kin, sex)


# ---------- English ----------

def _pick(sex, male, female, neutral):
    return male if sex == "M" else female if sex == "F" else neutral


def _greats(k):
    return "great-" * k if k <= 2 else f"{k}× great-"


_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_EN_PARENT_FLAG = {"adopted": "adoptive ", "foster": "foster ", "step": "step"}
_EN_CHILD_FLAG = {"adopted": "adopted ", "foster": "foster ", "step": "step"}


def _en_blood(up, down, sex, relation="birth"):
    if down == 0:
        if up == 1:
            return _EN_PARENT_FLAG.get(relation, "") + _pick(sex, "father", "mother", "parent")
        return _greats(up - 2) + _pick(sex, "grandfather", "grandmother", "grandparent")
    if up == 0:
        if down == 1:
            return _EN_CHILD_FLAG.get(relation, "") + _pick(sex, "son", "daughter", "child")
        return _greats(down - 2) + _pick(sex, "grandson", "granddaughter", "grandchild")
    if up == down == 1:
        return _pick(sex, "brother", "sister", "sibling")
    if down == 1:
        return _greats(up - 2) + _pick(sex, "uncle", "aunt", "uncle or aunt")
    if up == 1:
        return _greats(down - 2) + _pick(sex, "nephew", "niece", "nephew or niece")
    degree, removed = min(up, down) - 1, abs(up - down)
    text = (_ORDINALS[degree - 1] if degree <= len(_ORDINALS) else f"{degree}th") + " cousin"
    if removed:
        text += " " + {1: "once", 2: "twice"}.get(removed, f"{removed} times") + " removed"
    return text


def _english(kin, sex):
    if kin.via == "blood":
        return _en_blood(kin.up, kin.down, sex, kin.relation)
    spouse = _pick(sex, "husband", "wife", "partner")
    if kin.via == "spouse":
        return spouse
    key = (kin.up, kin.down)
    if kin.via == "relative_partner":
        special = {(0, 1): _pick(sex, "son-in-law", "daughter-in-law", "child-in-law"),
                   (1, 1): _pick(sex, "brother-in-law", "sister-in-law", "sibling-in-law"),
                   (1, 0): _pick(sex, "stepfather", "stepmother", "stepparent")}
        return special.get(key) or f"{_en_blood(kin.up, kin.down, kin.partner_sex)}'s {spouse}"
    special = {(1, 0): _pick(sex, "father-in-law", "mother-in-law", "parent-in-law"),
               (1, 1): _pick(sex, "brother-in-law", "sister-in-law", "sibling-in-law"),
               (0, 1): _pick(sex, "stepson", "stepdaughter", "stepchild")}
    whose = _pick(kin.partner_sex, "husband", "wife", "partner")
    return special.get(key) or f"{whose}'s {_en_blood(kin.up, kin.down, sex)}"


# ---------- Russian ----------

_RU_DEGREE = {2: "двоюродн", 3: "троюродн", 4: "четвероюродн", 5: "пятиюродн", 6: "шестиюродн",
              7: "семиюродн", 8: "восьмиюродн"}
_RU_GENITIVE = {
    "отец": "отца", "мать": "матери", "сын": "сына", "дочь": "дочери", "брат": "брата", "сестра": "сестры",
    "дядя": "дяди", "тётя": "тёти", "племянник": "племянника", "племянница": "племянницы",
    "дедушка": "дедушки", "бабушка": "бабушки", "внук": "внука", "внучка": "внучки",
    "отчим": "отчима", "мачеха": "мачехи", "пасынок": "пасынка", "падчерица": "падчерицы",
}


def _ru_degree(degree, sex):
    """'' for siblings' lines, «двоюродный », «троюродная »… for cousins' lines."""
    if degree == 1:
        return ""
    return _RU_DEGREE.get(degree, f"{degree}-юродн") + ("ая " if sex == "F" else "ый ")


def _ru_blood(up, down, sex, relation="birth"):
    """Term for a person of known sex (``M`` or ``F``)."""
    def pick(male, female):
        return male if sex == "M" else female

    adoptive = pick("приёмный ", "приёмная ") if relation in ("adopted", "foster") else ""
    if down == 0:
        if up == 1:
            return pick("отчим", "мачеха") if relation == "step" else adoptive + pick("отец", "мать")
        return "пра" * (up - 2) + pick("дедушка", "бабушка")
    if up == 0:
        if down == 1:
            return pick("пасынок", "падчерица") if relation == "step" else adoptive + pick("сын", "дочь")
        return "пра" * (down - 2) + pick("внук", "внучка")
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


def _russian(kin, sex):
    if sex not in ("M", "F"):
        return " / ".join(dict.fromkeys(_russian(kin, s) for s in ("M", "F")))

    def pick(male, female):
        return male if sex == "M" else female

    if kin.via == "blood":
        return _ru_blood(kin.up, kin.down, sex, kin.relation)
    if kin.via == "spouse":
        return pick("муж", "жена")
    key, partner = (kin.up, kin.down), kin.partner_sex
    if kin.via == "relative_partner":
        special = {(0, 1): pick("зять", "невестка"), (1, 1): pick("зять", "невестка"), (1, 0): pick("отчим", "мачеха")}
        if key in special:
            return special[key]
        relative = " / ".join(dict.fromkeys(_ru_genitive(_ru_blood(kin.up, kin.down, s)) for s in _both_sexes(partner)))
        return f"{pick('муж', 'жена')} {relative}"
    if key == (0, 1):
        return pick("пасынок", "падчерица")
    if partner in ("M", "F") and key in ((1, 0), (1, 1)):
        return {("M", (1, 0)): pick("свёкор", "свекровь"), ("F", (1, 0)): pick("тесть", "тёща"),
                ("M", (1, 1)): pick("деверь", "золовка"), ("F", (1, 1)): pick("шурин", "свояченица")}[partner, key]
    whose = {"M": "мужа", "F": "жены"}.get(partner, "супруга")
    return f"{_ru_blood(kin.up, kin.down, sex)} {whose}"
