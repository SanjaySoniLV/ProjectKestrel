// Demosaicing of one tile of a Fujifilm X-Trans sensor with Frank Markesteijn's algorithm
// (three passes, eight directions), followed by the camera-to-sRGB matrix.
//
// The arithmetic follows LibRaw's xtrans_interpolate step for step, including its integer
// truncation, tile size and tile overlap, so results match LibRaw's.
// Adapted from LibRaw 0.22 (C) LibRaw LLC, used under LGPL-2.1.
//
// Compiled once per instruction set with XTRANS_TILE naming the entry point. Keep it free
// of standard-library templates, for the reason given in develop_kernel.cpp.
#include "xtrans_kernel.h"
#include "kernel_math.h"
#include <string.h>

enum { T = XT_TILE };

namespace
{
struct Tile
{
  int top, left, rows, cols;
  // All bits set where a pixel has this colour. By tile row modulo 6, colour and tile column.
  i32 is_colour[6][3][T];
};

} // namespace

// Most steps compute whole rows and then keep the pixels that need the value, because that
// vectorises. They only read pixels that the same step does not write.
static void keep_where(const i32 *mask, const i32 *value, uint16_t *dst, int from, int to)
{
  for (int x = from; x < to; x++)
    dst[x] = uint16_t((value[x] & mask[x]) | (dst[x] & ~mask[x]));
}

static void load(const XtransJob &job, const Tile &v, XtransBuffers &t)
{
  for (int y = 0; y < v.rows; y++)
  {
    const uint16_t *src = job.mosaic + int64_t(v.top + y) * job.width + v.left;
    for (int c = 0; c < 3; c++)
      for (int x = 0; x < v.cols; x++)
        t.rgb[0][c][y][x] = uint16_t(src[x] & v.is_colour[y % 6][c][x]);
  }
  for (int d = 1; d < 4; d++)
    memcpy(t.rgb[d], t.rgb[0], sizeof t.rgb[0]);
}

// Mark the red and blue pixels of row y whose column is `col` modulo 3, which share one
// hexagon. False if that column is green.
static bool select_column(const XtransJob &job, const Tile &v, int y, int col, i32 *mask)
{
  if (job.cfa[(v.top + y) % 6][col] == 1)
    return false;
  for (int x = 0; x < v.cols; x++)
    mask[x] = -i32((v.left + x) % 3 == col);
  return true;
}

// The six greens around a red or blue pixel bound what its own green can be.
static void bound_green(const XtransJob &job, const int (*hex)[2], const uint16_t *p, int from, int to, i32 *low,
                        i32 *high)
{
  for (int x = from; x < to; x++)
  {
    low[x] = 65535;
    high[x] = 0;
  }
  for (int k = 0; k < 6; k++)
  {
    const uint16_t *near = p + hex[k][0] * job.width + hex[k][1];
    for (int x = from; x < to; x++)
    {
      low[x] = imin(low[x], near[x]);
      high[x] = imax(high[x], near[x]);
    }
  }
}

// Interpolate green horizontally, vertically and along both diagonals.
static void first_green(const XtransJob &job, const Tile &v, XtransBuffers &t)
{
  for (int y = 0; y < v.rows; y++)
  {
    const int flip = (v.top + y - job.single_row) % 3 == 0;
    const uint16_t *p = job.mosaic + int64_t(v.top + y) * job.width + v.left;
    for (int col = 0; col < 3; col++)
    {
      i32 mask[T], low[T], high[T], value[4][T];
      if (!select_column(job, v, y, col, mask))
        continue;
      const int(*hex)[2] = job.hexagon[(v.top + y) % 3][col];
      bound_green(job, hex, p, 0, v.cols, low, high);
      int h[6];
      for (int k = 0; k < 6; k++)
        h[k] = hex[k][0] * job.width + hex[k][1];
      const uint16_t *a = p + h[0], *b = p + h[1], *a2 = p + 2 * h[0], *b2 = p + 2 * h[1];
      const uint16_t *c = p + h[2], *c1 = p - h[2], *e = p + h[3];
      for (int x = 0; x < v.cols; x++)
      {
        value[0][x] = 174 * (b[x] + a[x]) - 46 * (b2[x] + a2[x]);
        value[1][x] = 223 * e[x] + c[x] * 33 + 92 * (p[x] - c1[x]);
      }
      for (int k = 2; k < 4; k++)
      {
        const int s = h[2 + k];
        const uint16_t *f = p + s, *f2 = p - 2 * s, *f3 = p + 3 * s, *f4 = p - 3 * s;
        for (int x = 0; x < v.cols; x++)
          value[k][x] = 164 * f[x] + 92 * f2[x] + 33 * (2 * p[x] - f3[x] - f4[x]);
      }
      for (int k = 0; k < 4; k++)
      {
        for (int x = 0; x < v.cols; x++)
          value[k][x] = imax(low[x], imin(value[k][x] >> 8, high[x]));
        keep_where(mask, value[k], t.rgb[k ^ flip][1][y], 0, v.cols);
      }
    }
  }
}

// Recalculate green from the interpolated values of closer pixels.
static void refine_green(const XtransJob &job, const Tile &v, XtPlane (*rgb)[3])
{
  for (int y = 2; y < v.rows - 2; y++)
  {
    const int flip = (v.top + y - job.single_row) % 3 == 0;
    const i32 *is_red = v.is_colour[y % 6][0];
    for (int col = 0; col < 3; col++)
    {
      i32 mask[T], low[T], high[T], value[T];
      if (!select_column(job, v, y, col, mask))
        continue;
      const int(*hex)[2] = job.hexagon[(v.top + y) % 3][col];
      bound_green(job, hex, job.mosaic + int64_t(v.top + y) * job.width + v.left, 2, v.cols - 2, low, high);
      for (int k = 3; k < 6; k++)
      {
        const int d = (k - 2) ^ flip, h = hex[k][0] * T + hex[k][1];
        const uint16_t *g = rgb[d][1][y], *r = rgb[d][0][y], *b = rgb[d][2][y];
        for (int x = 2; x < v.cols - 2; x++)
        {
          const i32 red = 3 * r[x] - r[x - 2 * h] - 2 * r[x + h], blue = 3 * b[x] - b[x - 2 * h] - 2 * b[x + h];
          const i32 sum = g[x - 2 * h] + 2 * g[x + h] + ((red & is_red[x]) | (blue & ~is_red[x]));
          value[x] = imax(low[x], imin(sum / 3, high[x]));
        }
        keep_where(mask, value, rgb[d][1][y], 2, v.cols - 2);
      }
    }
  }
}

// Red and blue for solitary green pixels.
static void colour_single_greens(const XtransJob &job, const Tile &v, XtPlane (*rgb)[3])
{
  const int y0 = (v.top - job.single_row + 4) / 3 * 3 + job.single_row - v.top;
  const int x0 = (v.left - job.single_col + 4) / 3 * 3 + job.single_col - v.left;
  for (int y = y0; y < v.rows - 2; y += 3)
    for (int x = x0; x < v.cols - 2; x += 3)
    {
      i32 value[3][6];
      float difference[6] = {0, 0, 0, 0, 0, 0};
      int h = job.cfa[(v.top + y) % 6][(v.left + x + 1) % 6], step = 1, dir = 0;
      for (int d = 0; d < 6; d++, step ^= T ^ 1, h ^= 2)
      {
        const uint16_t *g = &rgb[dir][1][y][x];
        for (int k = 0; k < 2; k++, h ^= 2)
        {
          const int s = step << k;
          const uint16_t *c = &rgb[dir][h][y][x];
          const i32 bend = 2 * g[0] - g[s] - g[-s];
          value[h][d] = bend + c[s] + c[-s];
          if (d > 1)
          {
            const float slope = float(g[s]) - float(g[-s]) - float(c[s]) + float(c[-s]);
            difference[d] += slope * slope + float(bend) * float(bend);
          }
        }
        if (d > 1 && (d & 1) && difference[d - 1] < difference[d])
          for (int c = 0; c < 3; c += 2)
            value[c][d] = value[c][d - 1];
        if (d < 2 || (d & 1))
        {
          for (int c = 0; c < 3; c += 2)
            rgb[dir][c][y][x] = uint16_t(clip16(value[c][d] / 2));
          dir++;
        }
      }
    }
}

// Red for blue pixels and the reverse.
static void swap_red_blue(const XtransJob &job, const Tile &v, XtPlane (*rgb)[3])
{
  for (int y = 3; y < v.rows - 3; y++)
  {
    const int near = (v.top + y - job.single_row) % 3 ? T : 1;
    const int far = 3 * (near ^ T ^ 1);
    for (int f = 0; f < 3; f += 2)
    {
      i32 value[T];
      for (int d = 0; d < 4; d++)
      {
        const uint16_t *g = rgb[d][1][y], *c = rgb[d][f][y];
        const i32 always_near = -i32(d > 1 || ((d ^ near) & 1));
        for (int x = 3; x < v.cols - 3; x++)
        {
          const i32 across = c[x + near] + c[x - near] + 2 * g[x] - g[x + near] - g[x - near];
          const i32 along = c[x + far] + c[x - far] + 2 * g[x] - g[x + far] - g[x - far];
          const i32 is_near = always_near | -i32(iabs(g[x] - g[x + near]) + iabs(g[x] - g[x - near]) <
                                                 2 * (iabs(g[x] - g[x + far]) + iabs(g[x] - g[x - far])));
          value[x] = clip16(((across & is_near) | (along & ~is_near)) / 2);
        }
        keep_where(v.is_colour[y % 6][2 - f], value, rgb[d][f][y], 3, v.cols - 3);
      }
    }
  }
}

// Red and blue for 2x2 blocks of green.
static void colour_green_blocks(const XtransJob &job, const Tile &v, XtPlane (*rgb)[3])
{
  for (int y = 2; y < v.rows - 2; y++)
  {
    if ((v.top + y - job.single_row) % 3 == 0)
      continue;
    for (int col = 0; col < 3; col++)
    {
      if (col == job.single_col)
        continue;
      i32 mask[T], value[T];
      for (int x = 2; x < v.cols - 2; x++)
        mask[x] = -i32((v.left + x) % 3 == col);
      const int(*hex)[2] = job.hexagon[(v.top + y) % 3][col];
      for (int d = 0; d < 4; d++)
      {
        const int a = hex[2 * d][0] * T + hex[2 * d][1], b = hex[2 * d + 1][0] * T + hex[2 * d + 1][1];
        const uint16_t *g = rgb[d][1][y];
        for (int k = 0; k < 3; k += 2)
        {
          const uint16_t *c = rgb[d][k][y];
          if (a + b)
            for (int x = 2; x < v.cols - 2; x++)
              value[x] = clip16((3 * g[x] - 2 * g[x + a] - g[x + b] + 2 * c[x + a] + c[x + b]) / 3);
          else
            for (int x = 2; x < v.cols - 2; x++)
              value[x] = clip16((2 * g[x] - g[x + a] - g[x + b] + c[x + a] + c[x + b]) / 2);
          keep_where(mask, value, rgb[d][k][y], 2, v.cols - 2);
        }
      }
    }
  }
}

static void differentiate(const XtransJob &job, const Tile &v, XtransBuffers &t, int d)
{
  for (int y = 2; y < v.rows - 2; y++)
  {
    const uint16_t *r = t.rgb[d][0][y], *g = t.rgb[d][1][y], *b = t.rgb[d][2][y];
    for (int x = 2; x < v.cols - 2; x++)
    {
      i32 L, A, B;
      to_lab(job.cbrt_lut, job.xyz_cam, float(r[x]), float(g[x]), float(b[x]), &L, &A, &B);
      t.lab[0][y][x] = int16_t(L);
      t.lab[1][y][x] = int16_t(A);
      t.lab[2][y][x] = int16_t(B);
    }
  }
  static const int steps[4] = {1, T, T + 1, T - 1};
  const int s = steps[d & 3];
  for (int y = 3; y < v.rows - 3; y++)
  {
    const int16_t *L = t.lab[0][y], *A = t.lab[1][y], *B = t.lab[2][y];
    float *out = t.derivative[d][y];
    for (int x = 3; x < v.cols - 3; x++)
    {
      const i32 l = 2 * L[x] - L[x + s] - L[x - s];
      const i32 a = 2 * A[x] - A[x + s] - A[x - s] + l * 500 / 232;
      const i32 b = 2 * B[x] - B[x + s] - B[x - s] - l * 500 / 580;
      out[x] = float(i32(sqr(l) + sqr(a) + sqr(b)));
    }
  }
}

// For each direction, count the pixels of the 3x3 neighbourhood that change little.
static void measure_homogeneity(const Tile &v, XtransBuffers &t)
{
  memset(t.homogeneity, 0, sizeof t.homogeneity);
  for (int y = 4; y < v.rows - 4; y++)
  {
    float threshold[T];
    memcpy(threshold, t.derivative[0][y], sizeof threshold);
    for (int d = 1; d < XT_DIRECTIONS; d++)
      for (int x = 4; x < v.cols - 4; x++)
        threshold[x] = threshold[x] > t.derivative[d][y][x] ? t.derivative[d][y][x] : threshold[x];
    for (int x = 4; x < v.cols - 4; x++)
      threshold[x] *= 8;
    for (int d = 0; d < XT_DIRECTIONS; d++)
    {
      i32 count[T];
      memset(count, 0, sizeof count);
      for (int dy = -1; dy <= 1; dy++)
      {
        const float *p = t.derivative[d][y + dy];
        for (int x = 4; x < v.cols - 4; x++)
          count[x] += (p[x - 1] <= threshold[x]) + (p[x] <= threshold[x]) + (p[x + 1] <= threshold[x]);
      }
      uint8_t *out = t.homogeneity[d][y];
      for (int x = 4; x < v.cols - 4; x++)
        out[x] = uint8_t(count[x]);
    }
  }
}

// Average the most homogeneous directions and convert the result to linear sRGB.
static void write_output(const XtransJob &job, const Tile &v, XtransBuffers &t)
{
  const int rows = job.height - v.top < T + 4 ? job.height - v.top + 2 : v.rows;
  const int cols = job.width - v.left < T + 4 ? job.width - v.left + 2 : v.cols;
  const int x0 = imin(v.left, 8), x1 = cols - 8;
  for (int y = imin(v.top, 8); y < rows - 8; y++)
  {
    i32 score[XT_DIRECTIONS][T], best[T];
    for (int d = 0; d < XT_DIRECTIONS; d++)
    {
      i32 column[T];
      memset(column, 0, sizeof column);
      for (int dy = -2; dy <= 2; dy++)
        for (int x = x0 - 2; x < x1 + 2; x++)
          column[x] += t.homogeneity[d][y + dy][x];
      for (int x = x0; x < x1; x++)
        score[d][x] = column[x - 2] + column[x - 1] + column[x] + column[x + 1] + column[x + 2];
    }
    memset(best, 0, sizeof best);
    for (int d = 0; d < 4; d++)
      for (int x = x0; x < x1; x++)
      {
        const i32 a = score[d][x], b = score[d + 4][x];
        score[d][x] = a < b ? 0 : a;
        score[d + 4][x] = a > b ? 0 : b;
        best[x] = imax(best[x], imax(a, b));
      }
    for (int x = x0; x < x1; x++)
      best[x] -= best[x] >> 3;
    i32 sum[3][T], count[T];
    memset(sum, 0, sizeof sum);
    memset(count, 0, sizeof count);
    for (int d = 0; d < XT_DIRECTIONS; d++)
    {
      const uint16_t *r = t.rgb[d][0][y], *g = t.rgb[d][1][y], *b = t.rgb[d][2][y];
      for (int x = x0; x < x1; x++)
      {
        const i32 mask = -i32(score[d][x] >= best[x]);
        sum[0][x] += r[x] & mask;
        sum[1][x] += g[x] & mask;
        sum[2][x] += b[x] & mask;
        count[x] -= mask;
      }
    }
    uint16_t *dst = job.out + (int64_t(v.top + y) * job.width + v.left) * 3;
    for (int x = x0; x < x1; x++)
    {
      // Exact: the sums are below 2^24 and at most eight values are averaged.
      const float n = float(count[x]);
      const float r = float(i32(float(sum[0][x]) / n)), g = float(i32(float(sum[1][x]) / n));
      const float b = float(i32(float(sum[2][x]) / n));
      dst[3 * x] = uint16_t(matrix_row(job.rgb_cam[0], r, g, b));
      dst[3 * x + 1] = uint16_t(matrix_row(job.rgb_cam[1], r, g, b));
      dst[3 * x + 2] = uint16_t(matrix_row(job.rgb_cam[2], r, g, b));
    }
  }
}

void XTRANS_TILE(const XtransJob &job, XtransBuffers &t, int top, int left)
{
  Tile v;
  v.top = top;
  v.left = left;
  v.rows = imin(top + T, job.height - 3) - top;
  v.cols = imin(left + T, job.width - 3) - left;
  for (int y = 0; y < 6; y++)
    for (int c = 0; c < 3; c++)
      for (int x = 0; x < v.cols; x++)
        v.is_colour[y][c][x] = -i32(job.cfa[(top + y) % 6][(left + x) % 6] == c);
  load(job, v, t);
  first_green(job, v, t);
  for (int pass = 0; pass < 3; pass++)
  {
    // The first pass fills directions 0 to 3. The others refine a copy of them in 4 to 7.
    if (pass == 1)
      memcpy(t.rgb[4], t.rgb[0], 4 * sizeof t.rgb[0]);
    XtPlane(*rgb)[3] = pass ? t.rgb + 4 : t.rgb;
    if (pass)
      refine_green(job, v, rgb);
    colour_single_greens(job, v, rgb);
    swap_red_blue(job, v, rgb);
    colour_green_blocks(job, v, rgb);
  }
  for (int d = 0; d < XT_DIRECTIONS; d++)
    differentiate(job, v, t, d);
  measure_homogeneity(v, t);
  write_output(job, v, t);
}
