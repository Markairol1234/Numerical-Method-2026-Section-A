"""Reproduce one STABILIX small-model benchmark from the command line.

Usage (from the repository root):
    python tools/reproduce_benchmark.py
    python tools/reproduce_benchmark.py --case "Cantilever beam" --scenario "Tip force" --multiplier 2

This calls the same benchmark code as the in-app "Independent Solver Validation"
panel (core/solver_benchmarks.py) with the same provisional tolerances. It solves
SMALL benchmark models only (beam, cantilever, portal frame). It never solves the
Sydney Harbour Bridge model and changes no project file.
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.solver_benchmarks import DEFAULTS, PROVISIONAL_RELATIVE, SCENARIOS, UNITS, run_benchmark  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", default="Simply supported beam", choices=list(SCENARIOS))
    parser.add_argument("--scenario", default=None, help="defaults to the first scenario of the case")
    parser.add_argument("--multiplier", type=float, default=1.0, help="load multiplier (the panel's 'Load multiplier')")
    args = parser.parse_args()
    scenario = args.scenario or SCENARIOS[args.case][0]
    if scenario not in SCENARIOS[args.case]:
        parser.error(f"scenario must be one of {SCENARIOS[args.case]}")
    tolerances = {key: (value, PROVISIONAL_RELATIVE) for key, value in DEFAULTS.items()}
    result = run_benchmark(args.case, scenario, tolerances, args.multiplier)
    print(f"STABILIX small-model benchmark: {args.case} / {scenario} (load multiplier {args.multiplier:g})")
    print("NOTE: small benchmark model only - not a Sydney Harbour Bridge result. Tolerances are provisional.\n")
    print(f"{'Quantity':<34}{'Unit':<6}{'Reference':>16}{'Solver':>16}{'|Error|':>12}{'Limit':>12}  Status")
    for row in result["rows"]:
        print(f"{row['name'][:33]:<34}{UNITS[row['category']]:<6}{row['reference']:>16.8g}{row['solver']:>16.8g}"
              f"{row['absolute_error']:>12.3e}{row['limit']:>12.3e}  {row['status']}")
    passed = sum(row["status"] == "PASS" for row in result["rows"])
    print(f"\n{result['status']}: {passed}/{len(result['rows'])} comparisons within the provisional limits.")
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
