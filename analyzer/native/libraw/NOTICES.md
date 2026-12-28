# LibRaw in Project Kestrel

`kestrel_raw_reader` contains a modified copy of LibRaw, Copyright (C) 2008-2026 LibRaw LLC
(https://www.libraw.org), which includes code from dcraw, Copyright 1997-2018 Dave Coffin.
`kestrel_raw_develop` contains demosaicing and colour code adapted from LibRaw. LibRaw is offered
under the GNU LGPL version 2.1 or the CDDL version 1.0; both texts and LibRaw's own copyright file
are in this folder of the installed app.

**Changes, made December 2026:** Sony lossless tiles are decoded in parallel, Nikon compressed NEF
files use a faster table decoder, and the Nikon High Efficiency decoder is left out.

**Source code:** https://github.com/SanjaySoniLV/ProjectKestrel. `tools/build_native.py` names the
exact LibRaw commit, `analyzer/native/libraw/` holds the changes as patches, and running the script
rebuilds both libraries, which can replace the ones in the installed app.

## DCB demosaicing and FBDD noise reduction (part of LibRaw)

Copyright (C) 2010, Jacek Gozdz (cuniek@kft.umcs.lublin.pl)

Redistribution and use in source and binary forms, with or without modification, are permitted
provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this list of conditions
  and the following disclaimer.
* Redistributions in binary form must reproduce the above copyright notice, this list of conditions
  and the following disclaimer in the documentation and/or other materials provided with the
  distribution.
* Neither the name of the author nor the names of its contributors may be used to endorse or promote
  products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR
IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR
CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER
IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF
THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
