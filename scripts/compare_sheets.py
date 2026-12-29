"""Compare two silhouette sheets view by view.

blender -b --python-exit-code 1 -P compare_sheets.py -- --a /abs/sculpt_sil.png --b /abs/game_sil.png --out /abs/diff.png

Prints the overlap of each view (1.0 is identical) and writes a picture: grey where
both agree, red where only A is solid (lost), blue where only B is (gained).
"""
import argparse
import sys

import bpy
import numpy as np


def solid(path):
    image = bpy.data.images.load(path)
    width, height = image.size
    pixels = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    return pixels.reshape(height, width, 4)[..., 0] < 0.5


def main():
    parser = argparse.ArgumentParser()
    for name in ("--a", "--b", "--out"):
        parser.add_argument(name, required=True)
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    first, second = solid(options.a), solid(options.b)
    if first.shape != second.shape:
        raise SystemExit("Render both sheets at the same size")
    height, width = first.shape
    tile = width // 3
    for row in range(height // tile):
        for column in range(3):
            area = np.s_[height - (row + 1) * tile:height - row * tile, column * tile:(column + 1) * tile]
            both, either = (first[area] & second[area]).sum(), (first[area] | second[area]).sum()
            print(f"OVERLAP view {row * 3 + column + 1}: {both / max(either, 1):.4f}")
    picture = np.ones((height, width, 4), dtype=np.float32)
    picture[first & second] = (0.6, 0.6, 0.6, 1)
    picture[first & ~second] = (0.9, 0.1, 0.1, 1)
    picture[second & ~first] = (0.1, 0.2, 0.9, 1)
    image = bpy.data.images.new("difference", width, height)
    image.pixels.foreach_set(picture.ravel())
    image.filepath_raw, image.file_format = options.out, "PNG"
    image.save()


main()
