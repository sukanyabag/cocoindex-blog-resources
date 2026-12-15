"""Streamlit launcher. Run: streamlit run src/app.py   (the app itself lives in src/ui/)"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui.app import main  # noqa: E402

main()
