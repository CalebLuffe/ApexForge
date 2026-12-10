"""Start ApexForge with automation AND tabs (one window, one tab per character).
ApexForgeSingle.py is the old one-session window. If the tabbed window fails to start, this falls back to it."""
import os, sys, traceback
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
try:
    import apex_tabs
    apex_tabs.main()
except Exception:
    traceback.print_exc()
    print("\nTabbed window failed to start - falling back to the single window (ApexForgeSingle.py).")
    import runpy; runpy.run_path(os.path.join(here, "ApexForgeSingle.py"), run_name="__main__")
