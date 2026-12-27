// Shared by the files that hold C entry points of the raw_develop library.
#pragma once
#include "kernel_math.h"

#if defined(_WIN32)
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif

enum { OK = 0, BAD_ARGUMENT = 1, OUT_OF_MEMORY = 2 };

bool cpu_has_avx2();
const float *cbrt_lut(); // LibRaw's cube root table, 65,536 entries
