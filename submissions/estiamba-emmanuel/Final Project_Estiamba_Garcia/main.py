#!/usr/bin/env python3
"""Golden Gate Bridge - structural analysis software (entry point).

    python main.py                 # GUI (PyQt6): structural 2D/3D view, click a member/node -> code-check report, exports
    python main.py --dim 2D        # start with the 2D model
    python main.py --nogui --out results     # headless: build, solve, code check and write every export to ./results
    python main.py --selftest      # run the validation suite (python -m gg_solver.benchmarks) and exit
    python main.py --guitest       # offscreen GUI smoke test (needs PyQt6): solve, views, reports + diagrams, load editor, units, exports
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("GG_DATA", os.path.join(ROOT, "data"))


def run_headless(args):
    from gg_solver.project import Project
    from gg_solver import export as X, codecheck as CC
    P = Project()
    P.new_bridge(args.dim)
    P.solve()
    P.run_checks(args.method)
    os.makedirs(args.out, exist_ok=True)
    o = lambda f: os.path.join(args.out, f)
    X.export_model_excel(P.model, o("model.xlsx"))
    X.export_results_excel(P, o("results.xlsx"))
    X.export_results_csv(P, o("csv"))
    X.export_dxf(P.model, o("model.dxf"))
    X.export_flat_file(P.model, o("model.flat"))
    X.export_drawing_set_pdf(P, o("drawing_set.pdf"))
    X.export_report_html(P, o("calculation_report.html"))
    X.export_report_pdf(P, o("calculation_report.pdf"))
    P.save_session(o("session.ggsession"))
    worst = max((c for c in P.checks.values() if c.supported), key=lambda c: c.unity)
    X.export_member_report_html(P, worst.member, o(f"member_{worst.member}_report.html"))
    print("\n".join(P.log_lines))
    print(f"exports written to {os.path.abspath(args.out)}")
    return 0


def run_gui(args):
    try:
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtGui import QSurfaceFormat
    except ImportError:
        print("PyQt6 is not installed.  Run:  pip install -r requirements.txt\n(or use  python main.py --nogui --out results  for the headless mode)")
        return 2
    from ui import diagnostics
    diagnostics.install()                                    # excepthook + faulthandler: nothing may close the window silently
    fmt = QSurfaceFormat()                                   # for the OpenGL architectural tab (fixed-function pipeline)
    fmt.setDepthBufferSize(24)
    fmt.setSamples(4)
    fmt.setVersion(2, 1)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CompatibilityProfile)
    QSurfaceFormat.setDefaultFormat(fmt)
    app = QApplication(sys.argv)
    from gg_solver.project import Project
    from ui.main_window import MainWindow
    P = Project()
    win = MainWindow(P, args.dim)
    win.show()
    return app.exec()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dim", choices=["2D", "3D"], default="3D")
    ap.add_argument("--nogui", action="store_true")
    ap.add_argument("--out", default="results")
    ap.add_argument("--method", choices=["LRFD", "ASD"], default="LRFD")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--guitest", action="store_true", help="offscreen GUI smoke test (needs PyQt6)")
    ap.add_argument("--version", action="store_true", help="print the version of THIS copy of the program and where it runs from")
    args = ap.parse_args()
    if args.version:
        from gg_solver import __version__
        print(f"Golden Gate Bridge solver {__version__}\nrunning from: {ROOT}")
        return 0
    if args.guitest:
        try:
            from ui import guitest
        except ImportError:
            print("PyQt6 is not installed.  Run:  pip install -r requirements.txt")
            return 2
        return guitest.run()
    if args.selftest:
        import runpy
        try:
            runpy.run_module("gg_solver.benchmarks", run_name="__main__")
        except SystemExit as e:
            return int(e.code or 0)
        return 0
    return run_headless(args) if args.nogui else run_gui(args)


if __name__ == "__main__":
    sys.exit(main())
