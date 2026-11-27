"""Headless smoke test of every Streamlit page in frontend/main.py (requires trained artefacts).

Each page runs in its own Python process (like a fresh browser session) so memory is released between pages.

    python tests/smoke_pages.py            # all pages
    python tests/smoke_pages.py page_x     # one page
"""
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = r'''
import sys
sys.path.insert(0, r"{root}")
from streamlit.testing.v1 import AppTest
at = AppTest.from_string("import sys\nsys.path.insert(0, r'{root}')\nfrom frontend import main as fe\nfe.{fn}()\n",
                         default_timeout=300)
at.run()
errs = [e.value for e in at.exception] + [e.body for e in at.error]
print(f"{{'ERR' if errs else 'OK '}} {fn}: {{len(at.get('plotly_chart'))}} charts, {{len(at.dataframe)}} tables, "
      f"{{len(at.metric)}} metrics")
for e in errs:
    print("     ", str(e)[:1500])
sys.exit(1 if errs else 0)
'''


def main() -> int:
    """Run each page function in a separate process and report OK / ERR."""
    tree = ast.parse((ROOT / "frontend" / "main.py").read_text(encoding="utf-8"))
    pages = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("page_")]
    if len(sys.argv) > 1:
        pages = [p for p in pages if p in sys.argv[1:]]
    failed = 0
    for fn in pages:
        r = subprocess.run([sys.executable, "-c", RUNNER.format(root=ROOT, fn=fn)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        lines = [l for l in r.stdout.splitlines() if l.startswith(("OK ", "ERR", "      "))]
        print("\n".join(lines) or f"ERR {fn}: crashed\n      {r.stderr.strip().splitlines()[-1:] }")
        failed += r.returncode != 0
    print(f"{len(pages) - failed}/{len(pages)} pages OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
