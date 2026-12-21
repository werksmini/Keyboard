"""Copy steps/patterns/*.txt into the browser companion's starter beats.

    python3 scripts/sync_companion.py

Run it after adding or editing a pattern so the Pi app and the companion
offer the same beats.
"""
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parent.parent
html_path = root / "companion" / "index.html"
texts = [p.read_text() for p in sorted((root / "steps" / "patterns").glob("*.txt"))]
block = "// <presets>\nconst PRESETS = [\n" + "".join(f"  {json.dumps(t)},\n" for t in texts) + "];\n// </presets>"
html = html_path.read_text()
html = re.sub(r"// <presets>.*?// </presets>", lambda m: block, html, flags=re.S)
html_path.write_text(html)
print(f"companion now has {len(texts)} starter beats")
