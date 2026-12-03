"""Thin wrapper around the validation suite (gg_solver/benchmarks.py).  Run from the project root:
    python -m pytest tests          (if pytest is installed)      or      python tests/test_validation.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("GG_DATA", os.path.join(ROOT, "data"))


def test_all_benchmarks_pass():
    from gg_solver import benchmarks
    rows = benchmarks.run_all(verbose=False)
    failed = [r for r in rows if not r["passed"]]
    assert not failed, f"{len(failed)} benchmark checks failed: " + "; ".join(f"{r['benchmark']}: {r['quantity']}" for r in failed[:5])


if __name__ == "__main__":
    test_all_benchmarks_pass()
    print("all validation benchmarks passed")
