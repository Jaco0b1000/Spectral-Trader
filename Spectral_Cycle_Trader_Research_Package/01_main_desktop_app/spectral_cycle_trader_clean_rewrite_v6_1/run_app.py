import sys
from pathlib import Path

# Ensure imports come from this folder.
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import app
except ModuleNotFoundError as exc:
    print(f"Missing dependency: {exc}")
    print("Run: python setup_once.py")
    raise

app.App().mainloop()
