// Stands in for LibRaw's src/decoders/nikonhe.cpp unless build_native.py is given --nikon-he.
// Nikon's High Efficiency (HE/HE*) compression is covered by patents that LibRaw's licence
// does not extend to. Kestrel analyses the camera's embedded JPEG for these files instead.
#include "internal/libraw_cxx_defs.h"

void LibRaw::nikon_he_load_raw() { throw LIBRAW_EXCEPTION_UNSUPPORTED_FORMAT; }
int LibRaw::nikonhe_decode_loop1(int, int, const void *, void *) { return -1; }
int LibRaw::nikonhe_decode_loop2(int, int, void *) { return -1; }
int LibRaw::nikonhe_decode_loop3(int, int, void *) { return -1; }
