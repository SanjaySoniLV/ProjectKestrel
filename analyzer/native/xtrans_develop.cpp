// C entry point for Fujifilm X-Trans files, used by kestrel_analyzer/raw_develop.py through
// ctypes. Returns 0 on success; the caller falls back to LibRaw otherwise.
#include "native_entry.h"
#include "parallel.h"
#include "xtrans_kernel.h"

#include <algorithm>
#include <atomic>
#include <memory>
#include <new>
#include <vector>

namespace
{
const int MAX_THREADS = 8; // each needs 25 MB of scratch space
const int STEP = XT_TILE - 2 * XT_BORDER;

XtransTileFn pick_kernel(bool allow_avx2)
{
#ifdef KESTREL_HAVE_AVX2
  if (allow_avx2 && cpu_has_avx2())
    return xtrans_tile_avx2;
#endif
  (void)allow_avx2;
  return xtrans_tile_base;
}

int colour_at(const XtransJob &job, int y, int x) { return job.cfa[(y + 6) % 6][(x + 6) % 6]; }

// Fills job.hexagon and job.single_* from job.cfa. False if that is not an X-Trans layout.
bool find_layout(XtransJob &job)
{
  static const int turn[12] = {1, 0, 0, 1, -1, 0, 0, -1, 1, 0, 0, 1};
  static const int around[2][16] = {{0, 1, 0, -1, 2, 0, -1, 0, 1, 1, 1, -1, 0, 0, 0, 0},
                                    {0, 1, 0, -2, 1, 0, -2, 0, 1, 1, -2, -2, 1, -1, -1, 1}};
  int count[3] = {0, 0, 0};
  for (auto &row : job.cfa)
    for (int c : row)
    {
      if (c < 0 || c > 2)
        return false;
      count[c]++;
    }
  if (count[0] != 8 || count[1] != 20 || count[2] != 8)
    return false;
  // The kernel steps through the greens assuming their layout repeats every 3 pixels. The pattern comes
  // from the file, so without this check a damaged one would send it outside its buffers.
  for (int row = 0; row < 6; row++)
    for (int col = 0; col < 6; col++)
      if ((job.cfa[row][col] == 1) != (job.cfa[row % 3][col % 3] == 1))
        return false;
  int found = 0;
  bool single = false;
  for (int row = 0; row < 3; row++)
    for (int col = 0; col < 3; col++)
      for (int ng = 0, d = 0; d < 10; d += 2)
      {
        const int g = colour_at(job, row, col) == 1;
        ng = colour_at(job, row + turn[d], col + turn[d + 2]) == 1 ? 0 : ng + 1;
        if (ng == 4)
        {
          job.single_row = row;
          job.single_col = col;
          single = true;
        }
        if (ng == g + 1)
        {
          found |= 1 << (row * 3 + col);
          for (int c = 0; c < 8; c++)
          {
            int *offset = job.hexagon[row][col][c ^ (g * 2 & d)];
            offset[0] = turn[d] * around[g][c * 2] + turn[d + 1] * around[g][c * 2 + 1];
            offset[1] = turn[d + 2] * around[g][c * 2] + turn[d + 3] * around[g][c * 2 + 1];
          }
        }
      }
  // The solitary greens need a red or blue pixel on each side.
  return found == 0x1ff && single && colour_at(job, job.single_row, job.single_col) == 1 &&
         colour_at(job, job.single_row, job.single_col + 1) != 1;
}

// The frame the tiles cannot reach: average the 3x3 neighbourhood, as LibRaw does.
void develop_border_pixel(const XtransJob &job, int y, int x)
{
  unsigned sum[3] = {0, 0, 0}, n[3] = {0, 0, 0};
  for (int v = std::max(0, y - 1); v <= std::min(job.height - 1, y + 1); v++)
    for (int u = std::max(0, x - 1); u <= std::min(job.width - 1, x + 1); u++)
    {
      sum[colour_at(job, v, u)] += job.mosaic[int64_t(v) * job.width + u];
      n[colour_at(job, v, u)]++;
    }
  float c[3];
  for (int k = 0; k < 3; k++)
    c[k] = float(n[k] ? sum[k] / n[k] : 0);
  c[colour_at(job, y, x)] = float(job.mosaic[int64_t(y) * job.width + x]);
  uint16_t *dst = job.out + (int64_t(y) * job.width + x) * 3;
  for (int k = 0; k < 3; k++)
    dst[k] = uint16_t(matrix_row(job.rgb_cam[k], c[0], c[1], c[2]));
}
} // namespace

// X-Trans samples to linear 16-bit sRGB. pattern, black and scale are 6x6.
EXPORT int kestrel_develop_xtrans(const uint16_t *raw, int height, int width, int stride, const int32_t *pattern,
                                  const float *black, const float *scale, const float *xyz_cam, const float *rgb_cam,
                                  uint16_t *out, int threads, int use_avx2)
{
  if (!raw || !out || height < XT_TILE || width < XT_TILE || stride < width)
    return BAD_ARGUMENT;
  try
  {
    XtransJob job;
    job.height = height;
    job.width = width;
    job.cbrt_lut = cbrt_lut();
    job.out = out;
    for (int k = 0; k < 36; k++)
      job.cfa[k / 6][k % 6] = pattern[k];
    for (int k = 0; k < 9; k++)
    {
      job.xyz_cam[k / 3][k % 3] = xyz_cam[k];
      job.rgb_cam[k / 3][k % 3] = rgb_cam[k];
    }
    if (!find_layout(job))
      return BAD_ARGUMENT;
    const std::unique_ptr<uint16_t[]> mosaic(new uint16_t[size_t(height) * width]);
    parallel_for(height, threads, [&](int y) {
      const uint16_t *src = raw + int64_t(y) * stride;
      uint16_t *dst = mosaic.get() + int64_t(y) * width;
      for (int x = 0; x < width; x++)
      {
        const int k = y % 6 * 6 + x % 6;
        const float s = float(src[x]) - black[k];
        dst[x] = uint16_t(s > 0 ? std::min(s * scale[k], 65535.f) : 0.f);
      }
    });
    job.mosaic = mosaic.get();

    std::vector<int> tiles; // top, left
    for (int top = 3; top < height - 19; top += STEP)
      for (int left = 3; left < width - 19; left += STEP)
        tiles.insert(tiles.end(), {top, left});
    const int count = int(tiles.size() / 2), workers = std::min({threads, MAX_THREADS, count});
    const XtransTileFn develop_tile = pick_kernel(use_avx2 != 0);
    std::atomic<bool> failed(false);
    std::atomic<int> next(0);
    parallel_for(workers, workers, [&](int) {
      const std::unique_ptr<char[]> scratch(new (std::nothrow) char[sizeof(XtransBuffers) + 64]);
      if (!scratch)
      {
        failed = true;
        return;
      }
      const uintptr_t aligned = (reinterpret_cast<uintptr_t>(scratch.get()) + 63) & ~uintptr_t(63);
      for (int i; (i = next.fetch_add(1)) < count;)
        develop_tile(job, *reinterpret_cast<XtransBuffers *>(aligned), tiles[2 * i], tiles[2 * i + 1]);
    });
    for (int y = 0; y < height; y++)
      for (int x = 0; x < width; x++)
      {
        if (x == XT_BORDER && y >= XT_BORDER && y < height - XT_BORDER)
          x = width - XT_BORDER;
        develop_border_pixel(job, y, x);
      }
    return failed ? OUT_OF_MEMORY : OK;
  }
  catch (...) // C++ exceptions must not cross into Python
  {
    return OUT_OF_MEMORY;
  }
}
