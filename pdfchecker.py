import sys
import fitz

doc = fitz.open(sys.argv[1])
text = "\n".join(p.get_text() for p in doc)
print("pages:", len(doc), "| characters of text:", len(text))
print(text[:400] if len(text) > 200 else "WARNING: almost no text. This PDF is probably a scan.")