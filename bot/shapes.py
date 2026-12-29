"""Finds pictures with see-through parts, the same way as cv2.matchTemplate with a mask, but much faster.

OpenCV prepares the screenshot again for every picture. A collector looks for a falling thing at
dozens of angles, and that took most of the computer's time. Here it is prepared once.
"""
import cv2
import numpy as np

FLAT = 0.05  # less difference between pixels than this is a plain spot, where nothing can be found


class Searched:
    """A screenshot, or a part of one, ready to look for many pictures in it."""

    def __init__(self, img):
        self.height, self.width = img.shape[:2]
        self.size = cv2.getOptimalDFTSize(self.height), cv2.getOptimalDFTSize(self.width)
        img = img.astype(np.float32)
        img -= img.reshape(-1, 3).mean(axis=0)  # small numbers keep it exact
        self.colours = [self._to(img[:, :, n]) for n in range(3)]
        self.squares = self._to((img * img).sum(axis=2))

    def _to(self, values):
        room = np.zeros(self.size, np.float32)
        room[:values.shape[0], :values.shape[1]] = values
        return cv2.dft(room, nonzeroRows=values.shape[0])

    def _sums(self, one, other, height, width):
        """At every place: the sum of one times other, when other is put there."""
        back = cv2.dft(cv2.mulSpectrums(one, other, 0, conjB=True),
                       flags=cv2.DFT_INVERSE | cv2.DFT_SCALE | cv2.DFT_REAL_OUTPUT)
        return back[:self.height - height + 1, :self.width - width + 1]

    def match(self, picture, mask):
        """How alike every place is, -1 to 1, as TM_CCOEFF_NORMED does it."""
        height, width = picture.shape[:2]
        counts = (mask > 0).astype(np.float32)
        number = counts.sum()
        picture = picture.astype(np.float32)
        picture = (picture - (picture * counts[:, :, None]).sum(axis=(0, 1)) / number) * counts[:, :, None]
        counts = self._to(counts)
        alike = 0
        differs = self._sums(self.squares, counts, height, width).copy()
        for n, colour in enumerate(self.colours):
            alike = alike + self._sums(colour, self._to(picture[:, :, n]), height, width)
            total = self._sums(colour, counts, height, width)
            differs -= total * total / number
        plain = differs < FLAT * number * 3
        differs[plain] = 1
        result = alike / np.sqrt(differs * max(float((picture * picture).sum()), 1e-6))
        result[plain | (result > 1.01)] = -1
        return result
