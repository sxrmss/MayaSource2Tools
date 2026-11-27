#!/usr/bin/env python
"""Deadlock in-game test harness (model-swap mod verification).

  python tools\\ingame_test.py --vpk none --out research\\ingame --label vanilla
  python tools\\ingame_test.py --vpk path\\to\\pakXX_dir.vpk --out research\\ingame --label mymod

Flow: (optional) install VPK as game\\citadel\\addons\\pak03_dir.vpk -> write cfg/dlmaya_test.cfg ->
launch via Steam (-applaunch 1422450 ...) -> load map dl_midtown -> dismiss popups ->
`selecthero hero_necro` via the in-game console (SendInput) -> camera shots -> grab
console.log -> quit/kill -> ALWAYS remove the VPK + cfg (finally block).

Screenshots are taken with a screen grab of the game client area (the game must be
foreground / unobscured; the harness forces it to the front).  The game window must
not be covered by anything while shots are taken: don't touch the PC for ~2 minutes.
"""
import argparse, ctypes, os, re, shutil, subprocess, sys, time

ctypes.windll.shcore.SetProcessDpiAwareness(2)
import win32api, win32con, win32gui, win32process
from PIL import ImageGrab

STEAM = r"C:\Program Files (x86)\Steam\steam.exe"
GAME = r"C:\Program Files (x86)\Steam\steamapps\common\Deadlock\game"
CITADEL = os.path.join(GAME, "citadel")
ADDONS = os.path.join(CITADEL, "addons")
CFGDIR = os.path.join(CITADEL, "cfg")
CFG = os.path.join(CFGDIR, "dlmaya_test.cfg")
LOG = os.path.join(CITADEL, "console.log")
APPID = "1422450"
INSTALL_NAME = "pak03_dir.vpk"

# ---------------------------------------------------------------- input
user32 = ctypes.windll.user32
KEYEVENTF_SCANCODE, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x8, 0x2, 0x4


class KI(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class MI(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class U(ctypes.Union):
    _fields_ = [("ki", KI), ("mi", MI)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", U)]


def _send_key(scan, up=False):
    i = INPUT(1, U(ki=KI(0, scan, KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0), 0, None)))
    user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(i))


SC = {";": 0x27, "`": 0x29, "enter": 0x1C, "esc": 0x01, " ": 0x39, "-": 0x0C, ".": 0x34, "_": 0x0C, "0": 0x0B,
      "f5": 0x3F, "f6": 0x40, "f7": 0x41, "f8": 0x42}
for n, c in enumerate("1234567890"):
    SC[c] = 0x02 + n if c != "0" else 0x0B
for c, s in zip("qwertyuiop", range(0x10, 0x1A)): SC[c] = s
for c, s in zip("asdfghjkl", range(0x1E, 0x27)): SC[c] = s
for c, s in zip("zxcvbnm", range(0x2C, 0x33)): SC[c] = s


def press(name, hold=0.04, shift=False):
    s = SC[name]
    if shift: _send_key(0x2A)
    _send_key(s); time.sleep(hold); _send_key(s, True)
    if shift: _send_key(0x2A, True)
    time.sleep(0.04)


def type_text(t):
    for ch in t:
        if ch == "_":
            press("-", shift=True)
        elif ch.isupper():
            press(ch.lower(), shift=True)
        else:
            press(ch)


def click(x, y):
    user32.SetCursorPos(int(x), int(y)); time.sleep(0.1)
    user32.mouse_event(2, 0, 0, 0, 0); time.sleep(0.08); user32.mouse_event(4, 0, 0, 0, 0)


# ---------------------------------------------------------------- window
def game_hwnd():
    out = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) == "Deadlock":
            _, pid = win32process.GetWindowThreadProcessId(h)
            out.append(h)
    win32gui.EnumWindows(cb, None)
    return out[0] if out else None


def focus(h):
    if win32gui.IsIconic(h): win32gui.ShowWindow(h, win32con.SW_RESTORE)
    try:
        fg = win32gui.GetForegroundWindow()
        t1 = win32process.GetWindowThreadProcessId(fg)[0]; t2 = win32api.GetCurrentThreadId()
        user32.AttachThreadInput(t2, t1, True)
        win32gui.BringWindowToTop(h); win32gui.SetForegroundWindow(h)
        user32.AttachThreadInput(t2, t1, False)
    except Exception:
        pass
    time.sleep(0.4)
    return win32gui.GetForegroundWindow() == h


def client_rect(h):
    l, t = win32gui.ClientToScreen(h, (0, 0)); _, _, w, hh = win32gui.GetClientRect(h)
    return l, t, l + w, t + hh


def shot(h, path):
    focus(h); time.sleep(0.3)
    ImageGrab.grab(client_rect(h), all_screens=True).convert("RGB").save(path)
    print("  shot ->", path)


def console(h, cmd, wait=0.6):
    """Open console (`), type a command, Enter, close console (`)."""
    focus(h)
    press("f7"); time.sleep(0.5)
    type_text(cmd); time.sleep(0.15); press("enter"); time.sleep(0.3)
    press("f7"); time.sleep(wait)


def log_text():
    try:
        with open(LOG, "r", encoding="utf-8", errors="replace") as f: return f.read()
    except OSError:
        return ""


def wait_for(pred, timeout, what):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = pred()
        if r: return r
        time.sleep(1)
    print(f"  !! timeout waiting for {what}")
    return None


def kill_game():
    subprocess.run(["taskkill", "/F", "/IM", "deadlock.exe"], capture_output=True)
    time.sleep(2)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vpk", default="none", help="VPK to install as pak03_dir.vpk, or 'none'")
    ap.add_argument("--out", default=r"research\ingame")
    ap.add_argument("--label", default="vanilla")
    ap.add_argument("--map", default="dl_midtown")
    ap.add_argument("--hero", default="hero_necro")
    ap.add_argument("--timeout", type=int, default=170, help="overall seconds budget")
    ap.add_argument("--probe", action="store_true", help="experiment mode: stay open after setup (debug)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    installed = None
    t_start = time.time()
    rc = 0
    try:
        kill_game()
        if a.vpk.lower() != "none":
            installed = os.path.join(ADDONS, INSTALL_NAME)
            if os.path.exists(installed):
                sys.exit(f"{installed} already exists; refusing to overwrite")
            shutil.copy2(a.vpk, installed); print("installed", installed)
        with open(CFG, "w") as f:
            f.write("sv_cheats 1\ncitadel_coop_sandbox 1\ncitadel_allow_duplicate_heroes 1\n"
                    "sv_matchmaking_enabled 0\ncitadel_hero_testing_enabled 1\n")
        try: os.remove(LOG)
        except OSError: pass
        args = (f"-applaunch {APPID} -novid -console -windowed -w 1600 -h 900 -condebug "
                f"+exec dlmaya_test +map {a.map}")
        print("launch: steam.exe", args)
        subprocess.Popen([STEAM] + args.split())
        h = wait_for(game_hwnd, 90, "game window")
        if not h: raise RuntimeError("no game window")
        ok = wait_for(lambda: "GameInProgress" in log_text() and "Created physics" in log_text(), 90, "map load")
        if not ok: raise RuntimeError("map did not load (crash?)")
        time.sleep(6)
        print("map loaded; focus:", focus(h), "client", client_rect(h))
        do_session(a, h)
    except Exception as e:
        print("ERROR:", e); rc = 1
    finally:
        try:
            if not a.probe: kill_game()
        finally:
            if installed and os.path.exists(installed):
                os.remove(installed); print("removed", installed)
            if os.path.exists(CFG):
                os.remove(CFG); print("removed", CFG)
            try:
                shutil.copy2(LOG, os.path.join(a.out, f"{a.label}_console.log"))
            except OSError: pass
            for f in os.listdir(os.path.join(GAME, "bin", "win64")):
                if f.endswith(".mdmp") and os.path.getmtime(os.path.join(GAME, "bin", "win64", f)) > t_start:
                    shutil.copy2(os.path.join(GAME, "bin", "win64", f), a.out)
        print("elapsed %.0fs" % (time.time() - t_start))
    sys.exit(rc)


def dismiss_popup(h):
    l, t, rr, b = client_rect(h); w, hh = rr - l, b - t
    focus(h)
    click(l + .4525 * w, t + .584 * hh); time.sleep(.5)
    click(l + .4996 * w, t + .547 * hh); time.sleep(1.5)


SHOTS = [  # name, x_offset(-=further behind), y_offset(lateral), yaw
    ("back",        -200,    0,   0),
    ("back_left",   -140,   90,   0),
    ("back_right",  -140,  -90,   0),
    ("side_left",     -20,  110,   0),
    ("side_right",    -20, -110,   0),
    ("close_back",   -90,    0,   0),
]
ERR_RE = re.compile(r"necro|vmdl|vmat|vmesh|vnmskel|skeleton|material|shader|Failed loading|ERROR_|Warning|crash", re.I)


def do_session(a, h):
    p = lambda n: os.path.join(a.out, f"{a.label}_{n}.png")
    dismiss_popup(h)
    console(h, f"selecthero {a.hero}", wait=1)
    wait_for(lambda: f"Loaded hero" in log_text() and "respawned" in log_text().split("Loaded hero")[-1], 20, "hero load")
    time.sleep(5)  # let the model + camera poses settle
    console(h, "citadel_camera_overrides_enabled 1")
    for name, x, y, yaw in SHOTS:
        console(h, f"citadel_camera_override_x_offset {x}; citadel_camera_override_y_offset {y}; setang 0 {yaw} 0", wait=1.5)
        shot(h, p(name))
    # summary of suspicious console lines
    txt = log_text()
    hits = [l for l in txt.splitlines() if ERR_RE.search(l) and "IsTargetNecro" not in l and "ui_hero" not in l]
    with open(os.path.join(a.out, f"{a.label}_errors.txt"), "w", encoding="utf-8") as f:
        f.write(chr(10).join(hits))
    print(f"  {len(hits)} suspicious console lines -> {a.label}_errors.txt")


if __name__ == "__main__":
    main()
