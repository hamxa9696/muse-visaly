# Visaly on Windows: shortcut + app-mode window

There is no native Windows binary to build. `install.ps1` creates a
**Visaly** desktop shortcut (target: the venv `pythonw.exe` running
`scripts/launch_desktop.pyw`, icon: `Visaly.ico` generated from
`web/public/icon-512.png` by `python -m ja.desktop_app windows-icon`).

Double-clicking it runs the official launcher
(`ja.desktop_launch`), which starts/checks the local server once and
opens Visaly in its **own app-mode window**
(`chrome.exe --profile-directory=<chosen> --app=http://127.0.0.1:8765`,
or Edge with its single validated profile when Chrome is absent) —
not a browser tab, and never a bare browser launch without a
validated profile. See `docs/DESKTOP-APP.md`.
