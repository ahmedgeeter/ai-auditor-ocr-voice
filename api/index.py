import sys
from pathlib import Path

# Add api and backend directories to sys.path so app modules are discoverable on Vercel
current_dir = Path(__file__).resolve().parent
backend_dir = current_dir.parent / "backend"

for p in [str(current_dir), str(backend_dir)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from app.main import app
