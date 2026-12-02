<p align="center">
  <img src="assets/logo.png" alt="Pips logo" width="128" height="128">
</p>

<h1 align="center">Pips</h1>

A small app for Linux Mint (Cinnamon) and Windows that remaps F-keys and mouse buttons to simple actions. No profiles or macros, just pick an action from a dropdown.

### [Download the latest Pips.exe (Windows)](../../releases/latest)

On Linux Mint (Cinnamon), run it from source (see Requirements and Run below).

What it does:

- Defaults: F5 Play/Pause, F6 Mute mic, F7 Volume down, F8 Volume up
- Eight keyboard slots, all blank at first. Each takes any of F1-F24, the numpad keys (Num0-9, NumAdd...), Backspace, PageUp, PageDown, LeftAlt or RightAlt from the dropdown, or "Custom key..." to press any key, plus an action from a dropdown
- Mouse buttons (middle, back, forward) can be remapped the same way, or disabled
- Windows: the left and right tilt of a mouse wheel (Logitech MX etc.) can be remapped too
- Windows: separate Keyboard, Mouse and Controller tabs, and a dot beside each row lights up when that key or button is pressed
- Custom key combo: click the box and press the keys, they are recorded for you. Backspace can be remapped as a key and used as an action
- Four themes (Graphite Lime, Sapphire, Pip Rainbow, Light) from the dropdown in the top right, applied right away and remembered. Pages are picked from the icon rail on the left (Windows)
- Closing the window hides it to the system tray and the remaps keep running. Click the tray icon to reopen it, right-click for Quit. Launching the app again just brings the window back
- **Update** button: on Windows it downloads the newest release and restarts itself; on Linux it pulls the latest version from GitHub (git clone installs)
- Actions: play/pause, next, previous, stop, mute speakers, volume up/down, mute mic, mic volume up/down, copy, paste, undo, browser back/forward, middle click, double click, sleep and hibernate (Windows only), clipboard history (Win+V on Windows, GPaste on Linux), open any application you pick (Windows), disable button
- **Custom key combo:** pick it from the dropdown and type any combo in the box, like `ctrl+shift+t` or `alt+left`. Modifiers: ctrl, alt, shift, win. Keys: a-z, 0-9, f1-f12, enter, esc, tab, space, delete, backspace, home, end, pageup, pagedown, arrows. Bad combos are rejected when you press Apply
- Shortcuts are written as Cinnamon custom keybindings; other custom shortcuts are left alone

## Requirements

- Linux Mint Cinnamon
- `python3-gi` (GTK 3), `pactl` (PulseAudio/PipeWire), `playerctl`, and for the mouse buttons `xbindkeys` and `xdotool` (X11)

```
sudo apt install playerctl xbindkeys xdotool
```

Keyboard shortcuts are saved in Cinnamon and keep working with the app closed. Tick **Start at login** to restore your keyboard and mouse remaps automatically after each login.

## Run

```
./key-shortcuts
```

Settings are saved to `~/.config/key-shortcuts/config.json`.

## Windows version

`windows/pips_win.py` is the Windows port: same four keys and the same action dropdowns, using global hotkeys instead of Cinnamon keybindings.

- To run from source instead: Python 3 with `pip install pycaw comtypes pystray pillow`, then `python windows/pips_win.py`
- Closing the window minimizes it so the hotkeys keep working; use **Quit** to exit
- Mouse buttons are remapped with a low-level mouse hook; the original button press is blocked
- **Controller tab:** remap Xbox / XInput controller buttons, including Home (the Xbox button), to any action. Presses are added on top of what the button already does, so turn off Game Bar's controller shortcut in Windows settings if you remap Home. Optionally opens an app of your choice (Playnite fullscreen by default) when a controller connects
- **Start with Windows** checkbox launches the whole app minimized at login (keyboard and mouse remaps)
- **Download:** get `Pips.exe` from the [latest release](../../releases/latest). It's a single file with everything built in, so there's nothing to install. Windows may show a SmartScreen warning because the app is unsigned (More info, then Run anyway)
- The exe is built by the **Build Windows exe** GitHub Action
- Untested on real Windows so far
