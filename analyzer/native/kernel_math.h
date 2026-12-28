// Arithmetic shared by the demosaic kernels. Everything is static because each kernel is
// compiled once per instruction set and the copies must not be merged by the linker.
#pragma once
#include <stdint.h>

typedef int32_t i32;
typedef uint32_t u32;

static inline i32 imin(i32 a, i32 b) { return a < b ? a : b; }
static inline i32 imax(i32 a, i32 b) { return a > b ? a : b; }
static inline i32 clip16(i32 v) { return v < 0 ? 0 : v > 65535 ? 65535 : v; }
static inline i32 iabs(i32 v) { return v < 0 ? -v : v; }
static inline u32 sqr(i32 v) { return u32(v) * u32(v); }

// LibRaw's cielab(), which stores the result as short, so very saturated colours wrap.
static inline void to_lab(const float *lut, const float (*m)[3], float r, float g, float b, i32 *L, i32 *A, i32 *B)
{
  const float x = lut[clip16(i32(0.5f + m[0][0] * r + m[0][1] * g + m[0][2] * b))];
  const float y = lut[clip16(i32(0.5f + m[1][0] * r + m[1][1] * g + m[1][2] * b))];
  const float z = lut[clip16(i32(0.5f + m[2][0] * r + m[2][1] * g + m[2][2] * b))];
  *L = int16_t(i32(64 * (116 * y - 16)));
  *A = int16_t(i32(64 * 500 * (x - y)));
  *B = int16_t(i32(64 * 200 * (y - z)));
}

static inline i32 matrix_row(const float *m, float r, float g, float b)
{
  return clip16(i32(m[0] * r + m[1] * g + m[2] * b));
}
