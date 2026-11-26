import os
import sys
from pathlib import Path

# A public, test-only key keeps lifespan tests independent of a developer's .env.
os.environ.setdefault("JWT_SECRET_KEY", "unit-tests-only-key-do-not-use-in-production")

# Make `app` importable when pytest is run from backend/ without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
