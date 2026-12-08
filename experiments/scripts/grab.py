"""Save a full-resolution screenshot of the container's desktop (DISPLAY :1)."""
import sys
from PIL import ImageGrab
ImageGrab.grab(xdisplay=":1").save(sys.argv[1])
print("saved", sys.argv[1])
