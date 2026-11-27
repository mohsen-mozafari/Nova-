"""Small Windows-friendly desktop launcher for the local NOVA Streamlit UI."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parent
DEFAULT_PORT = 8501


class NovaLauncher:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("NOVA Desktop Launcher")
        self.root.geometry("560x380")
        self.root.minsize(500, 340)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.process: subprocess.Popen | None = None
        self.port = DEFAULT_PORT
        self._closing = False

        self.status_var = tk.StringVar(value="آماده برای اجرا")
        self.port_var = tk.StringVar(value=f"http://127.0.0.1:{self.port}")
        self.log_var = tk.StringVar(value="")

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        outer = ttk.Frame(root, padding=22)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="NOVA", font=("Segoe UI", 24, "bold")).pack(anchor="e")
        ttk.Label(outer, text="داشبورد تحلیل بازار · نسخه 15.5.0", font=("Segoe UI", 10)).pack(anchor="e", pady=(0, 18))

        status_frame = ttk.LabelFrame(outer, text="وضعیت", padding=12)
        status_frame.pack(fill="x")
        ttk.Label(status_frame, textvariable=self.status_var, font=("Segoe UI", 11, "bold")).pack(anchor="e")
        ttk.Label(status_frame, textvariable=self.port_var).pack(anchor="e", pady=(5, 0))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=18)
        self.start_button = ttk.Button(buttons, text="شروع NOVA", command=self.start)
        self.start_button.pack(side="right", padx=4)
        self.open_button = ttk.Button(buttons, text="بازکردن داشبورد", command=self.open_dashboard, state="disabled")
        self.open_button.pack(side="right", padx=4)
        self.stop_button = ttk.Button(buttons, text="توقف NOVA", command=self.stop, state="disabled")
        self.stop_button.pack(side="right", padx=4)

        ttk.Separator(outer).pack(fill="x", pady=4)
        ttk.Label(outer, text="پوشه گزارش‌ها و لاگ‌ها:", font=("Segoe UI", 9, "bold")).pack(anchor="e", pady=(8, 2))
        self.log_dir = ROOT / "runtime_state" / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.log_dir / "streamlit.log"
        self.pid_path = self.log_dir / "streamlit.pid"
        ttk.Label(outer, text=str(self.log_path), wraplength=500).pack(anchor="e")
        ttk.Button(outer, text="بازکردن پوشه لاگ", command=self.open_logs).pack(anchor="e", pady=8)
        ttk.Label(outer, text="حالت ایمن: فقط تحلیل، پژوهش و Paper Trading؛ هیچ سفارش واقعی ارسال نمی‌شود.", foreground="#9a6b1e", wraplength=500).pack(anchor="e", pady=(5, 0))

    def _port_is_open(self, port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            return sock.connect_ex(("127.0.0.1", port)) == 0

    def _choose_port(self) -> int:
        for port in range(DEFAULT_PORT, DEFAULT_PORT + 30):
            if not self._port_is_open(port):
                return port
        raise RuntimeError("هیچ پورت آزادی در بازه 8501 تا 8530 پیدا نشد.")

    def _health_ok(self, port: int) -> bool:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/_stcore/health", headers={"User-Agent": "NOVA-Launcher"})
            with urllib.request.urlopen(req, timeout=1.5) as response:
                return response.status == 200 and response.read(64).decode("utf-8", "ignore").strip().lower() == "ok"
        except (OSError, urllib.error.URLError, TimeoutError):
            return False

    def start(self):
        if self.process and self.process.poll() is None:
            self.open_dashboard()
            return
        # Reuse a dashboard already started by another launcher rather than
        # silently creating a second NOVA server.
        if self._health_ok(DEFAULT_PORT):
            self.port = DEFAULT_PORT
            self.port_var.set(f"http://127.0.0.1:{self.port}")
            self.status_var.set("داشبورد NOVA از قبل فعال است")
            self.open_button.configure(state="normal")
            self.open_dashboard()
            return
        if not (ROOT / "nova_app.py").exists():
            messagebox.showerror("خطا", "فایل nova_app.py در کنار لانچر پیدا نشد.")
            return
        try:
            import importlib.util
            if importlib.util.find_spec("streamlit") is None:
                messagebox.showerror("نیاز به نصب", "Streamlit نصب نیست. یک‌بار NOVA_SETUP.bat را اجرا کن.")
                return
            self.port = self._choose_port()
            self.port_var.set(f"http://127.0.0.1:{self.port}")
            self.status_var.set("در حال راه‌اندازی داشبورد...")
            self.root.update_idletasks()

            python = sys.executable
            args = [
                python, "-m", "streamlit", "run", str(ROOT / "nova_app.py"),
                "--server.headless=true",
                "--server.address=127.0.0.1",
                f"--server.port={self.port}",
                "--server.enableCORS=true",
                "--server.enableXsrfProtection=true",
                "--browser.gatherUsageStats=false",
            ]
            env = os.environ.copy()
            env.setdefault("TRADINGBOT_DECISION_MODE", "paper")
            env.setdefault("TRADINGBOT_ALLOW_LIVE_TRAINING", "0")
            env.setdefault("PYTHONUTF8", "1")
            log_handle = open(self.log_path, "a", encoding="utf-8", buffering=1)
            kwargs = {"cwd": str(ROOT), "env": env, "stdout": log_handle, "stderr": subprocess.STDOUT}
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            self.process = subprocess.Popen(args, **kwargs)
            self.pid_path.write_text(str(self.process.pid), encoding="ascii")
            threading.Thread(target=self._wait_for_server, args=(self.port,), daemon=True).start()
            self.stop_button.configure(state="normal")
            self.start_button.configure(state="disabled")
        except Exception as exc:
            self.status_var.set("راه‌اندازی ناموفق")
            messagebox.showerror("خطای NOVA", f"{type(exc).__name__}: {exc}")

    def _wait_for_server(self, port: int):
        deadline = time.time() + 45
        while time.time() < deadline and not self._closing:
            if self.process is not None and self.process.poll() is not None:
                self.root.after(0, lambda: self._server_failed())
                return
            if self._health_ok(port):
                self.root.after(0, lambda: self._server_ready(port))
                return
            time.sleep(0.5)
        self.root.after(0, lambda: self.status_var.set("شروع بیش از حد طول کشید؛ فایل log را بررسی کن."))

    def _server_ready(self, port: int):
        self.status_var.set("NOVA فعال است")
        self.open_button.configure(state="normal")
        self.open_dashboard()

    def _server_failed(self):
        self.status_var.set("راه‌اندازی ناموفق؛ log را بررسی کن")
        try:
            self.pid_path.unlink(missing_ok=True)
        except OSError:
            pass
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        messagebox.showerror("خطای اجرا", f"Streamlit اجرا نشد. گزارش را بررسی کن:\n{self.log_path}")

    def open_dashboard(self):
        url = f"http://127.0.0.1:{self.port}"
        if self._health_ok(self.port):
            webbrowser.open(url)
        elif self.process and self.process.poll() is None:
            self.status_var.set("داشبورد هنوز در حال راه‌اندازی است")
        else:
            messagebox.showinfo("NOVA", "ابتدا روی شروع NOVA کلیک کن.")

    def stop(self):
        proc = self.process
        if proc is None or proc.poll() is not None:
            self.status_var.set("NOVA متوقف است")
            self._reset_buttons()
            return
        self.status_var.set("در حال توقف NOVA...")
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            else:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception as exc:
            messagebox.showerror("خطا در توقف", str(exc))
        self.process = None
        try:
            self.pid_path.unlink(missing_ok=True)
        except OSError:
            pass
        self.status_var.set("NOVA متوقف شد")
        self._reset_buttons()

    def _reset_buttons(self):
        self.start_button.configure(state="normal")
        self.open_button.configure(state="disabled")
        self.stop_button.configure(state="disabled")

    def open_logs(self):
        self.log_dir.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(str(self.log_dir))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(self.log_dir)])
            else:
                subprocess.Popen(["xdg-open", str(self.log_dir)])
        except Exception as exc:
            messagebox.showerror("خطا", str(exc))

    def on_close(self):
        if self.process and self.process.poll() is None:
            if not messagebox.askyesno("بستن NOVA", "با بستن لانچر، داشبورد هم متوقف می‌شود. ادامه می‌دهی؟"):
                return
            self._closing = True
            self.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    NovaLauncher(root)
    root.mainloop()


if __name__ == "__main__":
    main()
