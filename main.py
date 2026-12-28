import argparse
import time

from bot import config


def run_without_window():
    from bot.engine import Engine
    engine = Engine(print)
    session = engine.start()
    print("press Ctrl+C to stop")
    try:
        while session.running:
            time.sleep(0.2)
    except KeyboardInterrupt:
        engine.stop()
        session.thread.join()


def open_window():
    from bot.server import run
    run()


def check():
    from bot.capture import check as show
    from bot.device import Device
    show(Device(config.load()))


COMMANDS = {"window": open_window, "run": run_without_window, "check": check}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Obelisk Bot")
    parser.add_argument("command", nargs="?", default="window", choices=COMMANDS,
                        help="window (default), run = no window, check = show what it recognises")
    try:
        COMMANDS[parser.parse_args().command]()
    except ModuleNotFoundError as error:
        if error.name not in ("cv2", "numpy"):
            raise
        raise SystemExit(f"{error.name} is missing. Run: python -m pip install -r requirements.txt")
    except (config.ConfigError, RuntimeError) as error:
        raise SystemExit(str(error))
