// C entry points used by kestrel_analyzer/bundled_raw.py through ctypes: open and unpack a
// RAW file held in memory with the pinned LibRaw (see tools/build_native.py).
#include "../parallel.h"
#include "libraw/libraw.h"

#include <cstring>
#include <mutex>
#include <new>

#if defined(_WIN32)
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif

// Mirrored field by field by _RawInfo in bundled_raw.py.
// Raise this and _INFO_VERSION in bundled_raw.py together when RawInfo or a call changes.
constexpr int RAW_INFO_VERSION = 2;

struct RawInfo
{
  const uint16_t *visible; // null when the file does not hold a plain mosaic
  int32_t height, width, stride, flip, is_dng, colors;
  int32_t period, pattern[36]; // 2 for Bayer, 6 for X-Trans; period * period entries are used
  int32_t black[4], white;     // by colour
  int32_t black_offset[36];    // added to it by position, laid out like `pattern`
  float white_balance[4], camera_matrix[9], xyz_matrix[9], pixel_aspect;
  char color_desc[8], make[64], model[64], decoder[64];
};

namespace
{
// LibRaw's decoder threads share one stream and serialise on these hooks.
class SharedBuffer : public LibRaw_buffer_datastream
{
public:
  SharedBuffer(const void *data, size_t size) : LibRaw_buffer_datastream(data, size) {}
  int lock() override
  {
    mutex.lock();
    return 1;
  }
  void unlock() override { mutex.unlock(); }

private:
  std::mutex mutex;
};

// LibRaw with its per-format decoding loops run on threads.
class ThreadedLibRaw : public LibRaw
{
public:
  explicit ThreadedLibRaw(int threads) : LibRaw(LIBRAW_OPTIONS_NONE), threads(threads) {}

  void prepare_black_level() { adjust_bl(); }
  const char *decoder_name() { return unpack_function_name(); }

protected:
  // Errors are counted because exceptions must not leave a worker thread.
  template <class Body> int run(int count, const Body &body)
  {
    std::atomic<int> errors(0);
    parallel_for(count, threads, [&](int i) {
      try
      {
        if (body(i))
          errors++;
      }
      catch (...)
      {
        errors++;
      }
    });
    return errors;
  }

  void crxLoadDecodeLoop(void *image, int planes) override
  {
    if (run(std::min(planes, 4), [&](int i) { return crxDecodePlane(image, uint32_t(i)); }))
      derror();
  }
  void crxLoadFinalizeLoopE3(void *image, int height) override
  {
    const int block = 32;
    if (run((height + block - 1) / block, [&](int b) {
          for (int row = b * block; row < std::min(height, (b + 1) * block); row++)
            crxConvertPlaneLineDf(image, row);
          return 0;
        }))
      derror();
  }
  void fuji_decode_loop(fuji_compressed_params *common, int count, INT64 *offsets, unsigned *sizes,
                        uchar *q_bases) override
  {
    const int line_step = (libraw_internal_data.unpacker_data.fuji_total_lines + 0xF) & ~0xF;
    if (run(count, [&](int i) {
          fuji_decode_strip(common, i, offsets[i], sizes[i], q_bases ? q_bases + i * line_step : nullptr);
          return 0;
        }))
      throw LIBRAW_EXCEPTION_IO_CORRUPT;
  }
  void pana8_decode_loop(void *data) override
  {
    const auto &tiles = libraw_internal_data.unpacker_data.pana8;
    if (run(std::min(tiles.tile_c * tiles.tile_r, 12), [&](int i) { return pana8_decode_strip(data, i); }))
      throw LIBRAW_EXCEPTION_IO_CORRUPT;
  }
#ifdef KESTREL_NIKON_HE
  int nikonhe_decode_loop1(int count, int tile_height, const void *tiles, void *decoder) override
  {
    return -run(count, [&](int i) { return nikonhe_decode_loop1_body(i, count, tile_height, tiles, decoder); });
  }
  int nikonhe_decode_loop2(int count, int tile_height, void *decoder) override
  {
    return -run(count, [&](int i) { return nikonhe_decode_loop2_body(i, count, tile_height, decoder); });
  }
  int nikonhe_decode_loop3(int count, int tile_height, void *decoder) override
  {
    return -run(count, [&](int i) { return nikonhe_decode_loop3_body(i, count, tile_height, decoder); });
  }
#endif
  int sony_ljpeg_decode_loop(void *tiles, int count) override
  {
    return run(count, [&](int i) { return sony_ljpeg_decode_tile(tiles, i); });
  }

private:
  int threads;
};

struct Reader
{
  // Declared first so that it outlives `raw`, which keeps a pointer to it.
  SharedBuffer stream;
  ThreadedLibRaw raw;
  Reader(const void *data, size_t size, int threads) : stream(data, size), raw(threads) {}
};

void copy_text(char *dst, size_t size, const char *src)
{
  std::strncpy(dst, src ? src : "", size - 1);
  dst[size - 1] = 0;
}

// Known as soon as the file is open, so linear files are not unpacked for nothing.
int mosaic_period(LibRaw &raw)
{
  auto &d = raw.imgdata;
  // is_fuji_rotated: old Super CCD sensors, whose pixels sit diagonally.
  if (d.idata.colors != 3 || raw.is_fuji_rotated())
    return 0;
  if (d.idata.filters == 9)
    return 6;
  if (d.idata.filters <= 1000)
    return 0;
  for (int row = 0; row < 8; row++)
    for (int col = 0; col < 2; col++)
      if (raw.COLOR(row, col) != raw.COLOR(row & 1, col))
        return 0;
  return 2;
}

bool is_plain_mosaic(LibRaw &raw)
{
  auto &d = raw.imgdata;
  const unsigned rows = d.color.cblack[4], cols = d.color.cblack[5];
  const int period = mosaic_period(raw);
  const bool black_repeats = period == 6 && rows && cols && 6 % rows == 0 && 6 % cols == 0;
  return d.rawdata.raw_image && period && (black_repeats || (!rows && !cols));
}

void describe(ThreadedLibRaw &raw, RawInfo *info)
{
  raw.prepare_black_level();
  auto &d = raw.imgdata;
  auto &sizes = d.sizes;
  std::memset(info, 0, sizeof(*info));
  info->height = sizes.height;
  info->width = sizes.width;
  info->flip = sizes.flip;
  info->is_dng = d.idata.dng_version != 0;
  info->colors = d.idata.colors;
  info->pixel_aspect = float(sizes.pixel_aspect);
  info->white = int32_t(d.color.maximum);
  for (int c = 0; c < 4; c++)
  {
    info->black[c] = int32_t(d.color.cblack[c]); // includes the common part after adjust_bl()
    info->white_balance[c] = d.color.cam_mul[c];
  }
  for (int i = 0; i < 9; i++)
  {
    info->camera_matrix[i] = d.color.cmatrix[i / 3][i % 3];
    info->xyz_matrix[i] = d.color.cam_xyz[i / 3][i % 3];
  }
  copy_text(info->color_desc, sizeof(info->color_desc), d.idata.cdesc);
  copy_text(info->make, sizeof(info->make), d.idata.make);
  copy_text(info->model, sizeof(info->model), d.idata.model);
  copy_text(info->decoder, sizeof(info->decoder), raw.decoder_name());
  if (is_plain_mosaic(raw))
  {
    const unsigned *repeat = d.color.cblack + 4;
    info->period = mosaic_period(raw);
    for (int i = 0; i < info->period * info->period; i++)
    {
      const int row = i / info->period, col = i % info->period;
      info->pattern[i] = raw.COLOR(row, col);
      if (repeat[0] && repeat[1])
        info->black_offset[i] = int32_t(repeat[2 + row % repeat[0] * repeat[1] + col % repeat[1]]);
    }
    info->stride = int32_t(sizes.raw_pitch / 2);
    info->visible = d.rawdata.raw_image + size_t(sizes.top_margin) * info->stride + sizes.left_margin;
  }
}
} // namespace

EXPORT void kestrel_raw_close(void *handle) { delete static_cast<Reader *>(handle); }

// Returns 0 and sets *handle, or a LibRaw error code. `data` must outlive the handle.
EXPORT int kestrel_raw_open(const void *data, int64_t size, int threads, void **handle, RawInfo *info)
{
  *handle = nullptr;
  Reader *reader = nullptr;
  int status = LIBRAW_UNSPECIFIED_ERROR;
  try
  {
    reader = new Reader(data, size_t(size), threads);
    status = reader->raw.open_datastream(&reader->stream);
    if (status == LIBRAW_SUCCESS && !mosaic_period(reader->raw))
      status = LIBRAW_NOT_IMPLEMENTED;
    if (status == LIBRAW_SUCCESS)
      status = reader->raw.unpack();
    // Damaged data is counted rather than reported. Refuse it, as rawpy does.
    if (status == LIBRAW_SUCCESS && reader->raw.error_count() > 0)
      status = LIBRAW_DATA_ERROR;
    if (status == LIBRAW_SUCCESS)
    {
      describe(reader->raw, info);
      *handle = reader;
      return LIBRAW_SUCCESS;
    }
  }
  catch (const std::bad_alloc &)
  {
    status = LIBRAW_UNSUFFICIENT_MEMORY;
  }
  catch (...)
  {
  }
  delete reader;
  return status;
}

EXPORT const char *kestrel_raw_error(int status) { return LibRaw::strerror(status); }
EXPORT int kestrel_raw_info_version() { return RAW_INFO_VERSION; }
EXPORT const char *kestrel_raw_version() { return LibRaw::version(); }
