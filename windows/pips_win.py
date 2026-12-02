"""Pips (Windows): remap F-keys and mouse buttons to simple actions."""
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.request
import tkinter as tk
from ctypes import wintypes
from tkinter import filedialog, messagebox, ttk

try:  # render sharp on high-DPI screens instead of being bitmap-scaled by Windows
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
except (AttributeError, OSError):
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

APP = "Pips"
VERSION = "1.10.5"
REPO = "DanielCohen002/pips"
APPDATA = os.environ.get("APPDATA", os.path.expanduser("~"))
CONFIG = os.path.join(APPDATA, APP, "config.json")
WM_HOTKEY, WM_APP, WM_QUIT = 0x0312, 0x8000, 0x0012
WM_RUN = WM_APP + 1  # run an action requested by the mouse hook
WH_MOUSE_LL, WH_KEYBOARD_LL = 14, 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105
LLKHF_INJECTED = 0x10
WM_MBUTTONDOWN, WM_MBUTTONUP, WM_XBUTTONDOWN, WM_XBUTTONUP = 0x0207, 0x0208, 0x020B, 0x020C
WM_MOUSEHWHEEL = 0x020E  # sideways scroll: the left / right tilt of a wheel
LLMHF_INJECTED = 0x01
KEYUP = 0x0002

THEMES = {
    "Graphite Lime": dict(bg="#16181d", rail="#101216", chip="#20232b", line="#2e323d", fg="#eceff4", dim="#838b9a",
                          acc="#b6f23a", accfg="#111111", dot_off="#2b2f39", dark=True),
    "Sapphire": dict(bg="#12161f", rail="#0c0f16", chip="#1b212e", line="#28314a", fg="#e9eefb", dim="#7f8bab",
                     acc="#4285f4", accfg="#ffffff", dot_off="#242c40", dark=True),
    "Pip Rainbow": dict(bg="#14161f", rail="#0e0f15", chip="#232638", line="#33385a", fg="#ecedf8", dim="#8a90b4",
                        acc="#ecedf8", accfg="#14161f", dot_off="#2a2e46", dark=True, rainbow=True),
    "Light": dict(bg="#f3f4f7", rail="#e6e8ee", chip="#ffffff", line="#d5d8e2", fg="#1a1d27", dim="#6f7588",
                  acc="#2f6bff", accfg="#ffffff", dot_off="#d3d6e0", dark=False),
}
DEFAULT_THEME = "Graphite Lime"
T = THEMES[DEFAULT_THEME]  # the active theme; App.apply_theme swaps it
PIP_YELLOW, PIP_RED, PIP_BLUE, PIP_GREEN = "#f7c843", "#f05460", "#4285f4", "#4cc978"  # the logo's pips
NONE = "None (leave as is)"
# Media keys are sent as virtual key presses. Mic actions use the Core Audio API (pycaw).
VK = {
    "Play / Pause": 0xB3, "Next track": 0xB0, "Previous track": 0xB1, "Stop": 0xB2,
    "Mute / unmute speakers": 0xAD, "Volume down": 0xAE, "Volume up": 0xAF,
    "Browser back": 0xA6, "Browser forward": 0xA7, "Backspace": 0x08,
}
COMBO = {"Copy": (0x11, 0x43), "Paste": (0x11, 0x56), "Undo": (0x11, 0x5A),
         "Clipboard history": (0x5B, 0x56)}  # Ctrl+C / Ctrl+V / Ctrl+Z / Win+V
MIC = ["Mute / unmute mic", "Mic volume up", "Mic volume down"]
CLICKS = ["Middle click", "Double click"]
POWER = ["Sleep", "Hibernate"]
DISABLE = "Disable this button"
CUSTOM = "Custom key combo"
OPEN_APP = "Open application..."


def pip_color(action):
    """Pip Rainbow theme: the colour a row lights up in, by kind of action."""
    if action in ("Play / Pause", "Next track", "Previous track", "Stop"):
        return PIP_YELLOW
    if action in MIC:
        return PIP_RED
    if action in ("Mute / unmute speakers", "Volume down", "Volume up"):
        return PIP_BLUE
    if action in COMBO:
        return PIP_GREEN
    return T["acc"]


ACTIONS = [NONE] + list(VK) + MIC + list(COMBO) + CLICKS + POWER + [CUSTOM, OPEN_APP, DISABLE]
MODS = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "windows": 0x5B, "super": 0x5B}
NAMED = {"enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20, "delete": 0x2E,
         "del": 0x2E, "backspace": 0x08, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "insert": 0x2D,
         "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "numlock": 0x90}
NAMED.update({f"num{i}": 0x60 + i for i in range(10)})  # numpad digits (NumLock on)
NAMED.update({"nummul": 0x6A, "numadd": 0x6B, "numsub": 0x6D, "numdot": 0x6E, "numdiv": 0x6F})  # numpad * + - . /
HELP = ("Custom key combo: click the box, then press the keys you want, one or several together (like Ctrl+Shift+T, Alt+Left or F5+F6).\n"
        "It records modifiers (ctrl, alt, shift, win) plus a letter, number, F1-F24, numpad keys (num0-num9, numadd...), enter, esc, tab, space,\n"
        "delete, backspace, home, end, page up/down or an arrow key.")


def parse_combo(text):
    """'ctrl+shift+t' -> list of virtual key codes (modifiers first). Raises ValueError if unclear."""
    parts = [p for p in text.lower().replace(" ", "").split("+") if p]
    if not parts:
        raise ValueError("type a combo like ctrl+shift+t")
    codes = []
    for p in parts:
        if p in MODS:
            codes.append(MODS[p])
        elif p in NAMED:
            codes.append(NAMED[p])
        elif len(p) in (2, 3) and p[0] == "f" and p[1:].isdigit() and 1 <= int(p[1:]) <= 24:
            codes.append(0x6F + int(p[1:]))
        elif len(p) == 1 and p.isalnum() and p.isascii():
            codes.append(ord(p.upper()))
        else:
            raise ValueError(f"unknown key '{p}'")
    if all(c in MODS.values() for c in codes):
        raise ValueError("add a normal key, like ctrl+c")
    return sorted(codes, key=lambda c: c not in MODS.values())

VK_NAME = {v: k for k, v in NAMED.items() if k not in ("return", "escape", "del")}  # key code -> name, for recording


def record_name(keycode):
    """Windows key code from a Tk key event -> name used in combos, or None for keys we can't use."""
    if 0x41 <= keycode <= 0x5A or 0x30 <= keycode <= 0x39:
        return chr(keycode).lower()
    if 0x70 <= keycode <= 0x87:
        return f"f{keycode - 0x6F}"
    return VK_NAME.get(keycode)


KEYS = {f"F{i}": 0x6F + i for i in range(1, 13)}  # the dropdown: F1-F12 plus these; any other key is recorded via "Custom key..."
KEYS.update({"PageUp": 0x21, "PageDown": 0x22, "Home": 0x24})
LEGACY_KEYS = {"Backspace": 0x08, "LeftAlt": 0xA4, "RightAlt": 0xA5}  # no longer listed, but old configs may use them
MOUSE = {"Middle button": "middle", "Back button": 1, "Forward button": 2,  # X1 = back, X2 = forward
         "Wheel tilt left": "tilt-left", "Wheel tilt right": "tilt-right"}
# Xbox / XInput controller buttons -> wButtons bit mask. Home (the Guide button) is only exposed by the
# undocumented XInputGetStateEx (ordinal 100), so that is what the poller below calls.
PAD = {"Home (Xbox button)": 0x0400, "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000,
       "Left bumper": 0x0100, "Right bumper": 0x0200, "View (Back)": 0x0020, "Menu (Start)": 0x0010,
       "Left stick click": 0x0040, "Right stick click": 0x0080,
       "D-pad up": 0x0001, "D-pad down": 0x0002, "D-pad left": 0x0004, "D-pad right": 0x0008}
KEY_SLOTS = 8  # keyboard slots; each takes a key from the dropdown or one recorded by pressing it


def key_vk(name):
    """Key name from the config ('F5', 'PageUp', or a recorded 'a' / 'f9' / 'home') -> virtual key code, or None."""
    if name in KEYS or name in LEGACY_KEYS:
        return KEYS.get(name) or LEGACY_KEYS[name]
    try:
        return parse_combo(name)[0] if name and "+" not in name else None
    except ValueError:
        return None
NORM = {0xA0: 0x10, 0xA1: 0x10, 0xA2: 0x11, 0xA3: 0x11, 0xA4: 0x12, 0xA5: 0x12, 0x5C: 0x5B}  # left/right -> generic modifier
MODSET = {0x10, 0x11, 0x12, 0x5B}


def key_id(name):
    """What identifies a trigger: a key code for a single key, or a frozenset of key codes for a combo. None if unusable."""
    if name and "+" in name:
        try:
            return frozenset(parse_combo(name))
        except ValueError:
            return None
    return key_vk(name)


MOUSE_NAME = {v: k for k, v in MOUSE.items()}
PAD_ACTIONS = [a for a in ACTIONS if a != DISABLE]  # a controller press can't be swallowed, only added to
PAD_NAME = {v: k for k, v in PAD.items()}
PLAYNITE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Playnite", "Playnite.FullscreenApp.exe")
DEFAULTS = {
    "keys": [{"key": "", "action": "None (leave as is)"} for _ in range(KEY_SLOTS)],
    "mouse": {name: NONE for name in MOUSE},
    "controller": {name: NONE for name in PAD},
    "connect_open": True,
    "connect_app": PLAYNITE if os.path.exists(PLAYNITE) else "",
    "autostart": True,
    "theme": DEFAULT_THEME,
}


def load():
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(CONFIG) as f:
            data = json.load(f)
        if isinstance(data, list) and len(data) == 4:  # config from the first version
            cfg["keys"][:len(data)] = data
        elif isinstance(data, dict):
            if isinstance(data.get("keys"), list) and 0 < len(data["keys"]) <= KEY_SLOTS:  # older configs had 4 slots
                cfg["keys"][:len(data["keys"])] = data["keys"]
            cfg["mouse"].update({k: v for k, v in data.get("mouse", {}).items() if k in MOUSE})
            cfg["controller"].update({k: v for k, v in data.get("controller", {}).items() if k in PAD})
            if isinstance(data.get("connect_open"), bool):
                cfg["connect_open"] = data["connect_open"]
            elif isinstance(data.get("playnite"), bool):  # setting from before the app was choosable
                cfg["connect_open"] = data["playnite"]
            if isinstance(data.get("connect_app"), str):
                cfg["connect_app"] = data["connect_app"]
            if isinstance(data.get("autostart"), bool):
                cfg["autostart"] = data["autostart"]
            if data.get("theme") in THEMES:
                cfg["theme"] = data["theme"]
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + ".tmp"  # write then swap, so a shutdown mid-write can't corrupt the settings
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, CONFIG)


def press(*vks):
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, KEYUP, 0)


def click(down, up, times=1):
    for _ in range(times):
        user32.mouse_event(down, 0, 0, 0, 0)
        user32.mouse_event(up, 0, 0, 0, 0)


def power(action):
    """Sleep or hibernate. Returns an error message, or "" on success."""
    if action == "Sleep":
        # Run off the hook thread: the call can block until the PC wakes up again.
        threading.Thread(target=ctypes.windll.powrprof.SetSuspendState, args=(0, 0, 0), daemon=True).start()
        return ""
    r = subprocess.run(["shutdown", "/h"], capture_output=True, text=True,
                       creationflags=0x08000000)  # CREATE_NO_WINDOW
    if r.returncode:
        return "Hibernate failed (turn it on with: powercfg /hibernate on)."
    return ""


def mic_volume():
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    dev = AudioUtilities.GetMicrophone()
    if hasattr(dev, "EndpointVolume"):  # newer pycaw
        return dev.EndpointVolume
    iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return ctypes.cast(iface, ctypes.POINTER(IAudioEndpointVolume))


def do_action(action):
    if action in VK:
        press(VK[action])
    elif action in COMBO:
        press(*COMBO[action])
    elif action.startswith("Custom:"):
        press(*parse_combo(action[7:]))
    elif action.startswith("App:"):
        open_app(action[4:].strip())
    elif action == "Middle click":
        click(0x20, 0x40)
    elif action == "Double click":
        click(0x02, 0x04, 2)
    elif action in POWER:
        err = power(action)
        if err:
            raise RuntimeError(err)
    elif action in MIC:
        vol = mic_volume()
        if action == "Mute / unmute mic":
            vol.SetMute(not vol.GetMute(), None)
        else:
            step = 0.05 if action == "Mic volume up" else -0.05
            level = min(1.0, max(0.0, vol.GetMasterVolumeLevelScalar() + step))
            vol.SetMasterVolumeLevelScalar(level, None)


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("packet", wintypes.DWORD), ("buttons", wintypes.WORD), ("lt", ctypes.c_ubyte), ("rt", ctypes.c_ubyte),
                ("lx", ctypes.c_short), ("ly", ctypes.c_short), ("rx", ctypes.c_short), ("ry", ctypes.c_short)]


def load_xinput():
    """Return a function(slot, state) -> error code. Prefers the hidden call that reports the Home button."""
    for name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
        try:
            dll = ctypes.WinDLL(name)
        except OSError:
            continue
        try:
            return dll[100]  # XInputGetStateEx
        except (AttributeError, OSError):
            return dll.XInputGetState  # works, but Home is not reported
    return None


def app_running(path):
    """True if a program with this exe name is running (Playnite's two windows count as one app)."""
    name = os.path.basename(path).lower()
    if not name.endswith(".exe"):
        return False  # a shortcut or script: can't tell, so just launch it
    names = {name}
    if name.startswith("playnite."):
        names |= {"playnite.fullscreenapp.exe", "playnite.desktopapp.exe"}
    r = subprocess.run(["tasklist", "/NH"], capture_output=True, text=True, creationflags=0x08000000)
    out = r.stdout.lower()
    return any(n in out for n in names)


def open_app(path):
    if not os.path.exists(path):
        raise RuntimeError(f"can't find {path}")
    os.startfile(path, cwd=os.path.dirname(path) or None)  # also works for shortcuts (.lnk) and other files


class PadThread(threading.Thread):
    """Polls up to four Xbox controllers: queues mapped actions on button presses, opens the chosen app on connect."""

    def __init__(self, hk):
        super().__init__(daemon=True)
        self.hk = hk
        self.last = {}

    def connect_wanted(self):
        cfg = self.hk.cfg
        return bool(cfg.get("connect_open") and cfg.get("connect_app", "").strip())

    def run(self):
        get = load_xinput()
        if not get:
            return
        state = XINPUT_STATE()
        slots = {}  # slot -> next time to look again (empty slots are slow to query)
        seen = set()  # slots with a controller; ones already plugged in at startup don't open the app
        first = True
        while True:
            pad_map = self.hk.pad_map
            if not pad_map and not self.connect_wanted():
                self.last.clear()
                time.sleep(0.3)
                continue
            now = time.monotonic()
            for slot in range(4):
                if slots.get(slot, 0) > now:
                    continue
                if get(slot, ctypes.byref(state)) != 0:  # not connected
                    slots[slot] = now + 1.0
                    self.last.pop(slot, None)
                    seen.discard(slot)
                    continue
                if slot not in seen:
                    seen.add(slot)
                    if not first and self.connect_wanted():
                        path = self.hk.cfg["connect_app"].strip().strip('"')
                        try:
                            if not app_running(path):
                                open_app(path)
                        except (OSError, RuntimeError):
                            pass
                down = state.buttons & ~self.last.get(slot, state.buttons)  # first poll never fires
                self.last[slot] = state.buttons
                for mask, action in pad_map.items():
                    if down & mask:
                        self.hk.flashes.put(("pad", PAD_NAME[mask]))
                        self.hk.pending.append(action)
                        user32.PostThreadMessageW(self.hk.tid, WM_RUN, 0, 0)
            first = False
            time.sleep(0.01)


class InputThread(threading.Thread):
    """Owns the global hotkeys and the mouse hook (both need a message loop on one thread)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.cfg = load()
        self.result = ""
        self.ready = threading.Event()
        self.tid = None
        self.pending = []
        self.mouse_map = {}  # "middle" / 1 / 2 -> action
        self.pad_map = {}  # button mask -> action
        self.key_map = {}  # vk -> action, for keys Windows won't let RegisterHotKey have (F12)
        self.held = set()
        self.down = set()  # keys currently held, for trigger combos
        self.combo_map = {}  # frozenset of key codes -> action
        self.flashes = queue.Queue()  # (group, name) of every input that fired, for the window to flash
        self._proc = HOOKPROC(self._mouse_proc)  # keep a reference so it isn't garbage collected
        self._kproc = HOOKPROC(self._key_proc)

    def _key_proc(self, code, wparam, lparam):
        if code >= 0 and (self.key_map or self.combo_map) and wparam in (WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP):
            info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            vk = info.vkCode
            if not info.flags & LLKHF_INJECTED:
                if wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    action, ident = self.key_map.get(vk), vk
                    if self.combo_map:
                        self.down = {k for k in self.down if user32.GetAsyncKeyState(k) & 0x8000}  # drop stuck keys
                        self.down.add(vk)
                        if action is None and NORM.get(vk, vk) not in MODSET:
                            ident = frozenset(NORM.get(k, k) for k in self.down)
                            action = self.combo_map.get(ident)
                    if action:
                        if vk not in self.held:  # fire once, not on auto-repeat
                            self.held.add(vk)
                            self.flashes.put(("key", ident))
                            self.pending.append(action)
                            user32.PostThreadMessageW(self.tid, WM_RUN, 0, 0)
                        return 1  # swallow the key so the foreground app (e.g. browser dev tools) never sees it
                else:
                    self.down.discard(vk)
                    if vk in self.held:
                        self.held.discard(vk)
                        return 1
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _mouse_proc(self, code, wparam, lparam):
        if code >= 0 and wparam == WM_MOUSEHWHEEL:
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if not info.flags & LLMHF_INJECTED:
                delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value  # > 0 = tilted right
                which = "tilt-right" if delta > 0 else "tilt-left"
                self.flashes.put(("mouse", MOUSE_NAME[which]))
                action = self.mouse_map.get(which)
                if action:
                    if action != DISABLE:
                        self.pending.append(action)
                        user32.PostThreadMessageW(self.tid, WM_RUN, 0, 0)
                    return 1  # swallow the sideways scroll
        elif code >= 0 and wparam in (WM_MBUTTONDOWN, WM_MBUTTONUP, WM_XBUTTONDOWN, WM_XBUTTONUP):
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if not info.flags & LLMHF_INJECTED:  # ignore clicks we send ourselves
                if wparam in (WM_MBUTTONDOWN, WM_MBUTTONUP):
                    button = "middle"
                else:
                    button = (info.mouseData >> 16) & 0xFFFF
                action = self.mouse_map.get(button)
                if wparam in (WM_MBUTTONDOWN, WM_XBUTTONDOWN) and button in MOUSE_NAME:
                    self.flashes.put(("mouse", MOUSE_NAME[button]))
                if action:
                    if wparam in (WM_MBUTTONDOWN, WM_XBUTTONDOWN) and action != DISABLE:
                        self.pending.append(action)
                        user32.PostThreadMessageW(self.tid, WM_RUN, 0, 0)
                    return 1  # swallow the original button press and release
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        try:
            import comtypes
            comtypes.CoInitialize()
        except ImportError:
            pass
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # create the message queue
        hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
        khook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kproc, kernel32.GetModuleHandleW(None), 0)
        self.ready.set()
        PadThread(self).start()
        active = {}
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_APP:
                for hid in active:
                    user32.UnregisterHotKey(None, hid)
                active, failed, self.key_map, self.combo_map = {}, [], {}, {}
                for i, row in enumerate(self.cfg["keys"]):
                    vk = key_vk(row["key"])
                    ident = key_id(row["key"])
                    if row["action"] == NONE or ident is None:
                        continue
                    if isinstance(ident, frozenset):
                        if khook:
                            self.combo_map[ident] = row["action"]
                        else:
                            failed.append(row["key"])
                        continue
                    if user32.RegisterHotKey(None, i + 1, 0, vk):
                        active[i + 1] = row["action"]
                    elif khook:  # Windows reserves F12 for debuggers, so hook the key instead
                        self.key_map[vk] = row["action"]
                    else:
                        failed.append(row["key"])
                self.mouse_map = {MOUSE[n]: a for n, a in self.cfg["mouse"].items() if a != NONE}
                self.result = ("In use by another program: " + ", ".join(failed)) if failed else "Applied."
                self.pad_map = {PAD[n]: a for n, a in self.cfg.get("controller", {}).items() if n in PAD and a != NONE}
                if not hook and self.mouse_map:
                    self.result = "Could not hook the mouse."
            elif msg.message in (WM_HOTKEY, WM_RUN):
                if msg.message == WM_HOTKEY and 0 < msg.wParam <= len(self.cfg["keys"]):
                    self.flashes.put(("key", key_id(self.cfg["keys"][msg.wParam - 1]["key"])))
                action = active.get(msg.wParam) if msg.message == WM_HOTKEY else (self.pending.pop(0) if self.pending else None)
                try:
                    if action:
                        do_action(action)
                except Exception as e:  # noqa: BLE001
                    self.result = f"Action failed: {e}"
        for h in (hook, khook):
            if h:
                user32.UnhookWindowsHookEx(h)

    def set_cfg(self, cfg):
        self.ready.wait()
        self.cfg = cfg
        user32.PostThreadMessageW(self.tid, WM_APP, 0, 0)


def _version(tag):
    return tuple(int(x) for x in tag.lstrip("v").split(".") if x.isdigit())


def check_update():
    """Return (tag, download_url) if a newer release exists, else None."""
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"User-Agent": APP})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.load(r)
    if _version(data["tag_name"]) <= _version(VERSION):
        return None
    for a in data.get("assets", []):
        if a["name"] == "Pips.exe":
            return data["tag_name"], a["browser_download_url"]
    return None


def install_update(url):
    """Download the new exe, swap it in (a running exe can be renamed but not overwritten) and relaunch."""
    exe = sys.executable
    new, old = exe + ".new", exe + ".old"
    urllib.request.urlretrieve(url, new)
    if os.path.exists(old):
        os.remove(old)
    os.replace(exe, old)
    os.replace(new, exe)
    subprocess.Popen([exe, "--after-update"], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


def set_autostart(on):
    import winreg
    exe = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{sys.executable}" "{os.path.abspath(__file__)}"'
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, exe + " --minimized")
        else:
            try:
                winreg.DeleteValue(k, APP)
            except FileNotFoundError:
                pass


def autostart_enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
            winreg.QueryValueEx(k, APP)
            return True
    except OSError:
        return False


def single_instance():
    """Return False if another copy is already running (and bring its window forward)."""
    wait = 5 if "--after-update" in sys.argv else 0  # the old copy is still shutting down
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for _ in range(wait * 10 + 1):
        k32.CreateMutexW(None, False, "Local\\PipsSingleInstance")
        if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            return True
        if wait:
            import time
            time.sleep(0.1)
    hwnd = user32.FindWindowW(None, "Pips")
    if hwnd:
        user32.ShowWindow(hwnd, 5)
        user32.SetForegroundWindow(hwnd)
    return False


_typed = {"text": "", "at": 0.0}


class _ListboxProxy:
    """Minimal stand-in for a Tk-created listbox that Python has no widget object for."""

    def __init__(self, path, call):
        self.path, self.call = path, call

    def selection_clear(self, a, b):
        self.call(self.path, "selection", "clear", a, b)

    def selection_set(self, i):
        self.call(self.path, "selection", "set", i)

    def activate(self, i):
        self.call(self.path, "activate", i)

    def see(self, i):
        self.call(self.path, "see", i)


def type_ahead(event):
    """Typing in a dropdown (closed or open) jumps to the matching entry; repeating a letter cycles."""
    ch = event.char
    if not ch or not ch.isprintable() or event.state & 0x4:  # ignore control keys and Ctrl+key
        return None
    w = event.widget
    # The open dropdown list is created by Tk itself, so Python hands back its path name as a string.
    popup = isinstance(w, tk.Listbox) or (isinstance(w, str) and tk._default_root.tk.call("winfo", "class", w) == "Listbox")
    if popup:
        if isinstance(w, str):
            call = tk._default_root.tk.call
            values = [str(v) for v in call(w, "get", 0, "end")]
            sel = call(w, "curselection")
            cur = int(sel[0]) if sel else int(call(w, "index", "active"))
            w = _ListboxProxy(w, call)
        else:
            values = w.get(0, "end")
            cur = (w.curselection() or (w.index("active"),))[0]
    elif isinstance(w, ttk.Combobox):
        values = list(w.cget("values"))
        cur = w.current()
    else:
        return None
    now = time.monotonic()
    text = (_typed["text"] if now - _typed["at"] < 0.8 else "") + ch.lower()
    _typed.update(text=text, at=now)
    cycling = len(set(text)) == 1
    prefix = text[0] if cycling else text
    start = cur + 1 if cycling or cur < 0 else cur
    n = len(values)
    for off in range(n):
        i = (start + off) % n
        if values[i].lower().startswith(prefix):
            if popup:
                w.selection_clear(0, "end")
                w.selection_set(i)
                w.activate(i)
                w.see(i)
            else:
                w.current(i)
                w.event_generate("<<ComboboxSelected>>")
            break
    return "break"


class Dot(tk.Canvas):
    """Round indicator light; configure(fg=colour) recolours it. Fixed size so rows don't get taller."""

    def __init__(self, parent):
        super().__init__(parent, width=26, height=26, highlightthickness=0, bd=0)
        self.oval = self.create_oval(2, 2, 24, 24, fill=T["dot_off"], outline="")

    def configure(self, cnf=None, **kw):
        if "fg" in kw:
            self.itemconfigure(self.oval, fill=kw.pop("fg"))
        return super().configure(cnf, **kw) if (cnf or kw) else None

    def cget(self, key):
        return self.itemcget(self.oval, "fill") if key == "fg" else super().cget(key)


def record_combo(owner, e):
    """Entry KeyPress handler: records the keys held together (plus ctrl/alt/shift/win) into the entry. Returns 'break'."""
    if e.keycode in (16, 17, 18, 91, 92, 160, 161, 162, 163, 164, 165):
        return "break"  # a lone modifier: wait for the real key
    name = record_name(e.keycode)
    if name is None:
        return "break"
    mods = [m for m, bit in (("ctrl", 0x4), ("alt", 0x20000), ("shift", 0x1)) if e.state & bit]
    if user32.GetAsyncKeyState(0x5B) & 0x8000 or user32.GetAsyncKeyState(0x5C) & 0x8000:
        mods.append("win")
    if not owner.held:  # a fresh press starts a new combo; keys pressed while others are held join it
        owner.chord = []
    if name not in owner.chord:
        owner.chord.append(name)
    owner.held.add(e.keycode)
    owner.entry.delete(0, "end")
    owner.entry.insert(0, "+".join(mods + owner.chord))
    owner.entry.select_range(0, "end")
    owner.on_change()
    return "break"


class KeySlot(ttk.Frame):
    """Trigger: a key from the dropdown, or 'Custom key combo' and press the keys (one or several together)."""
    BLANK = "(blank)"

    def __init__(self, parent, value, on_change):
        super().__init__(parent)
        self.on_change = on_change
        self.held, self.chord = set(), []
        self.combo = ttk.Combobox(self, values=[self.BLANK] + list(KEYS) + [CUSTOM], state="readonly", width=16)
        self.entry = ttk.Entry(self, width=16)
        self.combo.pack(side="left")
        self.entry.pack(side="left", padx=(6, 0))
        self.combo.bind("<<ComboboxSelected>>", self._picked)
        self.entry.bind("<KeyPress>", lambda e: record_combo(self, e))
        self.entry.bind("<KeyRelease>", lambda e: self.held.discard(e.keycode))
        self.entry.bind("<FocusIn>", lambda e: self.entry.select_range(0, "end"))
        self.set(value)

    def _picked(self, e):
        custom = self.combo.get() == CUSTOM
        self.entry.configure(state="normal")
        self.entry.delete(0, "end")
        self.entry.configure(state="normal" if custom else "disabled")
        if custom:
            self.entry.focus_set()
        self.on_change()

    def get(self):
        choice = self.combo.get()
        if choice == CUSTOM:
            return self.entry.get().strip()
        return "" if choice == self.BLANK else choice

    def set(self, value):
        self.entry.configure(state="normal")
        self.entry.delete(0, "end")
        if not value:
            self.combo.set(self.BLANK)
        elif value in KEYS:
            self.combo.set(value)
        else:
            self.combo.set(CUSTOM)
            self.entry.insert(0, value)
        if self.combo.get() != CUSTOM:
            self.entry.configure(state="disabled")


class ActionPicker(ttk.Frame):
    """Action dropdown plus a text box that is used when 'Custom key combo' is chosen."""

    def __init__(self, parent, value, on_change=None, actions=None):
        super().__init__(parent)
        self.on_change = on_change or (lambda: None)
        self.actions = actions or ACTIONS
        self.combo = ttk.Combobox(self, values=self.actions, state="readonly", width=22)
        self.entry = ttk.Entry(self, width=18)
        self.combo.pack(side="left")
        self.entry.pack(side="left", padx=(6, 0))
        self.browse = ttk.Button(self, text="Browse...", width=9, command=self._browse)
        self.browse.pack(side="left", padx=(6, 0))
        self.browse.pack_forget()  # only shown for "Open application..."
        self.combo.bind("<<ComboboxSelected>>", lambda e: (self._sync(), self.on_change()))
        self.entry.bind("<KeyPress>", self._record)
        self.entry.bind("<KeyRelease>", lambda e: (self.held.discard(e.keycode), self.on_change()))
        self.held, self.chord = set(), []
        self.entry.bind("<FocusIn>", lambda e: self.entry.select_range(0, "end") if self.combo.get() == CUSTOM else None)
        self._shown = None
        self.set(value)

    def _record(self, e):
        """In Custom key combo mode the box records the keys you press instead of taking typed text."""
        if self.combo.get() != CUSTOM:
            return None  # "Open application..." still takes a typed path
        return record_combo(self, e)

    def _sync(self):
        choice = self.combo.get()
        if choice != self._shown:  # switching between combo / app path: don't carry the text across
            self.entry.configure(state="normal")
            self.entry.delete(0, "end")
            self._shown = choice
        self.entry.configure(state="normal" if choice in (CUSTOM, OPEN_APP) else "disabled")
        if choice == OPEN_APP:
            self.browse.pack(side="left", padx=(6, 0))
        else:
            self.browse.pack_forget()

    def _browse(self):
        path = filedialog.askopenfilename(
            title="Choose an application",
            filetypes=[("Applications and shortcuts", "*.exe *.lnk *.bat *.cmd"), ("All files", "*.*")])
        if path:
            self.entry.configure(state="normal")
            self.entry.delete(0, "end")
            self.entry.insert(0, os.path.normpath(path))
            self.on_change()

    def get(self):
        if self.combo.get() == CUSTOM:
            return "Custom: " + self.entry.get().strip()
        if self.combo.get() == OPEN_APP:
            return "App: " + self.entry.get().strip().strip('"')
        return self.combo.get()

    def set(self, value):
        self.entry.configure(state="normal")
        self.entry.delete(0, "end")
        if value.startswith("Custom:"):
            self.combo.set(CUSTOM)
            self.entry.insert(0, value[7:].strip())
        elif value.startswith("App:"):
            self.combo.set(OPEN_APP)
            self.entry.insert(0, value[4:].strip())
        else:
            self.combo.set(value if value in self.actions else NONE)
        self._shown = self.combo.get()
        self._sync()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.withdraw()  # always start hidden in the tray
        self._save_job = None
        self.applied = None
        self.bind_class("TCombobox", "<KeyPress>", type_ahead, add="+")
        self.bind_class("Listbox", "<KeyPress>", type_ahead, add="+")
        if getattr(sys, "frozen", False):  # clean up after a previous update
            try:
                os.remove(sys.executable + ".old")
            except OSError:
                pass
        self.title("Pips")
        self.resizable(False, False)
        base = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
        try:
            self._icon = tk.PhotoImage(file=os.path.join(base, "assets", "logo.png"))
            self.iconphoto(True, self._icon)
        except tk.TclError:
            pass
        self.hk = InputThread()
        self.hk.start()
        cfg = load()
        ttk.Style(self).theme_use("clam")
        self.theme_name = cfg["theme"]
        shell = tk.Frame(self)
        shell.pack(fill="both", expand=True)
        self.rail = tk.Frame(shell, width=64)  # icon rail on the left picks the page
        self.rail.pack(side="left", fill="y")
        outer = ttk.Frame(shell, padding=14)
        outer.pack(side="left", fill="both", expand=True)
        header = ttk.Frame(outer)
        header.grid(row=0, column=0, sticky="we")
        self.title_lbl = ttk.Label(header, style="Title.TLabel")
        self.title_lbl.pack(side="left")
        self.theme_box = ttk.Combobox(header, values=list(THEMES), state="readonly", width=14)
        self.theme_box.set(self.theme_name)
        self.theme_box.bind("<<ComboboxSelected>>", lambda e: self.set_theme(self.theme_box.get()))
        self.theme_box.pack(side="right")
        ttk.Label(header, text="Theme", style="Dim.TLabel").pack(side="right", padx=(0, 6))
        body = ttk.Frame(outer, padding=(10, 12))
        body.grid(row=1, column=0, sticky="w")
        outer.columnconfigure(0, weight=1)
        self.tabs = {}
        pages = {}
        glyphs = {"Keyboard": "\u2328", "Mouse": "\U0001F5B1", "Controller": "\U0001F3AE"}
        for title in ("Keyboard", "Mouse", "Controller"):
            btn = tk.Label(self.rail, text=glyphs[title], font=("Segoe UI Symbol", 15), width=3, pady=5, cursor="hand2")
            btn.pack(padx=10, pady=(12 if title == "Keyboard" else 0, 10))
            btn.bind("<Button-1>", lambda e, t=title: self.show_tab(t))
            self.tabs[title] = btn
            pages[title] = ttk.Frame(body)
            pages[title].grid(row=0, column=0, sticky="nw")
        self.pages = pages
        frm, mse, pad = pages["Keyboard"], pages["Mouse"], pages["Controller"]
        self.dots = {"key": {}, "mouse": {}, "pad": {}}  # per-row indicator that lights up when the input fires
        self._dot_jobs = {}

        def dot(parent, group, name, row):
            lbl = Dot(parent)
            lbl.grid(row=row, column=2, padx=(0, 4))
            self.dots[group][name] = lbl

        self.key_rows = []
        self.key_dots = []
        for i, row in enumerate(cfg["keys"]):
            key = KeySlot(frm, row["key"], self.changed)
            act = ActionPicker(frm, row["action"], self.changed)
            key.grid(row=i, column=0, pady=4, sticky="w")
            act.grid(row=i, column=1, pady=4, padx=12)
            lbl = Dot(frm)
            lbl.grid(row=i, column=2, padx=(0, 4))
            self.key_dots.append(lbl)
            self.key_rows.append((key, act))
        ttk.Label(frm, text=HELP, style="Dim.TLabel", justify="left").grid(row=len(cfg["keys"]), column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.mouse_rows = {}
        for i, name in enumerate(MOUSE):
            ttk.Label(mse, text=name).grid(row=i, column=0, sticky="w")
            act = ActionPicker(mse, cfg["mouse"][name], self.changed)
            act.grid(row=i, column=1, pady=4, padx=12)
            dot(mse, "mouse", name, i)
            self.mouse_rows[name] = act
        ttk.Label(mse, text=HELP, style="Dim.TLabel", justify="left").grid(row=len(MOUSE), column=0, columnspan=3, sticky="w", pady=(8, 0))
        note = ("Xbox / XInput controller. A button still does what it normally does in games and Windows; this adds an\n"
                "action on top. To stop Game Bar opening on Home, turn off Settings > Gaming > Xbox Game Bar >\n"
                "\"Open Xbox Game Bar using this button on a controller\".")
        ttk.Label(pad, text=note, style="Dim.TLabel", justify="left").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        self.connect_open = tk.BooleanVar(value=cfg["connect_open"])
        conn = ttk.Frame(pad)
        conn.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 8))
        ttk.Checkbutton(conn, text="Open an app when a controller connects:", variable=self.connect_open,
                        command=self.changed).pack(side="left")
        self.connect_app = ttk.Entry(conn, width=34)
        self.connect_app.insert(0, cfg["connect_app"])
        self.connect_app.bind("<KeyRelease>", lambda e: self.changed())
        self.connect_app.pack(side="left", padx=(6, 0))
        ttk.Button(conn, text="Browse...", width=9, command=self.browse_connect_app).pack(side="left", padx=(6, 0))
        self.pad_rows = {}
        for i, name in enumerate(PAD):
            ttk.Label(pad, text=name, font=("Segoe UI", 9, "bold" if i == 0 else "normal")).grid(row=i + 2, column=0, sticky="w")
            act = ActionPicker(pad, cfg["controller"][name], self.changed, PAD_ACTIONS)
            act.grid(row=i + 2, column=1, pady=3, padx=12)
            dot(pad, "pad", name, i + 2)
            self.pad_rows[name] = act
        self.update_idletasks()
        body.configure(width=max(p.winfo_reqwidth() for p in pages.values()) + 20,
                       height=max(p.winfo_reqheight() for p in pages.values()) + 24)
        body.grid_propagate(False)  # keep the window the same size on every tab
        self.apply_theme(self.theme_name)
        self.show_tab("Keyboard")
        self.auto = tk.BooleanVar(value=cfg["autostart"])
        try:
            set_autostart(self.auto.get())  # keep the Run entry in sync with the saved choice and the exe's location
        except OSError:
            pass
        ttk.Checkbutton(outer, text="Start with Windows", variable=self.auto, command=self.toggle_autostart).grid(row=2, column=0, sticky="w", pady=(8, 0))
        bar = ttk.Frame(outer)
        bar.grid(row=3, column=0, pady=(10, 0), sticky="w")
        ttk.Button(bar, text="Apply", style="Accent.TButton", command=self.apply).pack(side="left")
        ttk.Button(bar, text="Reset to defaults", command=self.reset).pack(side="left", padx=8)
        ttk.Button(bar, text="Update", command=self.update).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="Quit", command=self.quit_app).pack(side="left")
        self.status = tk.StringVar()
        ttk.Label(outer, textvariable=self.status).grid(row=4, column=0, sticky="w", pady=(6, 0))
        ttk.Label(outer, text=f"Version {VERSION}", style="Dim.TLabel").grid(row=5, column=0, sticky="w", pady=(6, 0))
        self.protocol("WM_DELETE_WINDOW", self.hide)  # hide to the tray; remaps keep working
        self.tray_events = queue.Queue()
        self.start_tray(base)
        self.after(150, self.poll_tray)
        self.after(40, self.poll_flash)
        self.apply()
        if not self.tray:  # no tray icon to restore from, so minimize to the taskbar instead
            self.iconify()

    def apply_theme(self, name):
        global T
        T = THEMES.get(name, THEMES[DEFAULT_THEME])
        self.theme_name = name if name in THEMES else DEFAULT_THEME
        bg, chip, line, fg, dim, acc = T["bg"], T["chip"], T["line"], T["fg"], T["dim"], T["acc"]
        st = ttk.Style(self)
        st.configure(".", background=bg, foreground=fg, fieldbackground=chip, bordercolor=line, lightcolor=line,
                     darkcolor=line, troughcolor=chip, focuscolor=bg, insertcolor=fg)
        st.configure("TFrame", background=bg)
        st.configure("TLabel", background=bg, foreground=fg)
        st.configure("Dim.TLabel", foreground=dim)
        st.configure("Title.TLabel", font=("Segoe UI", 14, "bold"))
        st.configure("TButton", background=chip, foreground=fg, bordercolor=line, padding=(10, 4))
        st.map("TButton", background=[("active", line), ("pressed", line)])
        st.configure("Accent.TButton", background=acc, foreground=T["accfg"], bordercolor=acc)
        st.map("Accent.TButton", background=[("active", acc), ("pressed", acc)])
        st.configure("TCheckbutton", background=bg, foreground=fg, indicatorbackground=chip, indicatorforeground=T["accfg"])
        st.map("TCheckbutton", background=[("active", bg)], indicatorbackground=[("selected", acc)])
        st.configure("TCombobox", background=chip, foreground=fg, arrowcolor=fg, bordercolor=line,
                     selectbackground=chip, selectforeground=fg)
        st.map("TCombobox", fieldbackground=[("readonly", chip)], foreground=[("readonly", fg)],
               background=[("active", line), ("readonly", chip)], selectbackground=[("readonly", chip)],
               selectforeground=[("readonly", fg)])
        st.configure("TEntry", fieldbackground=chip, foreground=fg, bordercolor=line)
        st.map("TEntry", fieldbackground=[("disabled", bg)], foreground=[("disabled", dim)])
        for opt, val in (("background", chip), ("foreground", fg), ("selectBackground", acc), ("selectForeground", T["accfg"])):
            self.option_add(f"*TCombobox*Listbox.{opt}", val)
        self.configure(bg=bg)
        self._paint(self, bg)
        try:  # dark title bar to match
            self.update_idletasks()
            hwnd = user32.GetParent(self.winfo_id())
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1 if T["dark"] else 0)), 4)
        except (AttributeError, OSError, tk.TclError):
            pass

    def _paint(self, widget, bg):
        """Recolour the plain tk widgets (frames, dots, open dropdown lists) that ttk styles don't reach."""
        for c in widget.winfo_children():
            cbg = T["rail"] if c is self.rail else bg
            if isinstance(c, Dot):
                c.configure(bg=cbg)
                c.configure(fg=T["dot_off"])
            elif isinstance(c, (tk.Frame, tk.Canvas)):
                c.configure(bg=cbg)
            elif isinstance(c, ttk.Combobox):
                try:
                    self.tk.call(f"{c}.popdown.f.l", "configure", "-background", T["chip"], "-foreground", T["fg"],
                                 "-selectbackground", T["acc"], "-selectforeground", T["accfg"])
                except tk.TclError:
                    pass  # dropdown list not created yet; the option database covers it
            self._paint(c, cbg)

    def set_theme(self, name):
        self.apply_theme(name)
        self.show_tab(self.cur_tab)
        self.apply()

    def show_tab(self, title):
        self.cur_tab = title
        self.title_lbl.configure(text=title)
        for name, page in self.pages.items():
            if name == title:
                page.grid()
            else:
                page.grid_remove()  # tkraise alone leaves the other pages' widgets showing through
        for name, btn in self.tabs.items():
            on = name == title
            btn.configure(bg=T["acc"] if on else T["chip"], fg=T["accfg"] if on else T["dim"])

    def poll_flash(self):
        """Light up the row of every key / mouse button / pad button that just fired."""
        try:
            while True:
                group, name = self.hk.flashes.get_nowait()
                if group == "key":
                    targets = [(d, a.get()) for (k, a), d in zip(self.key_rows, self.key_dots) if key_id(k.get()) == name]
                else:
                    rows = self.mouse_rows if group == "mouse" else self.pad_rows
                    targets = [(self.dots[group][name], rows[name].get())] if name in self.dots[group] else []
                for lbl, action in targets:
                    lbl.configure(fg=pip_color(action) if T.get("rainbow") else T["acc"])
                    if lbl in self._dot_jobs:
                        self.after_cancel(self._dot_jobs[lbl])
                    self._dot_jobs[lbl] = self.after(150, lambda l=lbl: l.configure(fg=T["dot_off"]))
        except queue.Empty:
            pass
        self.after(40, self.poll_flash)

    def start_tray(self, base):
        try:
            import pystray
            from PIL import Image
            menu = pystray.Menu(
                pystray.MenuItem("Show Pips", lambda: self.tray_events.put("show"), default=True),
                pystray.MenuItem("Quit", lambda: self.tray_events.put("quit")),
            )
            self.tray = pystray.Icon(APP, Image.open(os.path.join(base, "assets", "logo.png")), "Pips", menu)
            self.tray.run_detached()
        except Exception:  # noqa: BLE001  (no tray available: closing just minimizes)
            self.tray = None
            self.protocol("WM_DELETE_WINDOW", self.iconify)

    def hide(self):
        if self.confirm_unapplied():
            self.withdraw()

    def confirm_unapplied(self):
        """True if it's fine to close: nothing pending, or the user chose to apply / discard. False = stay open."""
        if self._save_job:
            self.after_cancel(self._save_job)
            self._save_job = None
        if self.current() == self.applied:
            return True
        self.deiconify()
        answer = messagebox.askyesnocancel("Pips", "You have changes that haven't been applied.\n\nApply them before closing?", parent=self)
        if answer is None:
            return False
        if answer:
            self.apply()
            return self.current() == self.applied  # a bad setting stays open with the reason in the status line
        self.load_widgets(self.applied)
        return True

    def load_widgets(self, cfg):
        for (k, a), row in zip(self.key_rows, cfg["keys"]):
            k.set(row["key"])
            a.set(row["action"])
        for n, a in self.mouse_rows.items():
            a.set(cfg["mouse"].get(n, NONE))
        for n, a in self.pad_rows.items():
            a.set(cfg["controller"].get(n, NONE))
        self.connect_open.set(cfg["connect_open"])
        self.connect_app.delete(0, "end")
        self.connect_app.insert(0, cfg["connect_app"])

    def changed(self):
        """A setting was edited: save it shortly after the last change, no Apply click needed."""
        if self._save_job:
            self.after_cancel(self._save_job)
        self._save_job = self.after(400, self.apply)

    def flush(self):
        if self._save_job:
            self.after_cancel(self._save_job)
            self.apply()

    def toggle_autostart(self):
        try:
            set_autostart(self.auto.get())
        except OSError as e:
            self.status.set(f"Couldn't change startup setting: {e}")
        self.apply()

    def poll_tray(self):
        try:
            while True:
                event = self.tray_events.get_nowait()
                if event == "show":
                    self.deiconify()
                    self.lift()
                    self.focus_force()
                elif event == "quit":
                    self.quit_app()
                    return
        except queue.Empty:
            pass
        self.after(150, self.poll_tray)

    def current(self):
        return {
            "keys": [{"key": k.get(), "action": a.get()} for k, a in self.key_rows],
            "mouse": {n: a.get() for n, a in self.mouse_rows.items()},
            "controller": {n: a.get() for n, a in self.pad_rows.items()},
            "connect_open": self.connect_open.get(),
            "connect_app": self.connect_app.get().strip().strip('"'),
            "autostart": self.auto.get(),
            "theme": self.theme_name,
        }

    def apply(self):
        self._save_job = None
        cfg = self.current()
        for what, action in [(r["key"], r["action"]) for r in cfg["keys"]] + list(cfg["mouse"].items()) + list(cfg["controller"].items()):
            if action.startswith("Custom:"):
                try:
                    parse_combo(action[7:])
                except ValueError as e:
                    self.status.set(f"{what}: {e}")
                    return
            elif action.startswith("App:") and not os.path.exists(action[4:].strip()):
                self.status.set(f"{what}: choose an application with Browse...")
                return
        if cfg["connect_open"] and cfg["connect_app"] and not os.path.exists(cfg["connect_app"]):
            self.status.set("Controller connect app: file not found.")
            return
        for r in cfg["keys"]:
            if r["action"] != NONE and not r["key"]:
                self.status.set("Choose a key for each slot that has an action.")
                return
        keys = [key_id(r["key"]) for r in cfg["keys"] if r["action"] != NONE]
        if None in keys:
            self.status.set("A trigger key isn't recognised. Use the dropdown or press the keys in the box.")
            return
        if len(keys) != len(set(keys)):
            self.status.set("Each key can only be used once.")
            return
        save(cfg)
        self.applied = cfg
        self.hk.set_cfg(cfg)
        self.after(300, lambda: self.status.set(self.hk.result))

    def browse_connect_app(self):
        path = filedialog.askopenfilename(
            title="Choose an application",
            filetypes=[("Applications and shortcuts", "*.exe *.lnk *.bat *.cmd"), ("All files", "*.*")])
        if path:
            self.connect_app.delete(0, "end")
            self.connect_app.insert(0, os.path.normpath(path))
            self.connect_open.set(True)
            self.changed()

    def update(self):
        self.status.set(f"Checking for updates (v{VERSION})...")

        def work():
            try:
                found = check_update()
                if not found:
                    msg = f"You're up to date (v{VERSION})."
                elif not getattr(sys, "frozen", False):
                    msg = f"{found[0]} is available. Download it from the GitHub releases page."
                else:
                    self.after(0, lambda: self.status.set(f"Downloading {found[0]}..."))
                    install_update(found[1])
                    self.after(0, lambda: self.quit_app(ask=False))
                    return
            except Exception as e:  # noqa: BLE001
                msg = f"Update failed: {e}"
            self.after(0, lambda: self.status.set(msg))

        threading.Thread(target=work, daemon=True).start()

    def reset(self):
        for (k, a), d in zip(self.key_rows, DEFAULTS["keys"]):
            k.set(d["key"])
            a.set(d["action"])
        for a in list(self.mouse_rows.values()) + list(self.pad_rows.values()):
            a.set(NONE)
        self.connect_open.set(DEFAULTS["connect_open"])
        self.connect_app.delete(0, "end")
        self.connect_app.insert(0, DEFAULTS["connect_app"])
        if self._save_job:  # a pending autosave would apply the defaults right away
            self.after_cancel(self._save_job)
            self._save_job = None
        self.status.set("Defaults loaded. Click Apply to keep them.")

    def quit_app(self, ask=True):
        if ask and not self.confirm_unapplied():
            return
        self.flush()
        if getattr(self, "tray", None):
            self.tray.stop()
        if self.hk.tid:
            user32.PostThreadMessageW(self.hk.tid, WM_QUIT, 0, 0)
        self.destroy()


if __name__ == "__main__":
    if single_instance():
        App().mainloop()
