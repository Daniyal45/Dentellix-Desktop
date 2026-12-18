"""Minify w3.min.css down to the w3-* classes that static/index.html uses -> w3.lite.min.css.

Run from dentellix-desktop/:  python scripts/purge_css.py
Re-run after adding a new w3-* class to index.html. Keeps element-only rules (reset, :root, h1...).
Temporary, like the test server it serves (see documents/04- TEMPORARY_WORK.txt).
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "static"
SRC, OUT, PAGE = ROOT / "assets" / "w3.min.css", ROOT / "assets" / "w3.lite.min.css", ROOT / "index.html"

used = set(re.findall(r"w3-[\w-]+", PAGE.read_text(encoding="utf-8")))


def blocks(css: str):
    """Yield (prelude, body) for each top-level `prelude{body}`."""
    i = 0
    while i < len(css):
        j = css.index("{", i)
        depth, k = 1, j + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        yield css[i:j].strip(), css[j + 1:k - 1]
        i = k


def keep(selector: str) -> bool:
    return all(c in used for c in re.findall(r"\.([\w-]+)", selector))


def purge(css: str) -> str:
    out = []
    for prelude, body in blocks(css):
        if prelude.startswith("@media"):
            inner = purge(body)
            if inner:
                out.append(f"{prelude}{{{inner}}}")
        elif prelude.startswith("@"):
            continue  # @keyframes: every w3 animation class is unused here
        else:
            sels = [s.strip() for s in prelude.split(",") if keep(s)]
            if sels:
                out.append(f"{','.join(sels)}{{{body.strip()}}}")
    return "".join(out)


css = re.sub(r"/\*.*?\*/", "", SRC.read_text(encoding="utf-8"), flags=re.S)
css = re.sub(r"\s+", " ", css)
css = re.sub(r"\s*([{};,>])\s*", r"\1", css).replace(";}", "}")
lite = purge(css)
OUT.write_text(lite, encoding="utf-8")
print(f"{SRC.stat().st_size} -> {len(lite.encode())} bytes, {len(used)} w3-* classes referenced")
