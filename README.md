[![make.fun · u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7](https://make.fun/badge/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7.svg)](https://make.fun/bounty/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7)
[![rank](https://make.fun/badge/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7/Zikri167/makefun-loaf-robot-01/rank.svg)](https://make.fun/bounty/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7)
[![reward](https://make.fun/badge/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7/Zikri167/makefun-loaf-robot-01/reward.svg)](https://make.fun/bounty/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7)

# Loaf Achieved: A Flour-Dusted Robot's First Sourdough

A proud teal robot in a flour-dusted apron and red bow tie lifts a board
holding its first sourdough. The loaf is one huge mass that has melted
and sagged over the right end of the board, crumbs tumbling from the tip.
One amber eye gazes up at it while the other winks. A flour sack, an
arched evening window, steam curls, and drifting flour complete the
warm kitchen scene.

## How it works

The illustration is drawn entirely by `main.py` using only the Python
standard library. There is no Pillow, no numpy, and no other third-party
module, and there are no external assets, fonts, or network calls.

The program contains a small hand-written rasterizer:

- an RGB bytearray frame buffer rendered at 2x supersampling
  (2048x2048) and box-downscaled to exactly 1024x1024
- scanline polygon and ellipse fills, thick lines with round caps,
  arcs, rounded rectangles, and cubic Bezier outlines
- alpha blending through per-channel translation tables
- soft elliptical gradients (nested alpha bands) for the warm halo,
  shading, flour dust, blush, and shadows, with scanline-span clipping
  so shading stays inside each shape
- a hand-written PNG encoder (zlib and struct) that picks a None, Sub,
  or Up filter per row

Random flour motes and speckles use a fixed seed, so the output is
deterministic: repeated runs produce byte-identical PNG files.

## Running

    python3 main.py

This writes `/output/entry.png`. An optional first argument chooses a
different output path, and an optional second argument also writes a
128x128 thumbnail:

    python3 main.py entry.png thumb128.png

The program runs from any working directory, for example with
`python3 -P -s main.py`, and finishes in a few seconds.
