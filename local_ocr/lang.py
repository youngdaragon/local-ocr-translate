"""Which language a text is in, from its characters and common words. No model and no word list files: a model would
have to be loaded only for this (one model at a time on 8 GB), and a rule can say why it decided.

- scripts that settle it: Hangul, kana, Han without kana, Arabic, Greek, Cyrillic, Thai, Devanagari, ...
- Latin letters: common short words plus letters only some languages use; undecided text is 'und' and the user picks.
"""
import re
import unicodedata

# code -> (Korean name for the screen, English name for the prompt)
LANGS = {
    "en": ("영어", "English"), "ja": ("일본어", "Japanese"), "zh": ("중국어", "Chinese"),
    "fr": ("프랑스어", "French"), "pt": ("포르투갈어", "Portuguese"), "it": ("이탈리아어", "Italian"),
    "es": ("스페인어", "Spanish"), "de": ("독일어", "German"), "el": ("그리스어", "Greek"),
    "ru": ("러시아어", "Russian"), "ar": ("아랍어", "Arabic"), "th": ("태국어", "Thai"), "hi": ("힌디어", "Hindi"),
    "und": ("그 밖의 언어", "its original language"), "ko": ("한국어", "Korean"),
}

_SCRIPTS = (("HANGUL", "hangul"), ("HIRAGANA", "kana"), ("KATAKANA", "kana"), ("CJK", "han"), ("LATIN", "latin"),
            ("ARABIC", "arabic"), ("GREEK", "greek"), ("CYRILLIC", "cyrillic"), ("THAI", "thai"),
            ("DEVANAGARI", "devanagari"))
_BY_SCRIPT = {"arabic": "ar", "greek": "el", "cyrillic": "ru", "thai": "th", "devanagari": "hi", "other": "und"}
_NOT_ARABIC = set("پچژگکیےڑٹڈں")  # Persian, Urdu
_NOT_RUSSIAN = set("іїєґўјљњћђџѓќқғңұүһәө")  # Ukrainian, Belarusian, Serbian, Kazakh ...
# forms used in Japan only (Chinese writes them differently), for Japanese without kana
_JA_ONLY = set("営駅込働円図圧価処帰広拡検権歳済塩変仏戦単恵悪桜発県竜経総緑続絵脳覧訳証読転辺鉄関隠雑霊頼顔験黒")

_WORDS = {
    "en": "the and of to is are in for you your not on with this that be at by from will have was it we our please no "
          "or if an as can do all before after must may only",
    "fr": "le la les des du de et est une un pour dans sur avec vous votre nous ne pas que qui au aux ce cette sont il "
          "elle se ou par plus sans être merci",
    "pt": "o a os as de do da dos das e é em no na nos nas um uma para com não que por se ao você seu sua são foi mais "
          "pela pelo ou está às",
    "it": "il lo la i gli le di del della dei delle e è in un una per con non che si da al alla sono nel nella più ma "
          "ogni questo anche se dal",
    "es": "el la los las de del y es en un una para con no que por se al su sus está son más lo como pero este esta "
          "usted o",
    "de": "der die das und ist in den dem ein eine nicht mit für auf von zu sie wir ihr im am oder bei auch werden "
          "bitte sind wird nur einen",
}
_WORDS = {k: frozenset(v.split()) for k, v in _WORDS.items()}
_LETTERS = {"pt": "ãõ", "es": "ñ¿¡", "de": "ßäö", "fr": "œêëîïûùç", "it": "ìòù"}


def script_counts(text):
    """Letters per script (Hangul, kana, Han, Latin, ...)."""
    out = {}
    for c in text:
        if c.isalpha():
            name = unicodedata.name(c, "")
            s = next((v for k, v in _SCRIPTS if name.startswith(k) or f" {k}" in name[:22]), "other")
            out[s] = out.get(s, 0) + 1
    return out


def _weighted(n):
    """One Hangul/Han/kana letter carries about as much text as 2.5 letters of an alphabet."""
    return {s: c * (2.5 if s in ("hangul", "kana", "han") else 1) for s, c in n.items()}


def is_korean(text):
    w = _weighted(script_counts(text))
    return bool(w) and w.get("hangul", 0) >= 0.5 * sum(w.values())


def detect_language(text):
    """(code, how). how: '문자' (script), '낱말' (common words), '추정' (weak evidence), '모름'. code 'none': no letters."""
    n = script_counts(text)
    if not n:
        return "none", "모름"
    if is_korean(text):
        return "ko", "문자"
    w = _weighted(n)
    groups = {"cjk": w.get("kana", 0) + w.get("han", 0), **{s: v for s, v in w.items() if s not in ("kana", "han", "hangul")}}
    top = max(groups, key=groups.get)
    if top == "cjk":
        kana = n.get("kana", 0)
        if kana >= 0.05 * (kana + n.get("han", 0)) or any(c in _JA_ONLY for c in text):
            return "ja", "문자"
        return "zh", "문자"
    if top != "latin":
        code, low = _BY_SCRIPT[top], text.lower()
        if (code == "ar" and any(c in _NOT_ARABIC for c in low)) or (code == "ru" and any(c in _NOT_RUSSIAN for c in low)):
            code = "und"
        return code, "모름" if code == "und" else "문자"
    return _latin(unicodedata.normalize("NFC", text))


def _latin(text):
    low = text.lower()
    words = re.findall(r"[^\W\d_]+", low)
    score = {k: sum(1 for x in words if x in ws) + 2 * min(2, sum(low.count(c) for c in _LETTERS.get(k, "")))
             for k, ws in _WORDS.items()}
    first, second = sorted(score, key=score.get, reverse=True)[:2]
    if score[first] >= 2 and score[first] >= 1.25 * score[second]:
        return first, "낱말"
    if low.isascii() and score["en"] and first == "en" and score[first] > score[second]:  # one common word
        return "en", "추정"
    return "und", "모름"
