"""Shows how well each captured image matches what the bot sees right now."""
import cv2

from bot import config
from bot.device import Device

data = config.load()
device = Device(data["adb"], data["device"])
device.connect()
img = device.screen()
cv2.imwrite(str(config.ROOT / "screen.png"), img)

files = sorted((config.ROOT / "templates").glob("*/*.png"))
if not files:
    print("no images found in templates")
for file in files:
    template = cv2.imread(str(file))
    result = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    h, w = template.shape[:2]
    print(f"{file.parent.name}/{file.stem}: {score:.2f} at {x + w // 2},{y + h // 2} ({w}x{h})")
