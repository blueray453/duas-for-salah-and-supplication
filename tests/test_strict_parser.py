"""The adoc parser must report problems, never repair them.  One synthetic snippet per error code."""
import sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import adoc_to_json as a2j

AR = "الْحَمْدُ لِلَّهِ"
HEAD = "= T\n\n== Chapter\n\n"


def run(body):
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "t.adoc"
        f.write_text(HEAD + body, encoding="utf-8")
        errors = a2j.ParseErrors()
        _, entries = a2j.parse_adoc(f, errors)
        duas = a2j.convert(entries, errors)
    return errors, duas


def codes(errors):
    return sorted({e["code"] for e in errors})


# a clean dua passes
err, duas = run(f"[.reference]\nQuran 1:2\n\n[.arabic-text]\n--\n{AR}\n--\n")
assert not err and len(duas) == 1, err

# no [.arabic-text]: the Arabic is NOT rebuilt from the word rows
err, duas = run(f"[.reference]\nSM 1\n\n[.word-by-word]\n--\n{AR} – bn – en\n--\n")
assert codes(err) == ["MISSING_ARABIC_TEXT"] and not duas, (codes(err), duas)

# entry with nothing at all is reported, not silently skipped
err, duas = run("[.reference]\nSM 1\n")
assert codes(err) == ["ENTRY_WITHOUT_ARABIC"] and not duas

# same block twice: not merged
err, _ = run(f"[.reference]\nSM 1\n\n[.arabic-text]\n--\n{AR}\n--\n\n[.arabic-text]\n--\n{AR}\n--\n")
assert "DUPLICATE_BLOCK" in codes(err)
err, _ = run(f"[.reference]\nSM 1\n\n[.arabic-text]\n--\n{AR}\n--\n\n[.translation-english]\n--\none\n--\n\n[.translation-english]\n--\ntwo\n--\n")
assert "DUPLICATE_BLOCK" in codes(err)

# two notes at the same place: not joined
err, _ = run(f"[.reference]\nSM 1\n\n[.arabic-text]\n--\n{AR}\nfirst note\nsecond note\n--\n")
assert "TWO_NOTES_AT_SAME_PLACE" in codes(err)

# two [.reference] blocks in a row: not merged into one dua
err, _ = run(f"[.reference]\nSM 1\n\n[.reference]\nSM 2\n\n[.arabic-text]\n--\n{AR}\n--\n")
assert codes(err) == ["CONSECUTIVE_REFERENCE_BLOCKS"]

# typo in a role name: content is not silently ignored
err, _ = run(f"[.reference]\nSM 1\n\n[.arabic-text]\n--\n{AR}\n--\n\n[.translation-englsh]\n--\nx\n--\n")
assert codes(err) == ["UNKNOWN_ROLE"]

# content before any [.reference]
err, _ = run(f"[.arabic-text]\n--\n{AR}\n--\n")
assert codes(err) == ["BLOCK_OUTSIDE_ENTRY"]

# text that belongs to no block
err, _ = run(f"[.reference]\nSM 1\n\n[.arabic-text]\n--\n{AR}\n--\n\nsome loose paragraph\nsecond line\n")
assert codes(err) == ["STRAY_TEXT"] and len(err) == 1       # one run = one error

# unclosed '--'
err, _ = run(f"[.reference]\nSM 1\n\n[.arabic-text]\n--\n{AR}\n")
assert "UNCLOSED_BLOCK" in codes(err)

# &&&& template region is ignored, but must be closed
err, duas = run(f"&&&&\n[.arabic-text]\n--\nplaceholder\n--\n&&&&\n\n[.reference]\nSM 1\n\n[.arabic-text]\n--\n{AR}\n--\n")
assert not err and len(duas) == 1
err, _ = run(f"&&&&\n[.reference]\nSM 1\n")
assert codes(err) == ["UNCLOSED_TEMPLATE_REGION"]

# every error carries its adoc line
assert all(isinstance(e["line"], int) and e["line"] > 0 for e in err)
print("strict parser tests passed")
