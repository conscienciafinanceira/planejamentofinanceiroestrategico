#!/usr/bin/env python3
"""Objective style metrics for tone-of-voice analysis.

Computes the numbers a language model should never eyeball: sentence-length
distribution, lexical diversity (TTR / MATTR / hapax share), top content words
and n-grams, punctuation and emoji rates, CAPS usage, script mix (Cyrillic vs
Latin, code-switching), and light document structure. Stdlib only, Python 3.8+.

Usage:
    python3 metrics.py PATH [PATH ...] [options]
    cat corpus.txt | python3 metrics.py -

PATH may be a .txt/.md file or a directory (searched recursively for .txt/.md).
Each file is treated as one segment; per-segment stats are reported alongside
the combined total, so put each context (audience/platform/genre) in its own
file to get a per-context comparison for free.

Options:
    --json FILE     write the full metrics as JSON
    --top N         how many top words / n-grams to show (default 25)
    --window N      MATTR window size in words (default 100)
    --no-per-file   suppress per-segment sections in the text report

All tokenization is heuristic (regex-based, no morphology). Numbers are meant
to anchor qualitative judgement, not replace corpus linguistics.
"""

import argparse
import json
import math
import re
import statistics
import sys
import unicodedata
from collections import Counter
from pathlib import Path

WORD_RE = re.compile(r"[^\W\d_]+(?:['’ʼ-][^\W\d_]+)*", re.UNICODE)
SENT_SPLIT_RE = re.compile(r"(?<=[.!?…])[\)\"»”']*\s+")
URL_RE = re.compile(r"https?://\S+|www\.\S+")

EMOJI_RANGES = (
    (0x1F300, 0x1F5FF), (0x1F600, 0x1F64F), (0x1F680, 0x1F6FF),
    (0x1F900, 0x1F9FF), (0x1FA70, 0x1FAFF), (0x2600, 0x26FF),
    (0x2700, 0x27BF), (0x1F1E6, 0x1F1FF), (0x2B00, 0x2BFF),
)

# Compact stopword lists: enough to surface content words, not a linguistics claim.
STOP_EN = set("""a an the and or but if then else when while of in on at by for with about into
through during to from up down out off over under again further once here there all any both
each few more most other some such no nor not only own same so than too very can will just
should now i you he she it we they me him her us them my your his its our their this that
these those am is are was were be been being have has had having do does did doing as until
because what which who whom why how where s t don shouldn wasn isn aren couldn didn doesn
hadn hasn haven mightn mustn needn shan weren won wouldn ll re ve d m o y ain ma""".split())

STOP_RU = set("""и в во не что он на я с со как а то все всё она так его но да ты к у же вы за
бы по ее её мне было вот от меня еще ещё нет о из ему теперь когда даже ну вдруг ли если уже
или ни быть был него до вас нибудь опять уж вам ведь там потом себя ничего ей может они тут
где есть надо ней для мы тебя их чем была сам чтоб без будто чего раз тоже себе под будет ж
тогда кто этот того потому этого какой совсем ним здесь этом один почти мой тем чтобы нее неё
были куда зачем всех никогда можно при об хоть после над больше тот через эти нас про них
какая много разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя
такой им более всегда конечно всю между это эта только очень ещё-бы также либо весь вся""".split())

STOP_UK = set("""і в у не що він на я з із зі як а то все вона так його але ж ти до нас за би
по її мені було ось від мене ще немає о із йому тепер коли навіть ну раптом чи якщо вже або
ані бути був нього до вас хтось знову втім вам адже там потім себе нічого їй може вони тут
де є треба ній для ми тебе їх чим була сам щоб без наче чого раз теж собі під буде тоді хто
цей того тому цього який зовсім ним тут цьому один майже мій тим щоби неї були куди навіщо
всіх ніколи можна при про хоч після над більше той через ці нам їм яка багато хіба цю моя
добре свою цій перед іноді краще трохи тому не можна такий їм більш завжди звичайно всю між
це ця тільки дуже також або весь вся та й""".split())

# Portuguese (pt-BR) stopwords, added for this project.
STOP_PT = set("""a o as os um uma uns umas de do da dos das no na nos nas ao aos à às em por pelo
pela pelos pelas para pra pro pras pros com sem sob sobre entre até após desde e ou mas que se
porque porém como quando onde quem qual quais cujo cuja não sim já ainda também só mais menos
muito muita muitos muitas pouco tão tanto bem mal eu tu ele ela nós vós eles elas você vocês
me te se lhe nos vos lhes meu minha meus minhas teu tua seu sua seus suas nosso nossa nossos
nossas dele dela deles delas isso isto aquilo esse essa esses essas este esta estes estas
aquele aquela aqueles aquelas ser sou é era foi fui são eram foram será seria sendo sido
estar estou está estava estão estavam esteve ter tenho tem tinha têm tinham teve tido haver há
havia vai vou vamos ir fazer faz fez fazendo pode posso podem poder deve num numa dum duma
lá aqui aí então assim agora depois antes sempre nunca todo toda todos todas cada outro outra
outros outras mesmo mesma algum alguma nada tudo algo coisa né tá ta pq vc""".split())

STOPWORDS = STOP_EN | STOP_RU | STOP_UK | STOP_PT

UK_MARKERS = set("іїєґ")
RU_MARKERS = set("ыэъё")


def is_emoji(ch):
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in EMOJI_RANGES)


def script_of(word):
    has_cyr = any("CYRILLIC" in unicodedata.name(c, "") for c in word)
    has_lat = any("LATIN" in unicodedata.name(c, "") for c in word)
    if has_cyr and has_lat:
        return "mixed"
    if has_cyr:
        return "cyrillic"
    if has_lat:
        return "latin"
    return "other"


def split_sentences(text):
    sentences = []
    for para in re.split(r"\n\s*\n|\n(?=[-*#>•])", text):
        for line in para.splitlines():
            line = line.strip()
            if not line:
                continue
            line = re.sub(r"^[#>\-*•\d.\)\s]+", "", line) or line
            for sent in SENT_SPLIT_RE.split(line):
                sent = sent.strip()
                if sent and WORD_RE.search(sent):
                    sentences.append(sent)
    return sentences


def mattr(tokens, window):
    if not tokens:
        return 0.0
    if len(tokens) <= window:
        return len(set(tokens)) / len(tokens)
    total = 0.0
    count = 0
    seen = Counter(tokens[:window])
    total += len(seen) / window
    count += 1
    for i in range(window, len(tokens)):
        out_tok, in_tok = tokens[i - window], tokens[i]
        seen[out_tok] -= 1
        if seen[out_tok] == 0:
            del seen[out_tok]
        seen[in_tok] += 1
        total += len(seen) / window
        count += 1
    return total / count


def percentile(sorted_vals, p):
    if not sorted_vals:
        return 0
    k = (len(sorted_vals) - 1) * p
    f, c = math.floor(k), math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def per1000(n, words):
    return round(n * 1000.0 / words, 2) if words else 0.0


def analyze(text, top_n, window):
    raw = text
    text = URL_RE.sub(" ", text)

    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    sentences = split_sentences(text)
    words = WORD_RE.findall(text)
    words_lower = [w.lower() for w in words]
    n_words = len(words)

    sent_lens = sorted(len(WORD_RE.findall(s)) for s in sentences)
    buckets = {"short_lt8": 0, "medium_8_15": 0, "long_16_25": 0, "xlong_gt25": 0}
    for L in sent_lens:
        if L < 8:
            buckets["short_lt8"] += 1
        elif L <= 15:
            buckets["medium_8_15"] += 1
        elif L <= 25:
            buckets["long_16_25"] += 1
        else:
            buckets["xlong_gt25"] += 1
    n_sents = len(sentences) or 1
    bucket_share = {k: round(v * 100.0 / n_sents, 1) for k, v in buckets.items()}

    content = [w for w in words_lower if w not in STOPWORDS and len(w) > 2]
    bigrams = [
        (a, b) for a, b in zip(words_lower, words_lower[1:])
        if not (a in STOPWORDS and b in STOPWORDS)
    ]
    trigrams = [
        (a, b, c) for a, b, c in zip(words_lower, words_lower[1:], words_lower[2:])
        if sum(w in STOPWORDS for w in (a, b, c)) <= 1
    ]

    punct_counts = {
        "!": text.count("!"), "?": text.count("?"),
        "…": text.count("…") + len(re.findall(r"\.\.\.", text)),
        "—": text.count("—"), "-": text.count(" - "),
        "(": text.count("("), ";": text.count(";"), ":": text.count(":"),
        "«»": text.count("«"), '"': text.count('"'),
    }

    emoji = [ch for ch in raw if is_emoji(ch)]
    caps = [w for w in words if len(w) >= 3 and w.isupper()]

    scripts = Counter(script_of(w) for w in words)
    cyr_words = [w for w in words_lower if script_of(w) == "cyrillic"]
    uk_marked = sum(1 for w in cyr_words if set(w) & UK_MARKERS)
    ru_marked = sum(1 for w in cyr_words if set(w) & RU_MARKERS)

    exclaim_sents = sum(1 for s in sentences if "!" in s)
    question_sents = sum(1 for s in sentences if "?" in s)

    structure = {
        "headings": len(re.findall(r"(?m)^#{1,6}\s", raw)),
        "list_items": len(re.findall(r"(?m)^\s*(?:[-*•]|\d+[.\)])\s", raw)),
        "bold_marks": len(re.findall(r"\*\*[^*]+\*\*", raw)),
        "blockquotes": len(re.findall(r"(?m)^>", raw)),
    }

    return {
        "volume": {
            "chars": len(raw),
            "words": n_words,
            "sentences": len(sentences),
            "paragraphs": len(paragraphs),
            "words_per_paragraph": round(n_words / len(paragraphs), 1) if paragraphs else 0,
            "sentences_per_paragraph": round(len(sentences) / len(paragraphs), 1) if paragraphs else 0,
        },
        "sentence_length": {
            "mean": round(statistics.mean(sent_lens), 1) if sent_lens else 0,
            "median": statistics.median(sent_lens) if sent_lens else 0,
            "stdev": round(statistics.pstdev(sent_lens), 1) if sent_lens else 0,
            "p10": round(percentile(sent_lens, 0.10), 1),
            "p90": round(percentile(sent_lens, 0.90), 1),
            "share_pct": bucket_share,
        },
        "lexicon": {
            "avg_word_length": round(statistics.mean(len(w) for w in words), 2) if words else 0,
            "long_word_share_pct": round(
                sum(1 for w in words if len(w) >= 7) * 100.0 / n_words, 1) if n_words else 0,
            "ttr": round(len(set(words_lower)) / n_words, 3) if n_words else 0,
            "mattr": round(mattr(words_lower, window), 3),
            "mattr_window": window,
            "hapax_share_pct": round(
                sum(1 for _, c in Counter(words_lower).items() if c == 1) * 100.0 / n_words, 1)
                if n_words else 0,
            "top_words": [
                {"word": w, "count": c, "per_1000": per1000(c, n_words)}
                for w, c in Counter(content).most_common(top_n)
            ],
            "top_bigrams": [
                {"ngram": " ".join(g), "count": c}
                for g, c in Counter(bigrams).most_common(top_n // 2) if c > 1
            ],
            "top_trigrams": [
                {"ngram": " ".join(g), "count": c}
                for g, c in Counter(trigrams).most_common(top_n // 2) if c > 1
            ],
        },
        "punctuation_per_1000_words": {k: per1000(v, n_words) for k, v in punct_counts.items()},
        "expressive": {
            "exclaim_sentence_share_pct": round(exclaim_sents * 100.0 / n_sents, 1),
            "question_sentence_share_pct": round(question_sents * 100.0 / n_sents, 1),
            "emoji_per_1000_words": per1000(len(emoji), n_words),
            "top_emoji": [
                {"emoji": e, "count": c} for e, c in Counter(emoji).most_common(10)
            ],
            "caps_words_per_1000": per1000(len(caps), n_words),
            "top_caps": [w for w, _ in Counter(caps).most_common(10)],
        },
        "scripts": {
            "share_pct": {
                k: round(v * 100.0 / n_words, 1) for k, v in scripts.items()
            } if n_words else {},
            "latin_in_cyrillic_context_pct": round(
                scripts.get("latin", 0) * 100.0 / n_words, 1)
                if n_words and scripts.get("cyrillic", 0) > scripts.get("latin", 0) else None,
            "uk_marked_share_of_cyrillic_pct": round(
                uk_marked * 100.0 / len(cyr_words), 1) if cyr_words else None,
            "ru_marked_share_of_cyrillic_pct": round(
                ru_marked * 100.0 / len(cyr_words), 1) if cyr_words else None,
        },
        "structure": structure,
    }


def collect_files(paths):
    files = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            files.extend(sorted(
                f for f in path.rglob("*") if f.suffix.lower() in (".txt", ".md")
            ))
        elif path.is_file():
            files.append(path)
        else:
            print(f"warning: {p} not found, skipping", file=sys.stderr)
    return files


def fmt_section(name, m):
    v, sl, lx, ex = m["volume"], m["sentence_length"], m["lexicon"], m["expressive"]
    lines = [
        f"### {name}",
        f"- Volume: {v['words']} words, {v['sentences']} sentences, "
        f"{v['paragraphs']} paragraphs ({v['sentences_per_paragraph']} sent/para)",
        f"- Sentence length: mean {sl['mean']}, median {sl['median']}, "
        f"stdev {sl['stdev']} (p10 {sl['p10']} / p90 {sl['p90']})",
        f"- Length mix: <8w {sl['share_pct']['short_lt8']}% | 8-15w "
        f"{sl['share_pct']['medium_8_15']}% | 16-25w {sl['share_pct']['long_16_25']}% "
        f"| >25w {sl['share_pct']['xlong_gt25']}%",
        f"- Lexical diversity: MATTR {lx['mattr']} (window {lx['mattr_window']}), "
        f"TTR {lx['ttr']}, hapax {lx['hapax_share_pct']}%",
        f"- Word length: avg {lx['avg_word_length']}, long words (7+ chars) "
        f"{lx['long_word_share_pct']}%",
        f"- Top words: " + ", ".join(w["word"] for w in lx["top_words"][:15]),
    ]
    big = ", ".join(b["ngram"] for b in lx["top_bigrams"][:8])
    if big:
        lines.append(f"- Repeated bigrams: {big}")
    punct = ", ".join(
        f"{k} {val}" for k, val in m["punctuation_per_1000_words"].items() if val
    )
    lines.append(f"- Punctuation /1000w: {punct or 'n/a'}")
    lines.append(
        f"- Expressive: {ex['exclaim_sentence_share_pct']}% exclamatory, "
        f"{ex['question_sentence_share_pct']}% interrogative, "
        f"{ex['emoji_per_1000_words']} emoji/1000w, {ex['caps_words_per_1000']} CAPS/1000w"
    )
    if ex["top_emoji"]:
        lines.append("- Top emoji: " + " ".join(
            f"{e['emoji']}x{e['count']}" for e in ex["top_emoji"][:8]))
    sc = m["scripts"]["share_pct"]
    if sc:
        lines.append("- Scripts: " + ", ".join(f"{k} {v}%" for k, v in sc.items()))
    st = m["structure"]
    if any(st.values()):
        lines.append(
            f"- Structure: {st['headings']} headings, {st['list_items']} list items, "
            f"{st['bold_marks']} bold spans, {st['blockquotes']} blockquote lines")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+", help=".txt/.md files, directories, or - for stdin")
    ap.add_argument("--json", help="write full metrics JSON to this file")
    ap.add_argument("--top", type=int, default=25,
                    help="how many top words / n-grams to report (default 25)")
    ap.add_argument("--window", type=int, default=100,
                    help="MATTR window size in words (default 100)")
    ap.add_argument("--no-per-file", action="store_true",
                    help="suppress per-segment sections in the text report")
    args = ap.parse_args()

    if args.paths == ["-"]:
        segments = [("stdin", sys.stdin.read())]
    else:
        files = collect_files(args.paths)
        if not files:
            sys.exit("error: no .txt/.md input files found")
        segments = [(str(f), f.read_text(encoding="utf-8", errors="replace")) for f in files]

    result = {"segments": {}, "total": None}
    for name, text in segments:
        result["segments"][name] = analyze(text, args.top, args.window)
    result["total"] = analyze("\n\n".join(t for _, t in segments), args.top, args.window)

    print("## Style metrics report\n")
    total_words = result["total"]["volume"]["words"]
    if total_words < 1000:
        print(f"> WARNING: corpus is only {total_words} word(s); "
              "below ~1000 words every number here is noisy.\n")
    print(fmt_section("TOTAL (all segments combined)", result["total"]))
    if len(segments) > 1 and not args.no_per_file:
        print("\n---\n")
        for name, _ in segments:
            print(fmt_section(f"Segment: {name}", result["segments"][name]))
            print()

    if args.json:
        Path(args.json).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nFull JSON written to {args.json}", file=sys.stderr)


if __name__ == "__main__":
    main()
