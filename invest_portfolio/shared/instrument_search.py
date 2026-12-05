"""Word-prefix search shared by instrument lists and reports."""
import re
import unicodedata
from functools import lru_cache


_LATIN = dict(zip('абвгдеёжзийклмнопрстуфхцчшщъыьэюя',
                  'a b v g d e e zh z i y k l m n o p r s t u f kh ts ch sh shch - y - e yu ya'.split()))


def _letters(text):
    return unicodedata.normalize('NFKC', str(text or '')).casefold().replace('ё', 'е')


def _words(text):
    return re.findall(r'[^\W_]+', text)


@lru_cache(maxsize=8192)
def _forms(field):
    words = _words(_letters(field))
    return (*words, *(''.join(_LATIN.get(ch, ch) for ch in word) for word in words))


def prefix_match(query, *fields):
    terms = _words(_letters(query))
    if not terms:
        return True
    candidates = tuple(word for field in fields if field for word in _forms(str(field)))
    return all(any(word.startswith(term) for word in candidates) for term in terms)


def prefix_priority(query, *fields):
    """Prefer the earliest matching word in the name, then in other fields."""
    candidates = []
    for field_index, field in enumerate(fields):
        forms = _forms(str(field)) if field else ()
        word_count = len(forms) // 2
        candidates.extend((field_index, index, (word, transliteration))
                          for index, (word, transliteration) in enumerate(zip(forms[:word_count], forms[word_count:])))
    positions = []
    for term in _words(_letters(query)):
        match = next(((field, index) for field, index, forms in candidates
                      if any(form.startswith(term) for form in forms)), None)
        if match is None:
            return None
        positions.append(match)
    if all(field == 0 for field, _ in positions):
        return tuple(index for _, index in positions)
    return (float('inf'), *positions)