import subprocess
import sys
from pathlib import Path

req = Path(__file__).resolve().parent / "requirements.txt"
print(f"Installing packages from {req}")
subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(req)])
print("Done. Now run run_app.py")
