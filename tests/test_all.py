"""Runs every check_*.py script in this folder as its own process (they patch Tk and urllib, so they must not share one; they are named check_* so that unittest does not import them itself).
   python -m unittest discover -s tests -v        (GUI tests need a display: on Linux use xvfb-run)"""
import os, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))

def have_display():
    try:
        import tkinter
        r = tkinter.Tk(); r.destroy(); return True
    except Exception:
        return False

def run(script, *args):
    p = subprocess.run([sys.executable, os.path.join(HERE, script), *args], capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        raise AssertionError(f"{script} {' '.join(args)} failed ({p.returncode})\n--- stdout ---\n{p.stdout[-3000:]}\n--- stderr ---\n{p.stderr[-3000:]}")

class Logic(unittest.TestCase):
    def test_migrate(self): run("check_migrate.py")
    def test_region_and_prices(self): run("check_unit2.py")
    def test_storage_revert_backups(self): run("check_step3.py")
    def test_updates_log_portable(self): run("check_step4.py")

@unittest.skipUnless(have_display(), "needs Tkinter and a display (use xvfb-run)")
class Gui(unittest.TestCase):
    def test_gui_basic(self): run("check_gui.py")
    def test_gui_settings(self): run("check_gui2.py")
    def test_gui_menus(self): run("check_gui4.py")
    def test_gui_scenarios(self):
        for s in ("nostorage", "nons1", "corrupt", "discard", "backups", "revert", "wipe"):
            with self.subTest(s): run("check_gui3.py", s)

if __name__ == "__main__":
    unittest.main()
