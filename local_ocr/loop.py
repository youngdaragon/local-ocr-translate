"""Repetition-loop judgement. An output is a loop when any of:
- generation stopped at the token limit (done_reason == "length"),
- Ollama returned a repeat-limit error,
- the cleaned output (>= 40 chars) has a 4-30 char piece occurring >= 5 times that covers >= 30 %.
Whitespace is removed for ja/zh/ko and kept as single spaces for English. The language is guessed from the output:
mostly Latin letters -> the English form.
"""
import html
import re
import unicodedata


def _norm(s):
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\u200f", "").replace("\u200e", "")
    return re.sub(r"[ \t]+", " ", s).strip()


def clean_output(text):
    """Strip code fences, HTML table markup and markdown decoration."""
    t = text.replace("\r", "")
    t = re.sub(r"^```[^\n]*\n?|\n?```\s*$", "", t.strip(), flags=re.M)
    t = re.sub(r"</t[dh]>\s*<t[dh][^>]*>", " | ", t)
    t = re.sub(r"</tr>|<br\s*/?>", "\n", t)
    t = re.sub(r"<(?!\|)[^>]+>", "", t)
    t = html.unescape(t)
    lines = []
    for line in t.split("\n"):
        line = line.strip()
        if re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", line):
            continue
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        line = re.sub(r"^#{1,6}\s+", "", line)
        if line:
            lines.append(_norm(line))
    return lines


def loop_like(out_sq):
    if len(out_sq) < 40:
        return False
    for L in range(4, 31):
        for i in range(0, len(out_sq) - L, max(1, L // 2)):
            chunk = out_sq[i:i + L]
            c = out_sq.count(chunk)
            if c >= 5 and c * L >= 0.3 * len(out_sq):
                return True
    return False


def loop_reason(text, done_reason=None, error=None):
    """None when the output is not a loop, else a short reason ('length', 'repeat_error', 'pattern')."""
    if done_reason == "length":
        return "length"
    if error and "repeat" in error:
        return "repeat_error"
    joined = " ".join(clean_output(text or ""))
    letters = [c for c in joined if c.isalpha()]
    latin = not letters or sum(1 for c in letters if c.isascii()) >= 0.5 * len(letters)  # digits only: English form
    # single spaces kept for English, all whitespace removed (and 。 -> .) for ja/zh/ko
    sq = re.sub(r"\s+", " ", joined).strip() if latin else re.sub(r"\s+", "", joined).replace("\u3002", ".")
    if loop_like(sq):
        return "pattern"
    return None
