// C entry points used by kestrel_analyzer/raw_develop.py through ctypes.
// Every function returns 0 on success; the caller falls back to LibRaw otherwise.
#include "develop_kernel.h"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <new>
#include <thread>
#include <vector>

#if defined(_WIN32)
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif

#if defined(KESTREL_HAVE_AVX2) && defined(_MSC_VER)
#include <immintrin.h>
#include <intrin.h>
#endif

namespace
{
enum { OK = 0, BAD_ARGUMENT = 1, OUT_OF_MEMORY = 2 };
const int VALUES = 65536;

bool cpu_has_avx2()
{
#if !defined(KESTREL_HAVE_AVX2)
  return false;
#elif defined(_MSC_VER)
  int r[4];
  __cpuid(r, 0);
  if (r[0] < 7)
    return false;
  __cpuid(r, 1);
  if (!(r[2] & (1 << 27)) || (_xgetbv(0) & 6) != 6) // the OS must save AVX registers
    return false;
  __cpuidex(r, 7, 0);
  return (r[1] & (1 << 5)) != 0;
#else
  return __builtin_cpu_supports("avx2");
#endif
}

DevelopTileFn pick_kernel()
{
#ifdef KESTREL_HAVE_AVX2
  if (cpu_has_avx2())
    return develop_tile_avx2;
#endif
  return develop_tile_base;
}

// Run work(index) for 0..count-1 on up to `threads` threads. If the system refuses
// a thread, the ones already running finish the work.
template <class Work> void parallel_for(int count, int threads, const Work &work)
{
  std::atomic<int> next(0);
  auto loop = [&] {
    for (int i; (i = next.fetch_add(1)) < count;)
      work(i);
  };
  std::vector<std::thread> pool;
  try
  {
    for (int i = 1; i < std::min(threads, count); i++)
      pool.emplace_back(loop);
  }
  catch (...)
  {
  }
  loop();
  for (auto &t : pool)
    t.join();
}

const float *cbrt_lut()
{
  static const std::vector<float> lut = [] {
    std::vector<float> v(VALUES);
    for (int i = 0; i < VALUES; i++)
    {
      const float r = i / 65535.0f;
      v[i] = r > 0.008856f ? float(std::pow(double(r), double(1.f / 3.0f))) : 7.787f * r + 16.f / 116.0f;
    }
    return v;
  }();
  return lut.data();
}

int bayer_at(const DevelopJob &job, int y, int x)
{
  const float s = float(job.raw[int64_t(y) * job.stride + x]) - job.black[y & 1][x & 1];
  return s > 0 ? int(std::min(s * job.scale[y & 1][x & 1], 65535.f)) : 0;
}

// The 5-pixel frame AHD cannot reach: average the 3x3 neighbourhood, as LibRaw does.
void develop_border_pixel(const DevelopJob &job, int y, int x)
{
  unsigned sum[3] = {0, 0, 0}, n[3] = {0, 0, 0};
  auto colour = [&](int v, int u) { return job.pattern[v & 1][u & 1] == 3 ? 1 : job.pattern[v & 1][u & 1]; };
  for (int v = std::max(0, y - 1); v <= std::min(job.height - 1, y + 1); v++)
    for (int u = std::max(0, x - 1); u <= std::min(job.width - 1, x + 1); u++)
    {
      sum[colour(v, u)] += unsigned(bayer_at(job, v, u));
      n[colour(v, u)]++;
    }
  float c[3];
  for (int k = 0; k < 3; k++)
    c[k] = k == colour(y, x) ? float(bayer_at(job, y, x)) : float(n[k] ? sum[k] / n[k] : 0);
  uint16_t *dst = job.out + (int64_t(y) * job.width + x) * 3;
  for (int k = 0; k < 3; k++)
  {
    const float value = job.rgb_cam[k][0] * c[0] + job.rgb_cam[k][1] * c[1] + job.rgb_cam[k][2] * c[2];
    dst[k] = uint16_t(std::max(0, std::min(65535, int(value))));
  }
}

inline float luminance(const uint16_t *px)
{
  // Same operations and order as _float_luminance() on float32 input.
  const float r = float(px[0]) / 65535.0f, g = float(px[1]) / 65535.0f, b = float(px[2]) / 65535.0f;
  return (0.2126f * r + 0.7152f * g) + 0.0722f * b;
}

inline int luminance_bin(float lum) { return std::min(int(lum * 65535.0f), VALUES - 1); }
} // namespace

// Bayer samples to linear 16-bit sRGB. `use_avx2` = 0 forces the baseline code path.
EXPORT int kestrel_develop(const uint16_t *raw, int height, int width, int stride, const int32_t *pattern,
                           const float *black, const float *scale, const float *xyz_cam, const float *rgb_cam,
                           uint16_t *out, int threads, int use_avx2)
{
  if (!raw || !out || height < 16 || width < 16 || stride < width)
    return BAD_ARGUMENT;
  try
  {
    DevelopJob job;
    job.raw = raw;
    job.height = height;
    job.width = width;
    job.stride = stride;
    job.out = out;
    job.cbrt_lut = cbrt_lut();
    for (int k = 0; k < 4; k++)
    {
      if (pattern[k] < 0 || pattern[k] > 3)
        return BAD_ARGUMENT;
      job.pattern[k / 2][k % 2] = pattern[k];
      job.black[k / 2][k % 2] = black[k];
      job.scale[k / 2][k % 2] = scale[k];
    }
    for (int k = 0; k < 9; k++)
    {
      job.xyz_cam[k / 3][k % 3] = xyz_cam[k];
      job.rgb_cam[k / 3][k % 3] = rgb_cam[k];
    }
    const DevelopTileFn develop_tile = use_avx2 ? pick_kernel() : develop_tile_base;
    const int tile_rows = (height + TILE_H - 1) / TILE_H;
    std::atomic<bool> failed(false);
    parallel_for(tile_rows, threads, [&](int row) {
      static thread_local std::vector<char> scratch;
      try
      {
        scratch.resize(sizeof(TileBuffers) + 64);
      }
      catch (const std::bad_alloc &)
      {
        failed = true;
        return;
      }
      const uintptr_t aligned = (reinterpret_cast<uintptr_t>(scratch.data()) + 63) & ~uintptr_t(63);
      for (int x = 0; x < width; x += TILE_W)
        develop_tile(job, *reinterpret_cast<TileBuffers *>(aligned), row * TILE_H, x);
    });
    for (int y = 0; y < height; y++)
      for (int x = 0; x < width; x++)
      {
        if (x == 5 && y >= 5 && y < height - 5)
          x = width - 5;
        develop_border_pixel(job, y, x);
      }
    return failed ? OUT_OF_MEMORY : OK;
  }
  catch (...) // C++ exceptions must not cross into Python
  {
    return OUT_OF_MEMORY;
  }
}

// The luminance values at the given ranks of the sorted frame (ranks ascending).
EXPORT int kestrel_luminance_at_ranks(const uint16_t *rgb, int height, int width, const int64_t *ranks, int count,
                                      float *out, int threads)
{
  if (!rgb || height < 1 || width < 1 || threads < 1)
    return BAD_ARGUMENT;
  try
  {
    // Bin counts first, then sort only the bins that hold a wanted rank.
    const int64_t total = int64_t(height) * width;
    const int parts = std::min(threads, height);
    std::vector<std::vector<int64_t>> counts(parts, std::vector<int64_t>(VALUES, 0));
    auto part_begin = [&](int p) { return total * p / parts; };
    parallel_for(parts, threads, [&](int p) {
      for (int64_t i = part_begin(p); i < part_begin(p + 1); i++)
        counts[p][luminance_bin(luminance(rgb + 3 * i))]++;
    });
    std::vector<int> wanted(VALUES, -1);
    std::vector<int> bins;
    std::vector<int64_t> before;
    int64_t cumulative = 0;
    int k = 0;
    for (int b = 0; b < VALUES && k < count; b++)
    {
      int64_t n = 0;
      for (int p = 0; p < parts; p++)
        n += counts[p][b];
      while (k < count && ranks[k] < cumulative + n)
      {
        if (ranks[k] < cumulative)
          return BAD_ARGUMENT;
        if (wanted[b] < 0)
        {
          wanted[b] = int(bins.size());
          bins.push_back(b);
          before.push_back(cumulative);
        }
        k++;
      }
      cumulative += n;
    }
    if (k < count)
      return BAD_ARGUMENT;
    std::vector<std::vector<float>> values(bins.size());
    std::vector<std::vector<std::vector<float>>> found(parts, std::vector<std::vector<float>>(bins.size()));
    std::atomic<bool> failed(false);
    parallel_for(parts, threads, [&](int p) {
      try
      {
        for (int64_t i = part_begin(p); i < part_begin(p + 1); i++)
        {
          const float lum = luminance(rgb + 3 * i);
          const int slot = wanted[luminance_bin(lum)];
          if (slot >= 0)
            found[p][slot].push_back(lum);
        }
      }
      catch (const std::bad_alloc &)
      {
        failed = true;
      }
    });
    if (failed)
      return OUT_OF_MEMORY;
    for (size_t s = 0; s < bins.size(); s++)
    {
      for (int p = 0; p < parts; p++)
        values[s].insert(values[s].end(), found[p][s].begin(), found[p][s].end());
      std::sort(values[s].begin(), values[s].end());
    }
    size_t s = 0;
    for (int i = 0; i < count; i++)
    {
      while (ranks[i] >= before[s] + int64_t(values[s].size()))
        s++;
      out[i] = values[s][size_t(ranks[i] - before[s])];
    }
    return OK;
  }
  catch (...)
  {
    return OUT_OF_MEMORY;
  }
}

EXPORT int kestrel_apply_lut(const uint16_t *src, int64_t count, const uint8_t *lut, uint8_t *dst, int threads)
{
  if (!src || !lut || !dst || count < 0)
    return BAD_ARGUMENT;
  try
  {
    const int64_t block = 1 << 20;
    parallel_for(int((count + block - 1) / block), threads, [&](int b) {
      for (int64_t i = b * block, end = std::min(count, i + block); i < end; i++)
        dst[i] = lut[src[i]];
    });
    return OK;
  }
  catch (...)
  {
    return OUT_OF_MEMORY;
  }
}
