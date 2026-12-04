#!/usr/bin/env python3
"""Record or verify explicitly prepared adapter artifacts."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "storage"))
from adapter_artifacts import verify_adapter

if __name__ == "__main__":
    verify_adapter(ROOT, sys.argv[1:])
