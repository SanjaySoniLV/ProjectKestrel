// Interface between raw_develop.cpp and develop_kernel.cpp, which is compiled
// once per instruction set (see tools/build_native.py).
#pragma once
#include <stdint.h>

enum { TILE_H = 64, TILE_W = 256, MARGIN = 6, BUF_H = TILE_H + 2 * MARGIN, BUF_W = TILE_W + 2 * MARGIN };
typedef int32_t Plane[BUF_H][BUF_W];

// Index [2] is the interpolation direction: 0 horizontal, 1 vertical.
struct TileBuffers
{
  Plane bayer, green[2], red[2], blue[2], labL[2], labA[2], labB[2], homogeneity[2];
};

struct DevelopJob
{
  const uint16_t *raw; // visible sensor area
  int height, width, stride; // stride in samples
  int pattern[2][2]; // 0 red, 1 green, 2 blue, 3 second green
  float black[2][2], scale[2][2];
  float xyz_cam[3][3], rgb_cam[3][3];
  const float *cbrt_lut; // 65,536 entries
  uint16_t *out; // height * width * 3
};

typedef void (*DevelopTileFn)(const DevelopJob &job, TileBuffers &t, int y0, int x0);
void develop_tile_base(const DevelopJob &job, TileBuffers &t, int y0, int x0);
#ifdef KESTREL_HAVE_AVX2
void develop_tile_avx2(const DevelopJob &job, TileBuffers &t, int y0, int x0);
#endif
