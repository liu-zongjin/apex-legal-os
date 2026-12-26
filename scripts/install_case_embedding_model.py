#!/usr/bin/env python3
"""Explicit, hash-checked public model installation; never runs during a query."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.case_embeddings import install_model


def main():
    print('local model ready', install_model())


if __name__ == '__main__':
    main()
