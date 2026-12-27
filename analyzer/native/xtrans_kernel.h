// Interface between raw_develop.cpp and xtrans_kernel.cpp, which is compiled once per
// instruction set like develop_kernel.cpp.
#pragma once
#include <stdint.h>

enum { XT_TILE = 512, XT_DIRECTIONS = 8, XT_BORDER = 8 };
typedef uint16_t XtPlane[XT_TILE][XT_TILE];

struct XtransBuffers
{
  XtPlane rgb[XT_DIRECTIONS][3];
  int16_t lab[3][XT_TILE][XT_TILE];
  float derivative[XT_DIRECTIONS][XT_TILE][XT_TILE];
  uint8_t homogeneity[XT_DIRECTIONS][XT_TILE][XT_TILE];
};

struct XtransJob
{
  const uint16_t *mosaic; // height * width samples after white balance
  int height, width;
  int cfa[6][6]; // 0 red, 1 green, 2 blue
  // Offsets (row, column) from a pixel to the hexagon around it: green ones around a red or
  // blue pixel, and the reverse. Repeats every 3 pixels.
  int hexagon[3][3][8][2];
  int single_row, single_col; // a green pixel without green neighbours, modulo 3
  float xyz_cam[3][3], rgb_cam[3][3];
  const float *cbrt_lut; // 65,536 entries
  uint16_t *out; // height * width * 3
};

typedef void (*XtransTileFn)(const XtransJob &job, XtransBuffers &t, int top, int left);
void xtrans_tile_base(const XtransJob &job, XtransBuffers &t, int top, int left);
#ifdef KESTREL_HAVE_AVX2
void xtrans_tile_avx2(const XtransJob &job, XtransBuffers &t, int top, int left);
#endif
