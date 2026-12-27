"""Control window."""
import queue
import re
import tkinter as tk
from tkinter import messagebox

from . import config
from .crop import crop
from .device import Device
from .engine import Engine
from .features import load_features


def run():
    data = config.load()
    messages = queue.Queue()
    device = Device(data["adb"], data["device"], messages.put)
    device.dry_run = data["dry_run"]
    features = load_features(device, data, messages.put)
    engine = Engine(device, features, messages.put)

    window = tk.Tk()
    window.title("Obelisk Bot")

    def checkbox(text, value, on_change):
        var = tk.BooleanVar(value=value)
        tk.Checkbutton(window, text=text, variable=var,
                       command=lambda: on_change(var.get())).pack(anchor="w", padx=10)

    def toggle(feature, on):
        if on:
            feature.start()
        feature.enabled = on
        data["features"].setdefault(feature.name, {})["enabled"] = on
        config.save(data)

    def set_dry(on):
        device.dry_run = data["dry_run"] = on
        config.save(data)

    def show(feature, indent=10):
        var = tk.BooleanVar(value=feature.enabled)
        tk.Checkbutton(window, text=feature.name, variable=var,
                       command=lambda: toggle(feature, var.get())).pack(anchor="w", padx=indent)
        for child in features:
            if child.parent == feature.name:
                show(child, indent + 25)

    for feature in features:
        if not feature.parent:
            show(feature)
    checkbox("Dry run (no tapping)", device.dry_run, set_dry)

    tk.Button(window, text="Start", command=engine.start).pack(fill="x", padx=10)
    tk.Button(window, text="Stop", command=engine.stop).pack(fill="x", padx=10)

    row = tk.Frame(window)
    row.pack(fill="x", padx=10, pady=(10, 0))
    folder = tk.StringVar(value="event")
    name = tk.StringVar(value="1_open")
    tk.OptionMenu(row, folder, "event", "freebies", "snow").pack(side="left")
    tk.Entry(row, textvariable=name).pack(side="left", fill="x", expand=True, padx=5)

    def capture():
        file = name.get().strip()
        if not re.fullmatch(r"[\w-]+", file):
            messages.put("use only letters, numbers, _ and - in the name")
            return
        target = f"{folder.get()}/{file}"
        if (config.ROOT / "templates" / f"{target}.png").exists():
            if not messagebox.askyesno("Replace image?", f"{target} already exists. Replace it?"):
                return
        try:
            crop(target, device, messages.put)
        except Exception as error:
            messages.put(f"capture failed: {error}")
            return
        if engine.running and folder.get() == "snow":
            messages.put("press Stop, then Start to use the new image")

    tk.Button(row, text="Capture", command=capture).pack(side="left")

    output = tk.Text(window, width=55, height=15)
    output.pack(padx=10, pady=10)

    def show_messages():
        while not messages.empty():
            output.insert("end", messages.get() + "\n")
            output.see("end")
        if int(output.index("end-1c").split(".")[0]) > 500:
            output.delete("1.0", "100.0")
        window.after(100, show_messages)

    show_messages()
    window.mainloop()
    engine.stop()
