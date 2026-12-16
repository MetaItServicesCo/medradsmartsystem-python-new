"""MedRad Agent window.

Three screens: connect this laptop (a one-time code from MedRad, never a
password), the tracking notice (until the person agrees to it), and
a status screen. There is no Start, Stop or Break here: tracking follows the
person's attendance in MedRad. Check in on MedRad and tracking starts within a
minute; mark a break or check out and it stops.

tkinter runs on the main thread; the tracker and every network call run on
worker threads and talk to the window only through a queue drained with
root.after. Closing the window minimises it, so tracking carries on.
"""

from __future__ import annotations

import logging
import platform
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import scrolledtext
from typing import Any

from . import installer, instance, token_store
from .activity import ActivityCounter
from .api import AuthExpired, PermanentError, ServerClient, ServerError
from .links import is_wake_link, normalize_server, parse_link, save_server, saved_server
from .probes import make_probe
from .screen import ScreenStreamer
from .tracker import Tracker

log = logging.getLogger(__name__)

BG = "#F6F5FB"
CARD = "#FFFFFF"
INK = "#1F1A3D"
MUTED = "#667085"
ACCENT = "#6550BD"
GREEN = "#12805C"
AMBER = "#B54708"
RED = "#B42318"
BORDER = "#E6E3F3"


def _os_name() -> str:
    return f"{platform.system()} {platform.release()}".strip()[:64]


def status_text(state: dict[str, Any]) -> tuple[str, str, str]:
    """(headline, explanation, colour) for what MedRad says now."""
    features = state.get("features") or {}
    if not state.get("tracked"):
        return "Not tracked", "Tracking is not switched on for your account. Nothing is collected.", MUTED
    if state.get("consent_required"):
        return "Waiting for your agreement", "Read the tracking notice and agree to it. Nothing is collected until you do.", AMBER
    if state.get("should_track"):
        what = []
        if features.get("desktop_activity"):
            what.append("app and window activity")
        if features.get("screen_view"):
            what.append("live screen view when an administrator opens it")
        return "Tracking", "You are checked in. Recording " + " and ".join(what) + ".", GREEN
    return "Not tracking", "You are not checked in, or you are on a break. Tracking starts within 30 seconds of checking in on MedRad.", MUTED


class AgentApp:
    def __init__(self, root: tk.Tk, server_url: str | None = None, link: dict[str, str] | None = None) -> None:
        self.root = root
        self.server_url = server_url if server_url is not None else saved_server()
        self.q: queue.Queue = queue.Queue()
        self.client: ServerClient | None = None
        self.tracker: Tracker | None = None
        self.state: dict[str, Any] = {}
        self.consent_shown_for: str | None = None
        self.tracker_thread: threading.Thread | None = None
        self.screen = ""  # connect | status | consent

        root.title("MedRad Agent")
        icon = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "packaging" / "medrad-agent.ico"
        if icon.exists():
            try:
                root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass
        root.configure(bg=BG)
        root.geometry("460x520")
        root.minsize(420, 460)
        # Closing minimises: tracking must not stop because a window was closed.
        root.protocol("WM_DELETE_WINDOW", root.iconify)

        self.h1 = tkfont.Font(family="Segoe UI", size=18, weight="bold")
        self.h2 = tkfont.Font(family="Segoe UI", size=12, weight="bold")
        self.body = tkfont.Font(family="Segoe UI", size=10)
        self.small = tkfont.Font(family="Segoe UI", size=9)

        self.container = tk.Frame(root, bg=BG)
        self.container.pack(fill="both", expand=True, padx=28, pady=24)

        token = token_store.load()
        if link:
            self._build_connect(link=link)
        elif token and self.server_url:
            self._start_tracking(ServerClient(self.server_url, token))
        else:
            self._build_connect()
        self.root.after(150, self._poll)

    # -- helpers -----------------------------------------------------------

    def _clear(self) -> None:
        for widget in self.container.winfo_children():
            widget.destroy()

    def _brand(self, subtitle: str) -> None:
        tk.Label(self.container, text="MedRad Agent", font=self.h1, fg=ACCENT, bg=BG).pack(anchor="w")
        tk.Label(self.container, text=subtitle, font=self.body, fg=MUTED, bg=BG, wraplength=400, justify="left").pack(anchor="w", pady=(4, 18))

    def _button(self, text: str, command, primary: bool = True) -> tk.Button:
        return tk.Button(
            self.container, text=text, font=self.h2 if primary else self.body,
            bg=ACCENT if primary else CARD, fg="white" if primary else ACCENT,
            activebackground="#5341A6" if primary else BG, activeforeground="white" if primary else ACCENT,
            relief="flat", cursor="hand2", command=command,
            highlightthickness=0 if primary else 1, highlightbackground=BORDER,
        )

    # -- connect this laptop ----------------------------------------------

    def _build_connect(self, message: str = "", link: dict[str, str] | None = None) -> None:
        self._clear()
        self.screen = "connect"
        self._brand("Connect this laptop to your MedRad account. In MedRad open My Attendance and choose "
                    "Connect this laptop (IT can show a code for you from HR > Attendance > Tracking).")

        def field(label: str, value: str = "") -> tk.Entry:
            tk.Label(self.container, text=label, font=self.small, fg=MUTED, bg=BG).pack(anchor="w")
            entry = tk.Entry(
                self.container, font=self.body, relief="flat", bg=CARD, fg=INK,
                insertbackground=INK, highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT,
            )
            entry.insert(0, value)
            entry.pack(fill="x", ipady=7, pady=(2, 12))
            return entry

        link = link or {}
        self.server_entry = field("MedRad address", link.get("server") or self.server_url)
        self.code_entry = field("Pairing code", link.get("code", ""))
        self.connect_btn = self._button("Connect", self._do_connect)
        self.connect_btn.pack(fill="x", ipady=8, pady=(4, 0))
        warning = ""
        if link.get("server") and self.server_url and link["server"] != self.server_url:
            warning = (f"This link is for {link['server']}, not {self.server_url}. "
                       "Connect only if that is your MedRad.")
        elif link and self.client is not None:
            warning = "This laptop is already connected. Connecting again replaces that connection."
        self.connect_msg = tk.Label(self.container, text=message or warning, font=self.small,
                                    fg=RED if message or warning else MUTED, bg=BG, wraplength=400, justify="left")
        self.connect_msg.pack(anchor="w", pady=(10, 0))
        if self.client is not None:
            self._button("Cancel", self._build_status_now, primary=False).pack(side="bottom", fill="x", ipady=4)
        self.code_entry.bind("<Return>", lambda _e: self._do_connect())
        (self.code_entry if self.server_entry.get() else self.server_entry).focus_set()

    def _do_connect(self) -> None:
        server = normalize_server(self.server_entry.get())
        code = self.code_entry.get().strip()
        if not server:
            self.connect_msg.config(text="Enter MedRad's address, as shown beside the code (https://...).", fg=RED)
            return
        if not code:
            self.connect_msg.config(text="Enter the pairing code shown in MedRad.", fg=RED)
            return
        self.connect_btn.config(state="disabled", text="Connecting…")
        self.connect_msg.config(text="")
        previous = self.client

        def work() -> None:
            client = ServerClient(server)
            try:
                client.pair(code, platform.node() or "Laptop", _os_name())
                save_server(server)
                token_store.save(client.token)
                self.q.put(("connected", (client, previous)))
            except PermanentError as exc:
                client.close()
                self.q.put(("connect_error", exc.detail or str(exc)))
            except ServerError:
                client.close()
                self.q.put(("connect_error", f"Cannot reach MedRad at {server}. Check the address and the connection."))

        threading.Thread(target=work, daemon=True).start()

    # -- tracking ----------------------------------------------------------

    def _start_tracking(self, client: ServerClient) -> None:
        self.client = client
        self.server_url = client.server_url
        self._build_status()
        generation = object()  # messages from a replaced tracker are ignored
        self.tracker_generation = generation
        self.tracker = Tracker(
            client,
            emit=lambda kind, payload: self.q.put(("tracker", (generation, kind, payload))),
            probe=make_probe(),
            activity=ActivityCounter(),
            streamer_factory=ScreenStreamer,
        )
        self.tracker_thread = threading.Thread(target=self.tracker.run, daemon=True)
        self.tracker_thread.start()

    def _wake(self) -> None:
        """MedRad says the person just checked in here: look now, quietly, and
        restart tracking if it had stopped for any reason."""
        if self.screen != "status":
            # Waiting on them (the notice, say): bring the window up so they see it.
            self.root.deiconify()
            self.root.lift()
            return
        if self.tracker is not None and self.tracker_thread is not None and self.tracker_thread.is_alive():
            self.tracker.poll_now()
        else:
            self._start_tracking(self.client)

    def _build_status(self) -> None:
        self._clear()
        self.screen = "status"
        self._brand("Tracking follows your attendance on MedRad. There is nothing to start or stop here.")
        card = tk.Frame(self.container, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        card.pack(fill="x")
        row = tk.Frame(card, bg=CARD)
        row.pack(anchor="w", padx=18, pady=(16, 0))
        self.dot = tk.Label(row, text="●", font=self.h2, fg=MUTED, bg=CARD)
        self.dot.pack(side="left", padx=(0, 6))
        self.headline = tk.Label(row, text="Connecting to MedRad…", font=self.h2, fg=INK, bg=CARD)
        self.headline.pack(side="left")
        self.explain = tk.Label(card, text="", font=self.body, fg=MUTED, bg=CARD, wraplength=380, justify="left")
        self.explain.pack(anchor="w", padx=18, pady=(4, 16))
        self.notice_btn = self._button("Read the tracking notice", lambda: self._build_consent(self.state), primary=False)
        self.note = tk.Label(self.container, text="", font=self.small, fg=MUTED, bg=BG, wraplength=400, justify="left")
        self.note.pack(anchor="w", pady=(12, 0))
        self._button("Sign out of this laptop", self._sign_out, primary=False).pack(side="bottom", fill="x", ipady=6)

    def _show_state(self, state: dict[str, Any]) -> None:
        self.state = state
        if self.screen in ("connect", "consent"):
            return  # the person is in the middle of something; the status shows when they are done
        if state.get("consent_required") and state.get("consent_version") != self.consent_shown_for:
            self._build_consent(state)
            return
        if not hasattr(self, "headline") or not self.headline.winfo_exists():
            self._build_status()
        headline, explain, colour = status_text(state)
        self.headline.config(text=headline)
        self.explain.config(text=explain)
        self.dot.config(fg=colour)
        if state.get("consent_required"):
            self.notice_btn.pack(fill="x", ipady=4, pady=(12, 0), before=self.note)
        else:
            self.notice_btn.pack_forget()
        if self.note.cget("text").startswith("MedRad cannot"):
            self.note.config(text="")

    def _build_consent(self, state: dict[str, Any]) -> None:
        self.consent_shown_for = state.get("consent_version")
        self._clear()
        self.screen = "consent"
        self._brand("Before anything is collected, read what your employer has switched on.")
        # The buttons are packed first, from the bottom, so the notice takes only the room left.
        self.consent_msg = tk.Label(self.container, text="", font=self.small, fg=RED, bg=BG, wraplength=400, justify="left")
        self.consent_msg.pack(side="bottom", anchor="w", pady=(6, 0))
        self._button("Not now", self._build_status_now, primary=False).pack(side="bottom", fill="x", ipady=4, pady=(8, 0))
        self.consent_btn = self._button("I agree", lambda: self._agree(state.get("consent_version") or ""))
        self.consent_btn.pack(side="bottom", fill="x", ipady=8, pady=(12, 0))
        text = scrolledtext.ScrolledText(self.container, font=self.body, wrap="word", height=6, relief="flat",
                                         bg=CARD, fg=INK, highlightthickness=1, highlightbackground=BORDER)
        text.insert("1.0", state.get("consent_text") or "")
        text.config(state="disabled")
        text.pack(fill="both", expand=True)

    def _build_status_now(self) -> None:
        self._build_status()
        self._show_state(self.state)

    def _agree(self, version: str) -> None:
        if self.client is None:
            return
        client = self.client
        self.consent_btn.config(state="disabled", text="Saving…")

        def work() -> None:
            try:
                self.q.put(("consented", client.consent(version)))
            except AuthExpired:
                self.q.put(("auth_lost", None))
            except PermanentError as exc:
                self.q.put(("consent_error", exc.detail or str(exc)))
            except ServerError as exc:
                self.q.put(("consent_error", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _sign_out(self) -> None:
        client, tracker = self.client, self.tracker
        self._stop_tracking()
        token_store.clear()

        def work() -> None:
            if client is not None:
                try:
                    client.logout()
                except ServerError:
                    pass  # signed out here either way; HR can revoke the device in MedRad
                client.close()

        threading.Thread(target=work, daemon=True).start()
        self._build_connect()

    def _stop_tracking(self) -> None:
        if self.tracker is not None:
            self.tracker.request_stop()
        self.tracker = None
        self.client = None
        self.consent_shown_for = None

    # -- event pump --------------------------------------------------------

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                self._handle(kind, payload)
        except queue.Empty:
            pass
        self.root.after(200, self._poll)

    def _handle(self, kind: str, payload: Any) -> None:
        if kind == "tracker":
            generation, kind, payload = payload
            if self.tracker is None or generation is not self.tracker_generation:
                return
        if kind == "connected":
            client, previous = payload
            if previous is not None:
                self._stop_tracking()
                threading.Thread(target=self._sign_out_quietly, args=(previous,), daemon=True).start()
            self._start_tracking(client)
        elif kind == "connect_error":
            self.connect_btn.config(state="normal", text="Connect")
            self.connect_msg.config(text=payload, fg=RED)
        elif kind == "message":
            self._on_instance_message(payload)
        elif kind == "state" and self.tracker is not None:
            self._show_state(payload)
        elif kind == "consented" and self.tracker is not None:
            self.tracker.poll_now()  # the tracker thread applies it; its state is its own
            self._build_status()
            self._show_state(payload)
        elif kind == "consent_error":
            self.consent_btn.config(state="normal", text="I agree")
            self.consent_msg.config(text=payload)
        elif kind == "offline" and self.tracker is not None and hasattr(self, "note") and self.note.winfo_exists():
            self.note.config(text="MedRad cannot be reached. Activity is kept on this laptop and sent when the connection returns.", fg=AMBER)
        elif kind == "metrics" and hasattr(self, "note") and self.note.winfo_exists():
            self.note.config(text="Keyboard and mouse: counted only, never what is typed." if payload
                             else "Keyboard and mouse activity cannot be counted on this laptop.", fg=MUTED)
        elif kind == "auth_lost":
            self._stop_tracking()
            token_store.clear()
            self._build_connect("This laptop was disconnected from MedRad (signed out, removed in MedRad, or the password changed). Connect it again with a new code.")

    def _sign_out_quietly(self, client: ServerClient) -> None:
        try:
            client.logout()
        except ServerError:
            pass
        client.close()

    def _on_instance_message(self, message: str) -> None:
        if message == "quit":
            if self.tracker is not None:
                self.tracker.request_stop()
            self.root.after(800, self.root.destroy)
            return
        if message.startswith("link ") and is_wake_link(message[5:]) and self.client is not None:
            self._wake()
            return
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        if message.startswith("link "):
            link = parse_link(message[5:])
            if link:
                self._build_connect(link=link)


def _sharp_on_scaled_screens() -> None:
    """Without this, Windows stretches the window on a 125%/150% display and the text blurs."""
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001 - older Windows or not Windows: blurry, not broken
        pass


def _setup_logging() -> None:
    """Log to the console and to agent.log beside the app's data, so IT can send
    it when something goes wrong. Small and rotated; nothing typed or shown."""
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        from logging.handlers import RotatingFileHandler

        from .config import DB_DIR

        DB_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(DB_DIR / "agent.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8"))
    except OSError:
        pass  # no file log; the app still runs
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)
    from . import __version__

    logging.getLogger(__name__).info("MedRad Agent %s started", __version__)


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    _setup_logging()
    if "--uninstall" in args:
        installer.uninstall()
        if "--quiet" not in args:
            _notify("MedRad Agent was removed from this laptop.")
        return
    if installer.needs_install() and "--no-install" not in args:
        installer.install_and_relaunch([a for a in args if a != "--background"])
        return
    link_arg = next((a for a in args if a.lower().startswith("medrad-agent:")), None)
    # Already running: hand over the link (or just bring the window up) and leave.
    if instance.send(f"link {link_arg}" if link_arg else "show"):
        return

    _sharp_on_scaled_screens()
    root = tk.Tk()
    app = AgentApp(root, link=parse_link(link_arg) if link_arg else None)
    listener = instance.Listener(lambda message: app.q.put(("message", message)))
    if ("--background" in args or (link_arg and is_wake_link(link_arg))) and app.client is not None:
        root.iconify()
    try:
        root.mainloop()
    finally:
        listener.close()
        if app.tracker is not None:
            app.tracker.request_stop()
            if app.tracker_thread is not None:
                app.tracker_thread.join(timeout=15)  # upload what is queued before the process ends


def _notify(text: str) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "MedRad Agent", 0x40)
    except Exception:  # noqa: BLE001
        print(text)


if __name__ == "__main__":
    main()
