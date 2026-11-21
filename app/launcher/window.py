"""The launcher window (Tk, part of Python on Windows and macOS).

While the engine starts, the window says what it is doing; then it offers "Open ClinicSafeAI" and
"Quit". Closing the window stops the engine and locks the vault. A start-up refusal (disk not
encrypted, key store missing, models missing or changed) is shown as a message and the app ends.
The window shows no document content and no token.
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import font, messagebox, ttk

from app.engine.desktop import StartError
from app.launcher.core import APP_NAME, prepare

GREEN = "#0f6b5c"


def run_window(rules_only: bool = False, open_browser: bool = True, close_after: float | None = None) -> int:
    root = tk.Tk()
    root.title(APP_NAME)
    root.resizable(False, False)
    try:
        icon = tk.PhotoImage(file=str(Path(__file__).parent / "assets" / "icon.png")).subsample(8, 8)
        root.iconphoto(True, icon)
        root._clinicsafeai_icon = icon                       # keep a reference for Tk
    except tk.TclError:
        pass
    try:
        root.tk.call("tk", "scaling", root.winfo_fpixels("1i") / 72.0)
    except tk.TclError:
        pass
    frame = ttk.Frame(root, padding=(24, 20, 24, 20))
    frame.grid()
    title_font = font.nametofont("TkDefaultFont").copy()
    title_font.configure(size=16, weight="bold")
    ttk.Label(frame, text=APP_NAME, font=title_font, foreground=GREEN).grid(
        row=0, column=0, columnspan=2, sticky="w")
    status = ttk.Label(frame, text="Starting...", wraplength=380, justify="left")
    status.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 4))
    note = ttk.Label(frame, wraplength=380, justify="left", foreground="#555555",
                     text="Runs on this computer only. Nothing is sent anywhere until you copy or download "
                          "a checked file.")
    note.grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 12))
    progress = ttk.Progressbar(frame, mode="indeterminate", length=380)
    progress.grid(row=3, column=0, columnspan=2, sticky="we", pady=(0, 12))
    progress.start(12)
    open_button = ttk.Button(frame, text="Open ClinicSafeAI", state="disabled")
    open_button.grid(row=4, column=0, sticky="w")
    quit_button = ttk.Button(frame, text="Quit")
    quit_button.grid(row=4, column=1, sticky="e")

    events: queue.Queue = queue.Queue()
    state = {"desk": None, "code": 0}

    def work() -> None:
        try:
            desk = prepare(rules_only=rules_only, status=lambda message: events.put(("status", message)))
            desk.start(out=open(os.devnull, "w", encoding="utf-8"), ui=False,   # no token printed anywhere
                       open_browser=False)                                  # the window opens the browser
            events.put(("ready", desk))
        except StartError as exc:
            events.put(("refused", exc))
        except Exception as exc:                             # noqa: BLE001 - shown plainly, never with content
            from app.engine.desktop import _BLOCKED_MESSAGE, blocked_by_app_control
            message = (_BLOCKED_MESSAGE if blocked_by_app_control(exc) else
                       "ClinicSafeAI can't start because of an unexpected problem. Open it again, or ask your IT support.")
            events.put(("refused", StartError(message, 6 if blocked_by_app_control(exc) else 1)))

    def open_app() -> None:
        if state["desk"] is not None:
            webbrowser.open(state["desk"].url())

    def quit_app(confirm: bool = True) -> None:
        if confirm and state["desk"] is not None and not messagebox.askokcancel(
                APP_NAME, "Quit ClinicSafeAI? Files that are open are closed, and your records are locked.",
                parent=root):
            return
        if state["desk"] is not None:
            status.configure(text="Locking your records...")
            root.update_idletasks()
            state["desk"].stop()
        root.destroy()

    def poll() -> None:
        try:
            while True:
                kind, value = events.get_nowait()
                if kind == "status":
                    status.configure(text=value + "...")
                elif kind == "ready":
                    state["desk"] = value
                    progress.stop()
                    progress.grid_remove()
                    status.configure(text="ClinicSafeAI is running. Keep this window open while you work; "
                                          "closing it stops ClinicSafeAI and locks your records.")
                    open_button.configure(state="normal")
                    if open_browser:
                        open_app()
                    if close_after is not None:
                        root.after(int(close_after * 1000), lambda: quit_app(confirm=False))
                elif kind == "refused":
                    progress.stop()
                    state["code"] = value.code
                    messagebox.showerror(APP_NAME, value.message, parent=root)
                    root.destroy()
                    return
        except queue.Empty:
            pass
        root.after(150, poll)

    open_button.configure(command=open_app)
    quit_button.configure(command=quit_app)
    root.protocol("WM_DELETE_WINDOW", quit_app)
    root.update_idletasks()                                  # centre the window on the screen
    x = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
    y = (root.winfo_screenheight() - root.winfo_reqheight()) // 3
    root.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    threading.Thread(target=work, name="clinicsafeai-start", daemon=True).start()
    root.after(150, poll)
    root.mainloop()
    return state["code"]
