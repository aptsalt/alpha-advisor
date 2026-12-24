import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("ALPHA_PROVIDER", "mock")
os.environ.setdefault("ALPHA_AUDIT_PATH", os.path.join(tempfile.mkdtemp(), "audit.jsonl"))
