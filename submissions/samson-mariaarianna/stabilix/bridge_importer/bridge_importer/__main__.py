"""Command line: python -m bridge_importer <model_dir> --out <new_output_dir>"""
import argparse
import sys

from .importer import load_model, report_text, write_reports


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Geometry-only bridge model importer")
    p.add_argument("model_dir", help="folder containing nodes.csv and members.csv")
    p.add_argument("--out", help="output folder for validation_report.json/.txt "
                                 "(must not be inside the source folder)")
    args = p.parse_args(argv)
    model = load_model(args.model_dir)
    print(report_text(model), end="")
    if args.out:
        for path in write_reports(model, args.out):
            print(f"wrote {path}")
    return 0 if model.geometry_checks_passed else 1


if __name__ == "__main__":
    sys.exit(main())
