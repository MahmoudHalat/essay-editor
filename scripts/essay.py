#!/usr/bin/env python3
"""essay.py: deterministic checks for the essay-editor playbook. Python 3 standard library only, offline.

  essay.py extract IN.docx [-o OUT.md]          Word file -> plain markdown, footnotes included
  essay.py voice SAMPLE [SAMPLE ...] -o V.json  measure how an author writes
  essay.py scan ESSAY [--voice V.json]          flag AI-writing tells and hard-to-read spots, by line
  essay.py compare BEFORE AFTER [--voice V.json]  what an edit changed: facts, hedges, author's lines, voice

Every flag is a place to look, never proof of who wrote something.
Exit codes: 0 done, 1 compare found something to resolve, 2 bad input.
"""
import argparse, collections, difflib, json, re, statistics, sys, unicodedata, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor"))
import slop_cop_scan as sc  # noqa: E402  (MIT, see vendor/LICENSE)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# ---------------------------------------------------------------- reading files

def docx_text(path):
    """Accepts tracked changes: inserted text is kept, deleted text is not (it lives in w:delText)."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        def load(n): return ET.fromstring(z.read(n)) if n in names else None
        doc, foot, end = load("word/document.xml"), load("word/footnotes.xml"), load("word/endnotes.xml")
    def para(p):
        out = []
        for el in p.iter():
            if el.tag == W + "t": out.append(el.text or "")
            elif el.tag == W + "tab": out.append(" ")
            elif el.tag in (W + "br", W + "cr"): out.append("\n")
            elif el.tag == W + "footnoteReference": out.append(f"[^{el.get(W + 'id')}]")
            elif el.tag == W + "endnoteReference": out.append(f"[^e{el.get(W + 'id')}]")
        style = p.find(f"{W}pPr/{W}pStyle")
        t, s = "".join(out).strip(), (style.get(W + "val") if style is not None else "") or ""
        m = re.match(r"heading\s*(\d)", s, re.I)
        if t and m: return "#" * int(m.group(1)) + " " + t
        if t and s.lower() == "title": return "# " + t
        return t
    parts = [t for t in (para(p) for p in doc.iter(W + "p")) if t]
    for root, tag, pre in ((foot, "footnote", ""), (end, "endnote", "e")):
        if root is None: continue
        for f in root.iter(W + tag):
            if f.get(W + "type"): continue  # separators
            t = " ".join(filter(None, (para(p) for p in f.iter(W + "p"))))
            if t: parts.append(f"[^{pre}{f.get(W + 'id')}]: {t}")
    return "\n\n".join(parts) + "\n"


def read(path):
    p = Path(path)
    if not p.is_file(): die(f"File not found: {path}")
    try:
        t = docx_text(p) if p.suffix.lower() == ".docx" else p.read_text(encoding="utf-8-sig")
    except (UnicodeDecodeError, zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        die(f"Could not read {path}: {e}. Use .docx, .md or .txt (UTF-8).")
    if not t.strip(): die(f"Empty file: {path}")
    return t.replace("\r\n", "\n")


def die(msg):
    print(msg, file=sys.stderr); sys.exit(2)


NOTE = re.compile(r"^\[\^[^\]]+\]:")
FURNITURE = re.compile(r"^\s*(#{1,6}\s|\||>|[-*+]\s|\d+[.)]\s|!\[|```|---+\s*$|<)")

def paragraphs(text):
    """[(line_no, text)] of blocks. A file with no blank lines is read one line per paragraph."""
    lines, out, buf, start = text.split("\n"), [], [], 1
    single = not re.search(r"\n\s*\n", text.strip())
    for i, l in enumerate(lines, 1):
        if l.strip():
            if not buf: start = i
            buf.append(l)
        if buf and (single or not l.strip() or i == len(lines)):
            out.append((start, "\n".join(buf))); buf = []
    return out


def prose(text):
    """Body paragraphs only: no headings, lists, tables, block quotes, footnotes or short labels."""
    return [(n, p) for n, p in paragraphs(text)
            if not FURNITURE.match(p) and not NOTE.match(p) and len(p.split()) >= 12]


ABBR = re.compile(r"\b(Mr|Mrs|Ms|Dr|Prof|St|No|vs|etc|Inc|Ltd|Co|Fig|Vol|pp|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|e\.g|i\.e|[A-Z])\.$")

def sentences(p):
    p = re.sub(r"\[\^[^\]]+\]", "", re.sub(r"\s+", " ", p)).strip()
    out, start = [], 0
    for m in re.finditer(r"[.!?][\"'”’)\]]*\s+(?=[\"'“‘(\[]*[A-Z0-9])", p):
        if ABBR.search(p[start:m.end()].strip()): continue
        out.append(p[start:m.end()].strip()); start = m.end()
    if p[start:].strip(): out.append(p[start:].strip())
    return out


def words(s): return re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", s)


def quoted(text):
    return [(m.start(), m.end()) for m in re.finditer(r"“[^”\n]{0,600}”|\"[^\"\n]{0,600}\"|`[^`\n]+`|https?://\S+", text)]

# ---------------------------------------------------------------- tells the general scanner misses

CUT, LOOK = "fix", "judge"
TELLS = [
 ("leftover from a chatbot", CUT, r"\b(as an ai\b|i hope this helps|certainly! here|here(?:'|’)s (?:a|the|your) (?:revised|updated|polished|improved) (?:version|draft|essay)|would you like me to|let me know if you(?:'|’)d like|\[(?:insert|your|add|source|citation needed)[^\]]*\]|oaicite|contentreference|turn\d+search\d+|utm_source=(?:chatgpt|openai|perplexity|copilot))", "Delete it."),
 ("the essay rates its own evidence", CUT, r"\bthe (?:clearest|cleanest|starkest|most (?:striking|telling|revealing|important|interesting|compelling)) (?:\w+ )?(?:example|finding|evidence|case|illustration|result|number|thing|part)\b", "Give the evidence and let the reader rate it."),
 ("tells the reader it matters", CUT, r"\b(?:th(?:is|at) (?:distinction|difference|point|detail|last (?:part|point)|gap|shift|nuance)? ?(?:really |also )?matters\b(?! to\b)|(?:it is|it's|it’s|is) worth (?:noting|pausing|remembering|stressing|dwelling|asking|emphasi[sz]ing)|matters more than (?:it|people|you)|the significance of this|bears repeating|the implications are)", "Say what follows from it, or cut it."),
 ("signpost", LOOK, r"\b(?:this (?:essay|article|piece|paper|section|chapter) (?:will |then |also )?(?:explores?|examines?|argues?|looks? at|discuss(?:es)?|considers?|turns to|sets out|traces|unpacks)|(?:let us|let(?:'|’)s) (?:turn|look|consider|explore|unpack|begin|start)|we (?:now|will now|next) turn to|as we (?:will|shall|(?:'|’)ll) see|as (?:noted|discussed|mentioned) (?:above|earlier|previously)|before (?:we|i) (?:go|get|turn|dive))\b", "Usually cut. One roadmap sentence is fine in a long paper."),
 ("staged reveal", CUT, r"\b(?:the|one|a|my|here(?:'|’)s the|and the|but the) (?:\w+ )?(?:result|problem|catch|answer|upshot|lesson|kicker|twist|truth|irony|takeaway|bottom line|best part|worst part|point)(?: is| was)?(?: simple| clear)?: ", "Write it as a plain sentence."),
 ("lone-expert setup", CUT, r"\b(?:what (?:most|many|few) (?:people|of us|readers|leaders|critics) (?:get wrong|miss|overlook|forget|don(?:'|’)t (?:see|realize|know))|(?:nobody|no one|few people) (?:tells you|talks? about|is talking about|notices?)|often[- ]overlooked|the part (?:that )?(?:everyone|most people|nobody)|contrary to popular belief)\b", "Make the claim stand on its own."),
 ("hidden-depth phrase", CUT, r"\b(?:the (?:real|deeper|bigger|larger|underlying) (?:question|issue|problem|story|work|lesson|challenge|point|risk|danger|truth)|at (?:its|their) (?:core|heart)|what (?:really|truly|actually) (?:matters|counts)|the heart of the matter|on a deeper level|something (?:deeper|larger|more fundamental))\b", "Say the specific thing."),
 ("saying-shaped sentence", LOOK, r"(?:\b\w+ without \w+ is (?:just|merely|only|simply|nothing)\b|\bis the new \w+[.,]|\bthe best \w+ (?:is|are) the ones? (?:that|who|you)\b|\bnot a (?:bug|destination|luxury|sprint)\b|\bwhat gets \w+ gets\b|\bisn(?:'|’)t (?:just )?a \w+[.;,] it(?:'|’)s an? )", "Keep it only if the essay has earned it with evidence, or it is the author's own line."),
 ("contrast frame (not X but Y)", LOOK, r"(?:\bnot (?:just|only|merely|simply|because|about|whether)\b[^.;:!?]{2,90}\b(?:but|it(?:'|’)s|it is)\b|\b(?:isn(?:'|’)t|is not|aren(?:'|’)t|are not|wasn(?:'|’)t|was not) (?:about |just |only |simply |merely |an? |the )[^.;!?]{2,80}[.;,—–] ?(?:it|they|this|that)(?:'|’)?(?:s| is| are| was|re)\b|\bless (?:about )?[^.,;]{2,40}(?:,)? (?:and )?more (?:about )?|\bthe (?:question|issue|problem|point|answer) is(?:n(?:'|’)t| not)\b)", "State the positive half. Keep it if someone really holds the first half."),
 ("arguing with no one", LOOK, r"(?:^|[.!?]\s+)(?:to be (?:clear|sure|fair)\b|this is not to say|none of this (?:is to say|means)|that(?:'|’)s not to say|don(?:'|’)t get me wrong|make no mistake|of course,)", "Cut unless it answers an objection a real reader has."),
 ("everyone-knows claim", LOOK, r"\b(?:we all (?:know|want|feel|remember)|everyone (?:knows|agrees|wants)|it is (?:clear|obvious|undeniable|no secret|well known|widely (?:known|accepted))|there is no (?:doubt|question|denying)|undeniabl[ey]|inarguabl[ey]|needless to say|increasingly (?:clear|important|common|vital))\b", "Support it, narrow it, or cut it."),
 ("proof word: check the evidence", LOOK, r"\b(?:proves?|proven|guarantees?|ensures?|inevitabl[ey]|the only (?:way|reason|thing)|every single|will (?:transform|reshape|redefine|revolutioni[sz]e))\b", "Does the source support a word this strong?"),
 ("cause word: check the evidence", LOOK, r"\b(?:caus(?:es|ed)|leads? to|led to|results? in|resulted in|because of this|is (?:driven|explained) by|drives|drove|which is why|that is why|that(?:'|’)s why)\b", "Does the source show cause, or only that two things go together?"),
 ("unsourced authority", LOOK, r"\b(?:(?:some|many|most|several) (?:people|experts|critics|observers|scholars|researchers|studies|commentators) (?:say|argue|believe|suggest|claim|think|agree|show|have)|(?:studies|research|experts|evidence|surveys?) (?:show|shows|suggest|suggests|agree|indicates?|say|says)|it is (?:widely |often |generally )?(?:said|believed|thought|argued|understood))\b", "Name the source, say it is your view, or cut it."),
 ("stock AI phrase", CUT, r"\b(?:rich tapestry|ever[- ](?:evolving|changing)|fast[- ]paced world|now more than ever|in (?:today(?:'|’)s|an era of|a world (?:where|of|in which))|double[- ]edged sword|at the intersection of|a testament to|pav(?:e|es|ing) the way|sheds? light on|plays? an? (?:\w+ )?role in|navigat(?:e|es|ing) the (?:complex|challeng|landscape)\w*|strikes? a (?:delicate )?balance|raises? (?:important|profound|difficult|serious) questions|only time will tell|the stakes (?:are|could not be|couldn(?:'|’)t be)|a delicate balance|begs the question|the fabric of)", "Use the plain, specific version."),
 ("current AI favourite", LOOK, r"\b(?:quietly|genuinely|load[- ]bearing|doing (?:a lot of|the heavy|real) (?:work|lifting)|earns? (?:its|their) (?:place|keep)|(?:the )?shape of the (?:problem|work|argument)|hold(?:s|ing)? space|lived experience|sits? (?:with|at)|lands? differently|friction|scaffold(?:ing|s)?|nuanced?|deeply|profound(?:ly)?|compelling|resonat(?:e|es|ed)|liminal|reckoning|interrogat(?:e|es|ing)|grappl(?:e|es|ing) with)\b", "Fine once if it is the exact word. Repeats read as machine habit."),
]
TELLS = [(n, s, re.compile(p, re.I | re.M), f) for n, s, p, f in TELLS]
HEDGES = re.compile(r"\b(may|might|could|perhaps|probably|possibly|likely|unlikely|seems?|seemed|appears?|appeared|suggests?|suggested|(?:about|around)(?= (?:\$|\d|half|a |one|two|three|four|five|ten))|roughly|nearly|almost|often|sometimes|usually|generally|partly|largely|mostly|some|I think|I believe|I suspect|in my view)\b", re.I)
NEG = re.compile(r"\b(not|never|cannot|\w+n['’]t)\b", re.I)
STRONG = re.compile(r"\b(prov(?:e|es|ed|en)|shows?|showed|demonstrat\w+|caus(?:e|es|ed)|ensures?|guarantees?|always|never|clearly|must|all|every|only|will)\b", re.I)
CAUSE = re.compile(r"\b(caus(?:e|es|ed)|because|led to|leads? to|drove|drives?|prove[sdn]?|result(?:s|ed) in)\b", re.I)
HIDDEN = {"\u200b": "zero-width space", "\u200c": "zero-width non-joiner", "\u200d": "zero-width joiner", "\u2060": "word joiner", "\ufeff": "byte-order mark", "\u00ad": "soft hyphen", "\u202a": "direction mark", "\u202b": "direction mark", "\u202c": "direction mark", "\u202d": "direction mark", "\u202e": "direction mark"}


def scan(text, voice=None):
    ps, flags, spans = prose(text), [], quoted(text)
    wc = sum(len(words(p)) for _, p in ps) or 1
    line = lambda i: text.count("\n", 0, i) + 1
    def add(kind, sev, ln, quote, fix): flags.append({"kind": kind, "level": sev, "line": ln, "quote": " ".join(quote.split())[:150], "fix": fix})
    starts = [0]
    for l in text.split("\n"): starts.append(starts[-1] + len(l) + 1)
    for n, p in paragraphs(text):
        if NOTE.match(p): continue
        base = starts[n - 1]
        for kind, sev, rx, fix in TELLS:
            for m in rx.finditer(p):
                a, b = base + m.start(), base + m.end()
                if kind != "leftover from a chatbot" and any(a < e and b > s for s, e in spans): continue
                lo, hi = max(0, m.start() - 35), min(len(p), m.end() + 45)
                add(kind, sev, line(a + len(m.group()) - len(m.group().lstrip(" .!?\n"))), p[lo:hi], fix)
    for i, ch in enumerate(text):
        if ch in HIDDEN and not (ch == "\ufeff" and i == 0):
            add("hidden character: " + HIDDEN[ch], CUT, line(i), text[max(0, i - 25):i + 25].replace(ch, "⟦here⟧"), "Remove it. Copying from chat tools or web pages leaves these behind.")
    for m in re.finditer(r"\b\w+\b", text):
        w = m.group()
        if re.search(r"[A-Za-z]", w) and re.search(r"[\u0370-\u03ff\u0400-\u04ff]", w):
            add("look-alike letter from another alphabet", CUT, line(m.start()), w, "Retype the word.")
    # general scanner: keep its phrase-level findings, drop its verdict (it is tuned for web copy, not essays)
    body = "\n\n".join(p for _, p in ps)
    general = sc.analyze(body, genre="academic", audience="academic") if body else {"high": {}, "medium": {}}
    seen = " ".join(f["quote"].lower() for f in flags)
    skip = {"em_dashes", "uniform_rhythm", "crafted_closer", "two_word_punchlines", "three_beat_stacks", "anaphora", "short_sentence_clusters_m", "short_sentence_clusters_h"}  # covered by the shape checks, noisy on essays
    for sev, sect in ((CUT, "high"), (LOOK, "medium")):
        for key, hits in general.get(sect, {}).items():
            if key in skip or key not in sc._SLOP_GUIDANCE or not isinstance(hits, list): continue
            _, _, label, fix = sc._SLOP_GUIDANCE[key]
            for h in hits:
                q = next((x for x in (h if isinstance(h, (tuple, list)) else [h]) if isinstance(x, str) and len(x) > 3), "")
                q = " ".join(q.split())
                if not q or q.lower() in seen: continue
                if re.search(r"\\b|\(\?|\\s", q):  # some lists store the pattern, not the match
                    try: hit = re.search(q, text, re.I)
                    except re.error: hit = None
                    if not hit: continue
                    q = " ".join(hit.group().split())
                    if q.lower() in seen: continue
                i = text.lower().find(q.lower()[:40])
                if i >= 0 and any(i < e and i + len(q) > s for s, e in spans): continue
                add(label, sev, line(i) if i >= 0 else 0, q, fix)
    # shape of the whole piece
    shape, S = [], [(n, s) for n, p in ps for s in sentences(p)]
    L = [len(words(s)) for _, s in S]
    if len(L) >= 12 and statistics.pstdev(L) < 6.5: shape.append(f"Sentences are all about the same length (average {statistics.mean(L):.0f} words, spread {statistics.pstdev(L):.1f}). Vary them.")
    P = [len(words(p)) for _, p in ps]
    if len(P) >= 6 and statistics.pstdev(P) / statistics.mean(P) < 0.28: shape.append(f"Paragraphs are all about the same size (average {statistics.mean(P):.0f} words).")
    ends = [sentences(p)[-1] for _, p in ps if len(sentences(p)) >= 3]
    kick = [e for e in ends if len(words(e)) <= 9]
    if len(ends) >= 5 and len(kick) / len(ends) >= 0.35: shape.append(f"{len(kick)} of {len(ends)} paragraphs end on a short punchy line, e.g. “{kick[0]}” Keep the best one or two.")
    tri = re.findall(r"\b[\w’'-]+(?: [\w’'-]+)?, [\w’'-]+(?: [\w’'-]+)?,? (?:and|or) [\w’'-]+", body)
    if len(tri) >= 4 and len(tri) * 500 / wc > 2.5: shape.append(f"{len(tri)} lists of three in {wc} words, e.g. “{tri[0]}”. Use the true number of items.")
    con = sum(f["kind"].startswith(("contrast frame", "negation reversal")) for f in flags)
    if con >= 3 and con * 500 / wc > 1: shape.append(f"“Not X but Y” is used {con} times. Once can be a choice; this many is a habit.")
    dash = len(re.findall(r"—| – | -- ", body))
    vm = (voice or {}).get("measures", {}).get("dashes per 1,000 words", {}).get("mean")
    if dash >= 3 and dash * 1000 / wc > max(4, 1.5 * (vm or 0)): shape.append(f"{dash} dashes used as connectors in {wc} words" + (f" (the author's own rate is {vm:.1f} per 1,000)." if vm is not None else "."))
    run = 1
    for (n0, a), (n1, b) in zip(S, S[1:]):
        same = words(a)[:1] and words(b)[:1] and words(a)[0].lower() == words(b)[0].lower()
        run = run + 1 if same else 1
        if run == 4: shape.append(f"Four sentences in a row start with “{words(b)[0]}” near line {n1}.")
    grams = collections.Counter()
    toks = [w.lower() for w in words(body)]
    for k in (3, 4):
        for i in range(len(toks) - k + 1):
            g = toks[i:i + k]
            if sum(len(w) > 4 for w in g) >= 2: grams[" ".join(g)] += 1
    pet = [(g, c) for g, c in grams.most_common(30) if c >= 4]
    if pet: shape.append("Phrases used again and again: " + ", ".join(f"“{g}” ×{c}" for g, c in pet[:4]) + ". Key terms may repeat; pet phrases should not.")
    read_ = []
    for n, s in S:
        if len(words(s)) > 38: read_.append({"line": n, "words": len(words(s)), "quote": s[:130]})
    comp = general.get("comprehension", {}).get("patterns", {}).get("F1_undefined_acronyms")
    ac = sc._comp_signal(comp)[1] if comp else []
    grade = general.get("comprehension", {}).get("metrics", {})
    weak = sum(f["level"] == CUT for f in flags)
    flags.sort(key=lambda f: (f["level"] != CUT, f["line"]))
    out = {"words": wc, "paragraphs": len(ps), "sentences": len(S), "average_sentence": round(statistics.mean(L), 1) if L else 0,
           "fix_flags": weak, "judge_flags": len(flags) - weak, "fix_per_1000_words": round(weak * 1000 / wc, 1),
           "flags": flags, "shape": shape, "long_sentences": read_, "undefined_acronyms": [m.group(1) if (m := re.match(r"\('(\w+)'", str(a))) else str(a) for a in ac], "readability": {k: v for k, v in grade.items() if isinstance(v, (int, float))}}
    for m in re.finditer(r"\[(?:\*\*)?(?:note|editor|ed\.|tk|todo|xx)[^\]]{0,300}\]|\b(?:TK|TODO|XXX)\b", text, re.I if "[" in text else 0):
        if m.group().startswith("[") or m.group().isupper(): add("leftover note or blank", CUT, line(m.start()), m.group(), "Resolve it or list it for the author.")
    refs, defs = set(re.findall(r"\[\^([^\]]+)\](?!:)", text)), set(re.findall(r"(?m)^\[\^([^\]]+)\]:", text))
    if refs - defs: shape.append(f"{len(refs - defs)} footnote markers have no footnote text in this file ({', '.join(sorted(refs - defs)[:6])}…). Get the notes before checking claims.")
    if voice: out["voice"], out["voice confidence"] = drift(voice, measure(body)), confidence(voice)
    return out

# ---------------------------------------------------------------- voice

def measure(body):
    S = [s for _, p in paragraphs(body) for s in sentences(p)]
    L = [len(words(s)) for s in S if words(s)] or [0]
    t = words(body); n = len(t) or 1
    per = lambda rx: len(re.findall(rx, body, re.I)) * 1000 / n
    pl = [len(sentences(p)) for _, p in paragraphs(body)] or [0]
    return {
        "average sentence length (words)": statistics.mean(L), "spread of sentence length": statistics.pstdev(L),
        "% of sentences under 9 words": 100 * sum(x < 9 for x in L) / len(L), "% of sentences over 30 words": 100 * sum(x > 30 for x in L) / len(L),
        "sentences per paragraph": statistics.mean(pl), "average word length (letters)": sum(map(len, t)) / n,
        "commas per sentence": body.count(",") / len(L), "dashes per 1,000 words": per(r"—| – | -- "),
        "semicolons per 1,000 words": per(";"), "colons per 1,000 words": per(r":(?=\s)"), "brackets per 1,000 words": per(r"\((?!http)"),
        "questions per 100 sentences": 100 * sum(s.rstrip("\"”’')").endswith("?") for s in S) / len(L),
        "contractions per 1,000 words": per(r"\b\w+(?:n['’]t|['’](?:re|ve|ll|m|d))\b|\b(?:it|that|there|here|what|he|she|let)['’]s\b"),
        "I / me / my per 1,000 words": per(r"\b(?:I|me|my|mine)\b(?!\.)"), "we / us / our per 1,000 words": per(r"\b(?:we|us|our|ours)\b"),
        "you / your per 1,000 words": per(r"\b(?:you|your|yours)\b"),
        "% of sentences starting And/But/So": 100 * sum(bool(re.match(r"[\"“(]*(And|But|So|Yet|Or)\b", s)) for s in S) / len(L),
        "hedges per 1,000 words": len(HEDGES.findall(body)) * 1000 / n,
    }


def chunks(body, size=350):
    out, cur, k = [], [], 0
    for _, p in paragraphs(body):
        cur.append(p); k += len(words(p))
        if k >= size: out.append("\n\n".join(cur)); cur, k = [], 0
    if cur and k >= size * 0.6: out.append("\n\n".join(cur))
    return out


def build_voice(texts):
    bodies = ["\n\n".join(p for _, p in prose(t)) for t in texts]
    body = "\n\n".join(bodies); cs = [c for b in bodies for c in chunks(b)]
    n = len(words(body))
    if n < 300: die(f"Only {n} words of running prose in the samples. Need 300 at the very least, 1,500 or more to trust.")
    ms = [measure(c) for c in cs] or [measure(body)]
    whole = measure(body)
    out = {"words": n, "chunks": len(ms), "confidence": "good" if n >= 1500 and len(ms) >= 4 else "low: treat as a hint", "measures": {}}
    for k in whole:
        v = [m[k] for m in ms]
        out["measures"][k] = {"mean": round(whole[k], 2), "spread": round(statistics.stdev(v), 2) if len(v) > 2 else None}
    first = collections.Counter(words(s)[0] for _, p in paragraphs(body) for s in sentences(p) if words(s))
    out["common first words"] = [w for w, c in first.most_common(10) if c > 1]
    return out


def drift(voice, now):
    """Measures where the text sits well outside the author's own chunk-to-chunk variation."""
    out = []
    for k, v in now.items():
        ref = voice["measures"].get(k)
        if not ref: continue
        sp = max(ref["spread"] or 0.35 * abs(ref["mean"]), 0.12 * abs(ref["mean"]), 0.1 if "length" in k or "commas" in k else 1.0)
        z = (v - ref["mean"]) / sp
        if abs(z) >= 2: out.append({"measure": k, "author": ref["mean"], "text": round(v, 2), "direction": "higher" if z > 0 else "lower", "gap": round(abs(z), 1)})
    return sorted(out, key=lambda d: -d["gap"])


def confidence(voice): return "" if voice.get("confidence") == "good" else f" (LOW CONFIDENCE: only {voice.get('words')} words of samples)"

# ---------------------------------------------------------------- compare

NUM = re.compile(r"(?<![\w^])[$€£]?\d[\d,]*(?:\.\d+)?(?:\s?%|\s(?:percent|per cent|million|billion|trillion|thousand)\b)?")
UNITS = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()

def nums(t):
    t = re.sub(r"\[\^[^\]]+\]:?", "", re.sub(r"(?m)^\s*(?:#+\s*)?\d+(?:\.\d+)*[.)]?\s+(?=\S)", "", t))
    c = collections.Counter(re.sub(r"\s?(percent|per cent|%)", "%", m.group().replace(",", "")).strip().lower() for m in NUM.finditer(t))
    for w in words(t):  # so "forty-four of 44" style changes are not reported as lost numbers
        if w.lower() in UNITS: c[str(UNITS.index(w.lower()) + 1)] += 1
    return c


def names(t):
    out = collections.Counter()
    for _, p in paragraphs(t):
        if p.startswith("#"): continue
        for s in sentences(p):
            for m in re.finditer(r"(?<!^)(?<![.!?:“\"] )\b([A-Z][\w’'-]+(?:\s+(?:of|the|for|and|de|du|la)\s+[A-Z][\w’'-]+|\s+[A-Z][\w’'-]+)*)", s):
                w = re.sub(r"['’]s$", "", m.group(1))
                if not re.search(r"['’](?:d|ll|ve|m|re|t)$", w) and len(w) > 2: out[w] += 1
    return out


def compare(a, b, voice=None):
    r, A, B = {}, [s for _, p in paragraphs(a) for s in sentences(p)], [s for _, p in paragraphs(b) for s in sentences(p)]
    diff = lambda f: (sorted((f(a) - f(b)).keys()), sorted((f(b) - f(a)).keys()))
    na, nb = nums(a), nums(b)
    small = {"1", "2", "3"}  # "one", "two": rarely facts
    r["numbers lost"], r["numbers added"] = sorted(set(na) - set(nb) - small), sorted(set(nb) - set(na) - small)
    near = lambda t, n: {w.lower() for _, p in paragraphs(t) for s in sentences(p) if n in nums(s) for w in words(s) if len(w) > 4}
    r["numbers now used differently"] = [n for n in sorted((set(na) & set(nb)) - small) if re.search(r"[^\d]|\d{3}", n) and not re.fullmatch(r"(19|20)\d\d", n) and near(a, n) and len(near(a, n) & near(b, n)) / len(near(a, n) | near(b, n)) < 0.25]
    norm = lambda q: re.sub(r"\W+", " ", q).strip().lower()
    qa, qb = ({m.group(1) for m in re.finditer(r"[“\"]([^”\"\n]{12,600})[”\"]", t)} for t in (a, b))
    r["quotations lost or altered"] = sorted(q for q in qa if norm(q) not in norm(b))
    r["quotations added"] = sorted(q for q in qb if norm(q) not in norm(a))
    ua, ub = (set(u.rstrip(".,;)") for u in re.findall(r"https?://[^\s\]>]+", t)) for t in (a, b))
    r["links lost"], r["links added"] = sorted(ua - ub), sorted(ub - ua)
    fa, fb = (len(set(re.findall(r"\[\^([^\]]+)\](?!:)", t))) for t in (a, b))
    r["names lost"] = [n for n in sorted(names(a)) if n.lower() not in b.lower()]
    r["names added"] = [n for n in sorted(names(b)) if n.lower() not in a.lower()]
    pa, pb = ([p for _, p in prose(t)] for t in (a, b))
    pos = [(i, max(range(len(pb)), key=lambda j: difflib.SequenceMatcher(None, p, pb[j]).quick_ratio(), default=-1)) for i, p in enumerate(pa)]
    pos = [(i, j) for i, j in pos if j >= 0 and difflib.SequenceMatcher(None, pa[i], pb[j]).ratio() > 0.6]
    seq = [j for _, j in pos]; run, prev = [1] * len(seq), [-1] * len(seq)  # longest run still in order; the rest moved
    for x in range(len(seq)):
        for y in range(x):
            if seq[y] <= seq[x] and run[y] + 1 > run[x]: run[x], prev[x] = run[y] + 1, y
    stay, x = set(), (max(range(len(seq)), key=run.__getitem__) if seq else -1)
    while x >= 0: stay.add(x); x = prev[x]
    r["paragraphs moved"] = [" ".join(pa[i].split()[:10]) + "…" for k, (i, _) in enumerate(pos) if k not in stay]
    # match every original sentence to its closest survivor
    keyB = [set(w.lower() for w in words(s)) for s in B]
    kept = edited = 0; gone, shifts, used = [], [], set()
    for s in A:
        ws = set(w.lower() for w in words(s))
        if len(ws) < 4: continue
        cand = sorted(range(len(B)), key=lambda i: -len(ws & keyB[i]) / (len(ws | keyB[i]) or 1))[:4]
        best = max(((difflib.SequenceMatcher(None, s.lower(), B[i].lower()).ratio(), i) for i in cand), default=(0, -1))
        if best[0] >= 0.97: kept += 1; used.add(best[1])
        elif best[0] >= 0.6 and len(ws & keyB[best[1]]) / (len(ws | keyB[best[1]]) or 1) >= 0.35:
            edited += 1; used.add(best[1]); t = B[best[1]]
            why = []
            h0, h1 = (collections.Counter(x.lower() for x in HEDGES.findall(z)) for z in (s, t))
            if sum(h1.values()) < sum(h0.values()): why.append("hedge removed: " + ", ".join(h0 - h1))
            s0, s1 = (collections.Counter(x.lower() for x in STRONG.findall(z)) for z in (s, t))
            if s1 - s0: why.append("stronger word added: " + ", ".join(s1 - s0))
            near = " ".join(B[max(0, best[1] - 1):best[1] + 2])  # a split sentence may carry the word next door
            if bool(NEG.search(s)) != bool(NEG.search(t)) and not (NEG.search(s) and NEG.search(near)): why.append("a “not” was added or removed")
            if why: shifts.append({"before": s, "after": t, "check": "; ".join(why)})
        else: gone.append(s)
    tot = kept + edited + len(gone) or 1
    new = [s for i, s in enumerate(B) if i not in used and len(words(s)) >= 5 and s not in A]
    r["footnotes"] = f"{fa} -> {fb}"
    r["words"] = f"{len(words(a))} -> {len(words(b))}"
    r["author's sentences"] = {"unchanged %": round(100 * kept / tot), "edited %": round(100 * edited / tot), "gone %": round(100 * len(gone) / tot)}
    r["sentences where certainty or meaning may have moved"] = shifts
    r["original sentences with no match (cut, merged or rewritten)"] = gone
    r["new sentences"] = new
    if voice:
        body = lambda t: "\n\n".join(p for _, p in prose(t))
        r["voice confidence"] = confidence(voice)
        r["voice drift before"], r["voice drift after"] = drift(voice, measure(body(a))), drift(voice, measure(body(b)))
    sa, sb = scan(a), scan(b)
    r["fix flags per 1,000 words"] = f"{sa['fix_per_1000_words']} -> {sb['fix_per_1000_words']}"
    return r

# ---------------------------------------------------------------- output

def show_scan(r):
    print(f"{r['words']} words of running prose (headings, lists and notes left out), {r['paragraphs']} paragraphs, average sentence {r['average_sentence']} words")
    print(f"{r['fix_flags']} to fix ({r['fix_per_1000_words']} per 1,000 words), {r['judge_flags']} to judge\n")
    for lev, title in ((CUT, "FIX (usually wrong in an essay)"), (LOOK, "JUDGE (keep if deliberate, sourced, or the author's habit)")):
        g = collections.OrderedDict()
        for f in r["flags"]:
            if f["level"] == lev: g.setdefault((f["kind"], f["fix"]), []).append(f)
        if g: print(title)
        for (k, fix), fs in g.items():
            print(f"  {k} ×{len(fs)}. {fix}")
            for f in fs[:8]: print(f"    line {f['line']}: …{f['quote']}…" if f["line"] else f"    …{f['quote']}…")
            if len(fs) > 8: print(f"    and {len(fs) - 8} more (use --json for all)")
        if g: print()
    if r["shape"]: print("SHAPE OF THE PIECE"); [print("  " + s) for s in r["shape"]]; print()
    if r["long_sentences"] or r["undefined_acronyms"]:
        print("LONG OR UNEXPLAINED (fine if it reads easily aloud, or if it is how this author writes)")
        for s in r["long_sentences"][:10]: print(f"  line {s['line']}: {s['words']} words: {s['quote']}…")
        if len(r["long_sentences"]) > 10: print(f"  and {len(r['long_sentences']) - 10} more long sentences")
        if r["undefined_acronyms"]: print("  Short forms that may need spelling out: " + ", ".join(r["undefined_acronyms"]))
        print()
    if "voice" in r: show_drift("VOICE: where this differs from the author's samples" + r["voice confidence"], r["voice"])
    print("A flag is a place to look. It does not show who or what wrote the text.")


def show_drift(title, d):
    print(title)
    for x in d: print(f"  {x['measure']}: author {x['author']}, here {x['text']} ({x['direction']})")
    if not d: print("  Nothing outside the author's normal range.")
    print()


def show_compare(r):
    must = ["numbers lost", "numbers added", "numbers now used differently", "quotations lost or altered", "quotations added", "links lost", "links added", "names lost", "names added"]
    print(f"All words {r['words']}. Footnotes {r['footnotes']}. Fix flags per 1,000 words {r['fix flags per 1,000 words']}.")
    s = r["author's sentences"]; print(f"Author's sentences: {s['unchanged %']}% unchanged, {s['edited %']}% edited, {s['gone %']}% gone.\n")
    print("ACCOUNT FOR EACH OF THESE")
    for k in must: print(f"  {k}: " + (" | ".join(r[k][:40]) if r[k] else "none"))
    if r["paragraphs moved"]: print("\nPARAGRAPHS MOVED (recheck footnote order, and what “this” and “the same” point at): " + " | ".join(r["paragraphs moved"]))
    for k in ("sentences where certainty or meaning may have moved",):
        print(f"\n{k.upper()}: {len(r[k])}")
        for x in r[k]: print(f"  [{x['check']}]\n    before: {x['before']}\n    after:  {x['after']}")
    for k in ("original sentences with no match (cut, merged or rewritten)", "new sentences"):
        print(f"\n{k.upper()}: {len(r[k])}" + ("  (* states a cause, a proof or a hedge: check the replacement keeps it honest)" if k.startswith("original") and r[k] else ""))
        for x in r[k]: print(("  * " if k.startswith("original") and (CAUSE.search(x) or HEDGES.search(x)) else "  - ") + x)
    print()
    if "voice drift after" in r:
        if not r["voice drift before"]: print("Note: the original shows no drift at all. If the voice file was made from this draft, the voice checks below prove nothing.")
        show_drift("VOICE BEFORE THE EDIT", r["voice drift before"]); show_drift("VOICE AFTER THE EDIT" + r["voice confidence"], r["voice drift after"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("extract"); p.add_argument("file"); p.add_argument("-o", "--out")
    p = sub.add_parser("voice"); p.add_argument("files", nargs="+"); p.add_argument("-o", "--out")
    p = sub.add_parser("scan"); p.add_argument("file"); p.add_argument("--voice"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("compare"); p.add_argument("before"); p.add_argument("after"); p.add_argument("--voice"); p.add_argument("--json", action="store_true")
    a = ap.parse_args()
    v = None
    if getattr(a, "voice", None):
        try: v = json.loads(Path(a.voice).read_text(encoding="utf-8")); v["measures"]
        except (OSError, ValueError, KeyError): die(f"Not a voice file: {a.voice}. Make one with: essay.py voice SAMPLE -o V.json")
    if a.cmd in ("extract", "voice"):
        out = read(a.file) if a.cmd == "extract" else json.dumps(build_voice([read(f) for f in a.files]), indent=2, ensure_ascii=False) + "\n"
        if a.out: Path(a.out).write_text(out, encoding="utf-8"); print(f"Wrote {a.out}")
        else: sys.stdout.write(out)
        return 0
    if a.cmd == "scan":
        r = scan(read(a.file), v); print(json.dumps(r, indent=2, ensure_ascii=False)) if a.json else show_scan(r); return 0
    r = compare(read(a.before), read(a.after), v)
    print(json.dumps(r, indent=2, ensure_ascii=False)) if a.json else show_compare(r)
    return 1 if any(r[k] for k in ("numbers lost", "numbers added", "quotations lost or altered", "quotations added", "links added", "names added", "sentences where certainty or meaning may have moved")) else 0


if __name__ == "__main__":
    try: sys.exit(main())
    except BrokenPipeError: sys.exit(0)
