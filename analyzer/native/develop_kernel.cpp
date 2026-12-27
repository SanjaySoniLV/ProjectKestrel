// Adaptive homogeneity-directed (AHD) demosaicing of one tile, plus white balance
// before it and the camera-to-sRGB matrix after it.
//
// The arithmetic follows LibRaw's scale_colors, ahd_interpolate and convert_to_rgb
// step for step, including its integer truncation, so results match LibRaw's.
// Adapted from LibRaw 0.22 (C) LibRaw LLC, used under LGPL-2.1; AHD is by
// Keigo Hirakawa, Thomas Parks and Paul Lee.
//
// This file is compiled once per instruction set with DEVELOP_TILE naming the entry
// point. Keep it free of standard-library templates: the linker keeps one copy of
// an inline function, and an AVX2 copy would crash older CPUs.
#include "develop_kernel.h"

typedef int32_t i32;
typedef uint32_t u32;

static inline i32 imin(i32 a, i32 b) { return a < b ? a : b; }
static inline i32 imax(i32 a, i32 b) { return a > b ? a : b; }
static inline u32 umin(u32 a, u32 b) { return a < b ? a : b; }
static inline u32 umax(u32 a, u32 b) { return a > b ? a : b; }
static inline i32 clip16(i32 v) { return v < 0 ? 0 : v > 65535 ? 65535 : v; }
static inline i32 iabs(i32 v) { return v < 0 ? -v : v; }
static inline u32 sqr(i32 v) { return u32(v) * u32(v); }
static inline i32 clamp_between(i32 v, i32 a, i32 b)
{
  const i32 lo = imin(a, b), hi = imax(a, b);
  return v < lo ? lo : v > hi ? hi : v;
}

namespace
{
// The tile plus its margin, clipped to the image. Per-column tables are indexed by
// the parity of the tile row.
struct TileView
{
  int top, left, rows, cols;
  i32 is_green[2][BUF_W], row_has_red[2];
  float black[2][BUF_W], scale[2][BUF_W];
};
} // namespace

static void load_bayer(const DevelopJob &job, const TileView &v, TileBuffers &t)
{
  for (int y = 0; y < v.rows; y++)
  {
    const uint16_t *src = job.raw + int64_t(v.top + y) * job.stride + v.left;
    const float *black = v.black[y & 1], *scale = v.scale[y & 1];
    i32 *dst = t.bayer[y];
    for (int x = 0; x < v.cols; x++)
    {
      float s = float(i32(src[x])) - black[x];
      s = s > 0 ? s * scale[x] : 0.f;
      dst[x] = s >= 65535.f ? 65535 : i32(s);
    }
  }
}

static void interpolate_green(const TileView &v, TileBuffers &t)
{
  for (int y = 2; y < v.rows - 2; y++)
  {
    const i32 *p = t.bayer[y], *up = t.bayer[y - 1], *up2 = t.bayer[y - 2];
    const i32 *down = t.bayer[y + 1], *down2 = t.bayer[y + 2], *is_green = v.is_green[y & 1];
    i32 *gh = t.green[0][y], *gv = t.green[1][y];
    for (int x = 2; x < v.cols - 2; x++)
    {
      const i32 h = ((p[x - 1] + p[x] + p[x + 1]) * 2 - p[x - 2] - p[x + 2]) >> 2;
      const i32 w = ((up[x] + p[x] + down[x]) * 2 - up2[x] - down2[x]) >> 2;
      gh[x] = is_green[x] ? p[x] : clamp_between(h, p[x - 1], p[x + 1]);
      gv[x] = is_green[x] ? p[x] : clamp_between(w, up[x], down[x]);
    }
  }
}

static void interpolate_red_blue(const TileView &v, TileBuffers &t, int dir)
{
  for (int y = 3; y < v.rows - 3; y++)
  {
    const i32 *p = t.bayer[y], *pu = t.bayer[y - 1], *pd = t.bayer[y + 1];
    const i32 *g = t.green[dir][y], *gu = t.green[dir][y - 1], *gd = t.green[dir][y + 1];
    const i32 *is_green = v.is_green[y & 1];
    const bool red_row = v.row_has_red[y & 1] != 0;
    i32 *own = red_row ? t.red[dir][y] : t.blue[dir][y];   // the colour sampled on this row
    i32 *other = red_row ? t.blue[dir][y] : t.red[dir][y];
    for (int x = 3; x < v.cols - 3; x++)
    {
      const i32 across = g[x] + ((p[x - 1] + p[x + 1] - g[x - 1] - g[x + 1]) >> 1);
      const i32 along = g[x] + ((pu[x] + pd[x] - gu[x] - gd[x]) >> 1);
      const i32 diagonal = g[x] + ((pu[x - 1] + pu[x + 1] + pd[x - 1] + pd[x + 1] - gu[x - 1] - gu[x + 1] -
                                    gd[x - 1] - gd[x + 1] + 1) >> 2);
      own[x] = is_green[x] ? clip16(across) : p[x];
      other[x] = is_green[x] ? clip16(along) : clip16(diagonal);
    }
  }
}

static void convert_to_lab(const DevelopJob &job, const TileView &v, TileBuffers &t, int dir)
{
  const float *lut = job.cbrt_lut;
  const float(*m)[3] = job.xyz_cam;
  for (int y = 3; y < v.rows - 3; y++)
  {
    const i32 *r = t.red[dir][y], *g = t.green[dir][y], *b = t.blue[dir][y];
    i32 *L = t.labL[dir][y], *A = t.labA[dir][y], *B = t.labB[dir][y];
    for (int x = 3; x < v.cols - 3; x++)
    {
      const float fr = float(r[x]), fg = float(g[x]), fb = float(b[x]);
      const float cx = lut[clip16(i32(0.5f + m[0][0] * fr + m[0][1] * fg + m[0][2] * fb))];
      const float cy = lut[clip16(i32(0.5f + m[1][0] * fr + m[1][1] * fg + m[1][2] * fb))];
      const float cz = lut[clip16(i32(0.5f + m[2][0] * fr + m[2][1] * fg + m[2][2] * fb))];
      // LibRaw stores these as short, so very saturated colours wrap.
      L[x] = int16_t(i32(64 * (116 * cy - 16)));
      A[x] = int16_t(i32(64 * 500 * (cx - cy)));
      B[x] = int16_t(i32(64 * 200 * (cy - cz)));
    }
  }
}

// Count, for each direction, how many of the 4 neighbours look like the centre pixel.
static void measure_homogeneity(const TileView &v, TileBuffers &t)
{
  for (int y = 4; y < v.rows - 4; y++)
  {
    i32 dl[2][4][BUF_W];
    u32 dab[2][4][BUF_W];
    for (int d = 0; d < 2; d++)
      for (int n = 0; n < 4; n++)
      {
        const int ny = n < 2 ? y : n == 2 ? y - 1 : y + 1, nx = n == 0 ? -1 : n == 1 ? 1 : 0;
        const i32 *L = t.labL[d][y], *A = t.labA[d][y], *B = t.labB[d][y];
        const i32 *Ln = t.labL[d][ny] + nx, *An = t.labA[d][ny] + nx, *Bn = t.labB[d][ny] + nx;
        i32 *l = dl[d][n];
        u32 *ab = dab[d][n];
        for (int x = 4; x < v.cols - 4; x++)
        {
          l[x] = iabs(L[x] - Ln[x]);
          ab[x] = sqr(A[x] - An[x]) + sqr(B[x] - Bn[x]);
        }
      }
    i32 *h0 = t.homogeneity[0][y], *h1 = t.homogeneity[1][y];
    for (int x = 4; x < v.cols - 4; x++)
    {
      const i32 l = imin(imax(dl[0][0][x], dl[0][1][x]), imax(dl[1][2][x], dl[1][3][x]));
      const u32 ab = umin(umax(dab[0][0][x], dab[0][1][x]), umax(dab[1][2][x], dab[1][3][x]));
      h0[x] = ((dl[0][0][x] <= l) & (dab[0][0][x] <= ab)) + ((dl[0][1][x] <= l) & (dab[0][1][x] <= ab)) +
              ((dl[0][2][x] <= l) & (dab[0][2][x] <= ab)) + ((dl[0][3][x] <= l) & (dab[0][3][x] <= ab));
      h1[x] = ((dl[1][0][x] <= l) & (dab[1][0][x] <= ab)) + ((dl[1][1][x] <= l) & (dab[1][1][x] <= ab)) +
              ((dl[1][2][x] <= l) & (dab[1][2][x] <= ab)) + ((dl[1][3][x] <= l) & (dab[1][3][x] <= ab));
    }
  }
}

static inline float pick(i32 score_h, i32 score_v, i32 h, i32 v)
{
  return float(score_v > score_h ? v : score_h > score_v ? h : (h + v) >> 1);
}

// Take each pixel from the more homogeneous direction and convert it to linear sRGB.
static void write_output(const DevelopJob &job, const TileView &v, const TileBuffers &t, int y0, int x0)
{
  // The outermost 5 image pixels have no full neighbourhood; the caller fills them.
  const int y_begin = imax(5, y0 - v.top), y_end = imin(v.rows - 5, y0 - v.top + TILE_H);
  const int x_begin = imax(5, x0 - v.left), x_end = imin(v.cols - 5, x0 - v.left + TILE_W);
  const float(*m)[3] = job.rgb_cam;
  for (int y = y_begin; y < y_end; y++)
  {
    i32 sum[2][BUF_W], rgb[3][BUF_W];
    for (int d = 0; d < 2; d++)
    {
      const i32 *a = t.homogeneity[d][y - 1], *b = t.homogeneity[d][y], *c = t.homogeneity[d][y + 1];
      for (int x = 4; x < v.cols - 4; x++)
        sum[d][x] = a[x] + b[x] + c[x];
    }
    const i32 *rh = t.red[0][y], *rv = t.red[1][y], *gh = t.green[0][y], *gv = t.green[1][y];
    const i32 *bh = t.blue[0][y], *bv = t.blue[1][y];
    for (int x = x_begin; x < x_end; x++)
    {
      const i32 sh = sum[0][x - 1] + sum[0][x] + sum[0][x + 1], sv = sum[1][x - 1] + sum[1][x] + sum[1][x + 1];
      const float r = pick(sh, sv, rh[x], rv[x]), g = pick(sh, sv, gh[x], gv[x]), b = pick(sh, sv, bh[x], bv[x]);
      rgb[0][x] = clip16(i32(m[0][0] * r + m[0][1] * g + m[0][2] * b));
      rgb[1][x] = clip16(i32(m[1][0] * r + m[1][1] * g + m[1][2] * b));
      rgb[2][x] = clip16(i32(m[2][0] * r + m[2][1] * g + m[2][2] * b));
    }
    uint16_t *dst = job.out + (int64_t(v.top + y) * job.width + v.left) * 3;
    for (int x = x_begin; x < x_end; x++)
    {
      dst[3 * x] = uint16_t(rgb[0][x]);
      dst[3 * x + 1] = uint16_t(rgb[1][x]);
      dst[3 * x + 2] = uint16_t(rgb[2][x]);
    }
  }
}

void DEVELOP_TILE(const DevelopJob &job, TileBuffers &t, int y0, int x0)
{
  TileView v;
  v.top = imax(0, y0 - MARGIN);
  v.left = imax(0, x0 - MARGIN);
  v.rows = imin(job.height, y0 + TILE_H + MARGIN) - v.top;
  v.cols = imin(job.width, x0 + TILE_W + MARGIN) - v.left;
  for (int k = 0; k < 2; k++)
  {
    const int y = (v.top + k) & 1;
    v.row_has_red[k] = job.pattern[y][0] == 0 || job.pattern[y][1] == 0;
    for (int x = 0; x < v.cols; x++)
    {
      const int sx = (v.left + x) & 1;
      v.is_green[k][x] = job.pattern[y][sx] & 1;
      v.black[k][x] = job.black[y][sx];
      v.scale[k][x] = job.scale[y][sx];
    }
  }
  load_bayer(job, v, t);
  interpolate_green(v, t);
  for (int dir = 0; dir < 2; dir++)
  {
    interpolate_red_blue(v, t, dir);
    convert_to_lab(job, v, t, dir);
  }
  measure_homogeneity(v, t);
  write_output(job, v, t, y0, x0);
}
