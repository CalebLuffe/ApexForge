"""Start ApexForge WITH the automation add-on. ApexForge.py itself is not modified.
If the add-on fails to load, the client starts normally."""
import os, sys
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
try:                                   # same DPI setup as ApexForge.py
    import ctypes; ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception: pass
import ApexForge as AF
app = AF.ApexForge()
try:
    import apex_auto
    apex_auto.attach(app, os.path.join(here, "Default"))
except Exception as e:
    print("Automation add-on not loaded:", e)
app.mainloop()
