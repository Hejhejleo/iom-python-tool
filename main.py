import sys

if len(sys.argv) == 3 and sys.argv[1] == "crop":
    from bot.crop import crop
    crop(sys.argv[2])
else:
    from bot.gui import run
    run()
