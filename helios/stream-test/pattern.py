"""Fills the screen with a picture that run.py can recognise in the decoded video.

Four coloured corners show that the picture is complete and the right way up. Eight cells count half seconds in binary,
so an old or frozen picture is noticed. A moving bar makes sure that every frame is different.
"""
import time
import tkinter

COLOURS = {"top left": (220, 40, 40), "top right": (40, 200, 40), "bottom left": (40, 40, 220), "bottom right": (220, 220, 220)}
CORNER = 0.2  # Size of a corner, as a part of the screen.
CELLS = 8
CELLS_TOP, CELLS_BOTTOM, CELLS_LEFT, CELLS_WIDTH = 0.25, 0.4, 0.1, 0.8


def main():
    window = tkinter.Tk()
    width, height = window.winfo_screenwidth(), window.winfo_screenheight()
    window.overrideredirect(True)
    window.geometry(f"{width}x{height}+0+0")
    window.attributes("-topmost", True)
    canvas = tkinter.Canvas(window, width=width, height=height, background="#606060", highlightthickness=0)
    canvas.pack()
    for name, colour in COLOURS.items():
        left = 0 if name.endswith("left") else width * (1 - CORNER)
        top = 0 if name.startswith("top") else height * (1 - CORNER)
        canvas.create_rectangle(left, top, left + width * CORNER, top + height * CORNER, fill="#%02x%02x%02x" % colour, width=0)
    step = width * CELLS_WIDTH / CELLS
    cells = [canvas.create_rectangle(width * CELLS_LEFT + i * step, height * CELLS_TOP, width * CELLS_LEFT + (i + 1) * step, height * CELLS_BOTTOM, width=0)
             for i in range(CELLS)]
    bar = canvas.create_rectangle(0, height * 0.6, width * 0.05, height * 0.7, fill="#ffcc00", width=0)

    def draw():
        now = time.monotonic()
        count = int(now * 2)
        for i, cell in enumerate(cells):
            canvas.itemconfigure(cell, fill="#ffffff" if count >> i & 1 else "#000000")
        left = now * 0.4 % 1 * width * 0.95
        canvas.coords(bar, left, height * 0.6, left + width * 0.05, height * 0.7)
        window.after(10, draw)

    draw()
    window.mainloop()


if __name__ == "__main__":
    main()
