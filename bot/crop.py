import cv2

from . import config
from .device import Device

TITLE = "Drag a box, then press Enter (c = cancel)"


def crop(name, device=None, log=print):
    if device is None:
        data = config.load()
        device = Device(data["adb"], data["device"])
    device.connect()
    img = device.screen()

    # Shrink large screens to fit the monitor. The box stays in real pixels.
    height, width = img.shape[:2]
    scale = min(1, 800 / height, 1400 / width)
    cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(TITLE, int(width * scale), int(height * scale))
    x, y, w, h = cv2.selectROI(TITLE, img, False)
    cv2.destroyAllWindows()

    if not (w and h):
        log("capture cancelled")
        return
    path = config.ROOT / "templates" / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    if cv2.imwrite(str(path), img[y:y + h, x:x + w]):
        log(f"saved {path}")
    else:
        log(f"could not save {path}")
