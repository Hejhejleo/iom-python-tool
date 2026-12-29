"""The two kinds of lines in the log.

log("...") is for what everyone wants to read: what the bot is doing, and what stopped it.
log(Detail("...")) is for finding out why, such as every tap and how alike a picture was.
"""


class Detail(str):
    """A line that the window shows apart from the others, under Details."""
