"""Write the made-up demo's API answers as JSON files for the public static demo (ADR-016).

Usage: uv run python scripts/export_demo.py web/dist-demo/demo      (`npm run build:demo` does this)
"""

import sys

from kaizen.demo import export_demo

if __name__ == "__main__":
    export_demo(sys.argv[1])
    print(f"wrote the demo's answers to {sys.argv[1]}")
