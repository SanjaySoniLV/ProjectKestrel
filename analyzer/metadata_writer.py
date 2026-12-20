#!/usr/bin/env python3
"""XMP metadata writing utilities for Project Kestrel.

Writes XMP sidecar files (.xmp) embedding star ratings, culling labels,
and analysis metadata (species, family, quality score) alongside image
files. Compatible with Adobe Lightroom, darktable, and Capture One.

For JPEG files, an optional ``embed_jpeg`` mode additionally writes the same
XMP fields *directly into the JPEG's APP1 XMP segment* (via exiv2/pyexiv2).
Adobe Lightroom only reads .xmp sidecars for RAW files — for JPEGs it expects
the XMP to live inside the file — so embedding is the only way ratings/labels
Kestrel writes become visible to Lightroom on a JPEG. This modifies the
original file in place (pixel data is left untouched; only the metadata
segment is rewritten), so it is strictly opt-in.
"""

import hashlib
import json
import ntpath
import os
import re
import stat

# XMP namespace URIs
_KESTREL_NS = 'http://ns.projectkestrel.app/xmp/1.0/'
_KESTREL_NS_PREFIX = 'kestrel'
_NS_RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
_NS_XMP = 'http://ns.adobe.com/xap/1.0/'
_NS_DC = 'http://purl.org/dc/elements/1.1/'
_NS_LR = 'http://ns.adobe.com/lightroom/1.0/'

# Species/family values that indicate no meaningful detection
_EMPTY_LABELS = {'', 'unknown', 'no bird', 'n/a'}

# File extensions treated as JPEG for the embed-in-original path.
_JPEG_EXTS = {'.jpg', '.jpeg'}


def _safe_sidecar_path(root: str, filename: str) -> str | None:
    """Resolve ``<root>/<filename>`` to an absolute path that is guaranteed to
    live directly inside ``root`` and return it, or ``None`` if ``filename``
    is unsafe.

    Policy: ``filename`` MUST already be a bare basename. Any
    directory component (``../``, ``..\\``, absolute path, drive letter, UNC
    prefix, leading separator, NUL byte, Windows ``altsep``) causes the
    entry to be rejected outright — we deliberately do not silently reduce
    ``../../etc/evil`` to ``evil`` and write it into the root, because
    callers that pass non-bare names are either buggy or attacking, and in
    either case the user's data is better served by an error than by a
    surprise write.

    The returned path is ``realpath(root)/filename`` without resolving the
    filename itself. ``os.path.realpath`` on the image would follow a
    symlink whose target is outside ``root`` and make the caller derive
    ``base + '.xmp'`` next to that target (S1-07). The sidecar must stay
    beside the link in ``root``.
    """
    if not isinstance(filename, str):
        return None
    name = filename.strip()
    if not name:
        return None
    # Control chars / NUL byte — reject before any further interpretation.
    if '\x00' in name:
        return None
    # Reject absolute paths, drive letters, and UNC prefixes up front.
    if os.path.isabs(name):
        return None
    # ``ntpath.splitdrive`` catches Windows drive prefixes like ``C:foo``
    # even on POSIX builds, because the attacker gets to choose the input.
    drive, _rest = ntpath.splitdrive(name)
    if drive:
        return None
    # Reject any path separator (POSIX ``/``, Windows ``\\``) and the
    # traversal pseudo-names. These are not legal characters in a sidecar
    # basename and their presence indicates the caller is trying to
    # redirect the write elsewhere.
    if '/' in name or '\\' in name:
        return None
    if name in ('.', '..'):
        return None
    # os.sep / os.altsep are already covered above but keep the belt-and-
    # suspenders check for future-proofing if someone ever adds new seps.
    if os.sep in name or (os.altsep and os.altsep in name):
        return None
    try:
        root_real = os.path.realpath(root)
    except (OSError, ValueError):
        return None
    # Do not realpath ``name``: a symlink in root must keep its in-root
    # path so the sidecar is not written next to the target (S1-07).
    candidate = os.path.normpath(os.path.join(root_real, name))
    try:
        common = os.path.commonpath(
            [os.path.normcase(candidate), os.path.normcase(root_real)]
        )
    except ValueError:
        # Different drives (Windows) — not under root.
        return None
    if common != os.path.normcase(root_real):
        return None
    if os.path.basename(candidate) != name:
        return None
    return candidate


def _xmp_path_under_root(root: str, image_path: str) -> str | None:
    """Return ``<stem>.xmp`` beside ``image_path`` if that file stays in ``root``.

    Uses the image path as given (no extra realpath) so a symlink image in
    ``root`` gets a sidecar beside the link, not beside the target (S1-07).
    """
    base, _ext = os.path.splitext(image_path)
    xmp_path = base + '.xmp'
    try:
        root_real = os.path.realpath(root)
        common = os.path.commonpath(
            [os.path.normcase(os.path.normpath(xmp_path)), os.path.normcase(root_real)]
        )
    except (OSError, ValueError):
        return None
    if common != os.path.normcase(root_real):
        return None
    return xmp_path

# Default field selection for XMP writes — every field on. The frontend can
# override individual flags via the `fields` parameter to write_xmp_metadata().
_DEFAULT_FIELDS = {
    'rating': True,    # xmp:Rating star rating (0–5)
    'label': True,     # xmp:Label color label (Green/Red for accept/reject)
    'species': True,   # kestrel:Species + dc:subject Species keyword
    'family': True,    # kestrel:Family + dc:subject Family keyword
    'quality': True,   # kestrel:QualityScore + Quality summary in description
    'favorite': True,  # kestrel:Favorite + Kestrel|Favorite keyword (heart / F key), and Best
}

# A favorite is written as its own keyword under the Kestrel| hierarchy, next to
# Kestrel|Rating|… and Kestrel|Species|…, plus a kestrel:Favorite attribute.
# It deliberately leaves xmp:Rating and xmp:Label alone: stars are the user's
# star rating and the colour label already carries accept / reject.
FAVORITE_KEYWORD = 'Kestrel|Favorite'
# A Best photo (Shift+F, the final picks among the favorites) also gets this
# child keyword, so it still filters as a favorite in an editor. It rides on the
# Favorite field toggle and never appears without FAVORITE_KEYWORD.
BEST_KEYWORD = 'Kestrel|Favorite|Best'
_FAVORITE_KEYWORDS = (FAVORITE_KEYWORD, BEST_KEYWORD)
_ALLOWED_SPECIES_HIERARCHIES = {'separate', 'family'}
_DEFAULT_SPECIES_TOP_LEVEL = 'Birds'
_MAX_TOP_LEVEL_CHARS = 64


def _normalize_species_hierarchy(value) -> str:
    s = str(value or '').strip().lower()
    return s if s in _ALLOWED_SPECIES_HIERARCHIES else 'separate'


def _normalize_top_level(value) -> str:
    if value is None:
        return ''
    cleaned = re.sub(r'[\x00-\x1f\x7f]+', '', str(value))
    parts = [seg.strip() for seg in cleaned.split('|') if seg.strip()]
    joined = '|'.join(parts)
    if len(joined) > _MAX_TOP_LEVEL_CHARS:
        joined = joined[:_MAX_TOP_LEVEL_CHARS].rstrip('|').strip()
    return joined


def _species_name_map(language) -> dict[str, str]:
    """``{english: translated}`` species names for keywords; ``{}`` means English."""
    code = str(language or '').strip().lower()
    if not code or code == 'en':
        return {}
    return load_names(code)


def _build_keywords(
    rating: int,
    write_rating: bool,
    write_favorite: bool,
    has_species: bool,
    species: str,
    has_family: bool,
    family: str,
    species_hierarchy: str = 'separate',
    species_top_level: str | None = _DEFAULT_SPECIES_TOP_LEVEL,
    write_best: bool = False,
) -> tuple[list[str], list[str]]:
    """Build ``(dc:subject, lr:hierarchicalSubject)`` keyword lists.

    ``'separate'`` preserves the default Kestrel|Species|… and Kestrel|Family|…
    branches in ``dc:subject`` with no ``lr:hierarchicalSubject``.
    ``'family'`` writes a single grouped tree under ``lr:hierarchicalSubject``
    (e.g. ``Birds|<family>|<species>``) and flat leaf terms in ``dc:subject``
    so Lightroom Classic imports the grouped tree without duplicates.
    """
    mode = _normalize_species_hierarchy(species_hierarchy)
    subject: list[str] = []
    if write_rating:
        subject.append(f'Kestrel|Rating|{rating} Star')
    if write_favorite:
        subject.append(FAVORITE_KEYWORD)
        if write_best:
            subject.append(BEST_KEYWORD)

    if mode == 'separate':
        if has_species:
            subject.append(f'Kestrel|Species|{species}')
        if has_family:
            subject.append(f'Kestrel|Family|{family}')
        return subject, []

    if has_species:
        subject.append(species)
    if has_family and (not has_species or family != species):
        subject.append(family)

    hierarchical: list[str] = []
    if write_rating:
        hierarchical.append(f'Kestrel|Rating|{rating} Star')
    if write_favorite:
        hierarchical.append(FAVORITE_KEYWORD)
        if write_best:
            hierarchical.append(BEST_KEYWORD)
    taxa_parts = []
    if has_family:
        taxa_parts.append(family)
    if has_species:
        taxa_parts.append(species)
    if taxa_parts:
        top = _normalize_top_level(species_top_level)
        taxa_path = '|'.join(taxa_parts)
        hierarchical.append(f'{top}|{taxa_path}' if top else taxa_path)

    return subject, hierarchical


def _is_truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    # '1.0': a float round trip of the database's "1" (see database._favorite_text).
    return str(value or '').strip().lower() in ('1', '1.0', 'true', 'yes')


from settings_utils import info, warn, error

# Settings and the atomic-write helper are stdlib-only, so this module never
# pulls in pandas.
from kestrel_analyzer.atomic_io import write_json_atomic, write_text_atomic
from kestrel_analyzer.path_jail import regular_file_in_root
from kestrel_analyzer.bird_names import load_names


def _default_file_mode():
    """The mode a plain ``open(path, 'w')`` would have produced: 0666 & ~umask.

    ``tempfile.mkstemp`` deliberately creates at 0600, and ``os.replace`` carries
    that onto the destination -- so switching the sidecar writer to the atomic
    temp-file pattern silently made every sidecar owner-only. Sidecars sit next
    to the user's photos and exist to be read by other software, so they should
    land with the permissions the previous non-atomic ``open()`` gave them.

    Read once at import: querying the umask means temporarily setting it, which
    is not thread-safe, and import runs under the import lock. Returns None on
    Windows, where these bits carry no meaning beyond the read-only flag.
    """
    if os.name == 'nt':
        return None
    try:
        mask = os.umask(0)
        os.umask(mask)
        return 0o666 & ~mask
    except OSError:  # pragma: no cover - platform dependent
        return None


_DEFAULT_FILE_MODE = _default_file_mode()


def _apply_sidecar_mode(tmp_path: str, dest_path: str) -> None:
    """Give ``tmp_path`` the permissions the finished sidecar should carry.

    Prefer the mode the destination already has, so rewriting a sidecar never
    narrows access someone deliberately granted; fall back to the umask default
    for a brand-new file. Only the permission bits are copied -- ``copystat``
    would also carry the *old* mtime onto genuinely new content, making a
    freshly written sidecar look stale to anything watching timestamps.

    Best-effort: a filesystem that cannot represent these bits (exFAT, some SMB
    mounts) must not fail a sidecar write that otherwise succeeded.
    """
    try:
        if os.path.exists(dest_path):
            os.chmod(tmp_path, stat.S_IMODE(os.stat(dest_path).st_mode))
        elif _DEFAULT_FILE_MODE is not None:
            os.chmod(tmp_path, _DEFAULT_FILE_MODE)
    except OSError:
        pass


# XML 1.0 allows tab, LF and CR. The other C0 controls, U+FFFE, U+FFFF and
# surrogate code units are not legal in a document; a label can still hold them.
_XML_ILLEGAL_CHARS = re.compile(
    '[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff\ud800-\udfff]'
)


def _xml_escape(text: str) -> str:
    """Escape special characters for XML attribute and text values.

    Illegal XML 1.0 characters are removed first. Escaping them would still
    leave a sidecar that no parser accepts.
    """
    text = _XML_ILLEGAL_CHARS.sub('', text)
    return (
        text.replace('&', '&amp;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
        .replace('"', '&quot;')
        .replace("'", '&apos;')
    )


def _is_meaningful(value: str) -> bool:
    """Return True if a string label is a real detection (not blank/unknown)."""
    return bool(value) and value.lower() not in _EMPTY_LABELS


def _normalize_fields(fields) -> dict:
    """Coerce a user-supplied fields dict to a complete bool-valued dict.

    Unknown keys are ignored; missing keys fall back to the default (True),
    so omitting `fields` entirely preserves the legacy "write everything"
    behaviour.
    """
    out = dict(_DEFAULT_FIELDS)
    if isinstance(fields, dict):
        for k, v in fields.items():
            if k in out:
                out[k] = bool(v)
    return out


def _build_xmp_packet(
    rating: int,
    label: str,
    cull_status: str,
    filename: str,
    species: str = '',
    family: str = '',
    quality_score: float = -1.0,
    fields: dict | None = None,
    favorite: bool = False,
    species_hierarchy: str = 'separate',
    species_top_level: str | None = _DEFAULT_SPECIES_TOP_LEVEL,
    species_label: str = '',
    best: bool = False,
) -> str:
    """Build a complete XMP packet string with rating, label, and Kestrel metadata.

    The `fields` dict (see `_DEFAULT_FIELDS`) controls which sections appear
    in the packet. Disabled fields are omitted from xmp:* attributes,
    kestrel:* attributes, dc:description, and dc:subject keywords.

    Note: `kestrel:CullStatus` and `kestrel:SourceFile` are always written —
    they are bookkeeping needed to detect Kestrel-authored sidecars on the
    next write and are too small to bother gating.
    """
    f = _normalize_fields(fields)
    rating = max(0, min(5, rating))
    write_rating = f['rating']
    has_species = f['species'] and _is_meaningful(species)
    has_family = f['family'] and _is_meaningful(family)
    has_quality = f['quality'] and quality_score >= 0.0
    write_label = f['label'] and bool(label)
    write_favorite = f['favorite'] and favorite

    lines = [
        '<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>',
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">',
        f'  <rdf:RDF xmlns:rdf="{_NS_RDF}">',
        '    <rdf:Description rdf:about=""',
        f'      xmlns:xmp="{_NS_XMP}"',
        f'      xmlns:dc="{_NS_DC}"',
        f'      xmlns:lr="{_NS_LR}"',
        f'      xmlns:kestrel="{_KESTREL_NS}"',
    ]
    if write_rating:
        lines.append(f'      xmp:Rating="{rating}"')
    if write_label:
        lines.append(f'      xmp:Label="{label}"')

    # Kestrel-specific attributes — CullStatus + SourceFile are always written
    # (used to identify Kestrel-authored sidecars on subsequent writes).
    lines.append(f'      kestrel:CullStatus="{_xml_escape(cull_status)}"')
    lines.append(f'      kestrel:SourceFile="{_xml_escape(filename)}"')
    if has_species:
        lines.append(f'      kestrel:Species="{_xml_escape(species)}"')
    if has_family:
        lines.append(f'      kestrel:Family="{_xml_escape(family)}"')
    if has_quality:
        lines.append(f'      kestrel:QualityScore="{quality_score:.4f}"')
    if write_favorite:
        lines.append('      kestrel:Favorite="True"')

    lines.append('    >')

    # dc:description — human-readable summary visible in Lightroom's metadata panel
    desc_parts = []
    if has_species:
        desc_parts.append(f'Species: {species}')
    if has_family:
        desc_parts.append(f'Family: {family}')
    if has_quality:
        desc_parts.append(f'Quality: {quality_score:.3f}')
    if write_rating:
        desc_parts.append(f'Rating: {"*" * rating}')

    if desc_parts:
        description = ' | '.join(desc_parts)
        lines += [
            '      <dc:description>',
            '        <rdf:Alt>',
            f'          <rdf:li xml:lang="x-default">{_xml_escape(description)}</rdf:li>',
            '        </rdf:Alt>',
            '      </dc:description>',
        ]

    # dc:subject (and lr:hierarchicalSubject when grouped by family)
    subject, hierarchical = _build_keywords(
        rating=rating,
        write_rating=write_rating,
        write_favorite=write_favorite,
        has_species=has_species,
        species=species_label or species,
        has_family=has_family,
        family=family,
        species_hierarchy=species_hierarchy,
        species_top_level=species_top_level,
        write_best=write_favorite and best,
    )
    if subject:
        lines += [
            '      <dc:subject>',
            '        <rdf:Bag>',
            *[f'          <rdf:li>{_xml_escape(kw)}</rdf:li>' for kw in subject],
            '        </rdf:Bag>',
            '      </dc:subject>',
        ]
    if hierarchical:
        lines += [
            '      <lr:hierarchicalSubject>',
            '        <rdf:Bag>',
            *[f'          <rdf:li>{_xml_escape(kw)}</rdf:li>' for kw in hierarchical],
            '        </rdf:Bag>',
            '      </lr:hierarchicalSubject>',
        ]

    lines += [
        '    </rdf:Description>',
        '  </rdf:RDF>',
        '</x:xmpmeta>',
        '<?xpacket end="w"?>',
    ]

    return '\n'.join(lines)


def _is_kestrel_xmp(path: str) -> bool:
    """Return True if the XMP file at ``path`` was written by Kestrel."""
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read(4096)  # namespace declarations are near the top
        return _KESTREL_NS in content
    except Exception:
        return False


# ---- Sidecar fingerprinting -------------------------------------------------
#
# "Contains the Kestrel namespace" is not enough to decide a sidecar is safe to
# overwrite: a file Kestrel wrote and the user then edited in Lightroom/darktable
# still contains the namespace, and was being silently clobbered. We record a
# content hash of each sidecar as Kestrel last wrote it; on the next write, a
# sidecar is only overwritten without confirmation if its hash still matches.
_XMP_FINGERPRINT_FILE = 'xmp_fingerprints.json'

# A valid fingerprint is exactly what hashlib.sha256().hexdigest() produces:
# 64 lowercase hex chars. Anything else in the store is corrupt/foreign and is
# treated as "no fingerprint" (legacy fallback) rather than a hash to compare.
_SHA256_HEX_RE = re.compile(r'\A[0-9a-f]{64}\Z')


def _is_sha256_hex(value) -> bool:
    """True iff ``value`` is a 64-char lowercase hex sha256 digest string."""
    return isinstance(value, str) and _SHA256_HEX_RE.match(value) is not None


def _is_xmp_fp_key(key) -> bool:
    """True iff ``key`` is a bare ``*.xmp`` basename (no directory components).

    Sidecars are only ever written for jailed basenames, so the store only
    needs basename keys. Path separators, ``..``, or a non-.xmp suffix are
    garbage/foreign and must not be persisted back to disk.
    """
    if not isinstance(key, str) or not key:
        return False
    if not key.lower().endswith('.xmp'):
        return False
    if '/' in key or '\\' in key:
        return False
    if os.sep in key or (os.altsep and os.altsep in key):
        return False
    if key in ('.', '..') or os.path.basename(key) != key:
        return False
    return True


def _file_sha256(path: str) -> str | None:
    """Return the hex sha256 of a file's bytes, or None if unreadable."""
    try:
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(65536), b''):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def _xmp_fingerprint_path(root: str) -> str:
    return os.path.join(root, '.kestrel', _XMP_FINGERPRINT_FILE)


def _load_xmp_fingerprints(root: str) -> dict:
    """Load {basename.xmp -> sha256 as Kestrel last wrote it}.

    Returns {} on any error, so a missing/corrupt store never blocks writes —
    callers then fall back to the legacy "namespace substring" behavior.
    """
    try:
        with open(_xmp_fingerprint_path(root), 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        # Keep only usable entries. A fingerprint must be a real sha256 hex
        # digest keyed by a bare ``*.xmp`` basename. A null/other-typed value
        # (older/corrupt store) or a non-sha256 string would otherwise be
        # misused: a null behaves like "no fingerprint" and could silently
        # allow an overwrite, while a bogus string would never match the
        # file's real hash and wrongly route an untouched sidecar through the
        # conflict path. Path-shaped keys are never written (sidecars live
        # next to the image in root) and must not be round-tripped. Dropping
        # all of the above makes a corrupt store fall back to legacy handling.
        return {k: v for k, v in data.items()
                if _is_xmp_fp_key(k) and _is_sha256_hex(v)}
    except Exception:
        return {}


def _save_xmp_fingerprints(root: str, fingerprints: dict) -> None:
    """Persist the fingerprint map atomically.

    Best-effort: ordinary errors (I/O, permissions, serialization) are logged
    and swallowed so a failed persist never breaks a metadata write. Only
    KeyboardInterrupt/SystemExit are intentionally allowed to propagate.
    """
    try:
        # No mode fixup here: this file lives inside .kestrel and is read only
        # by Kestrel, so the temp file's 0600 is the right permission for it.
        write_json_atomic(_xmp_fingerprint_path(root), fingerprints, indent=2,
                          newline=None, prefix='.xmp_fp_')
    except Exception as e:
        warn(f'[metadata] could not save XMP fingerprints: {e}')


def _safe_to_overwrite_xmp(xmp_path: str, key: str, fingerprints: dict) -> bool:
    """Whether Kestrel may overwrite an existing sidecar without confirmation.

    Safe only if the file is a Kestrel sidecar AND unchanged since Kestrel last
    wrote it (content hash matches the recorded fingerprint). A Kestrel sidecar
    with no recorded fingerprint is treated as safe (legacy files written before
    fingerprinting) to avoid flagging every pre-existing sidecar; the next write
    records a fingerprint, closing the gap going forward. A hash mismatch means
    the file was edited externally and must go through the conflict path.
    """
    if not _is_kestrel_xmp(xmp_path):
        return False
    recorded = fingerprints.get(key)
    if recorded is None:
        return True
    return _file_sha256(xmp_path) == recorded


def _is_jpeg(filename: str) -> bool:
    """Return True if ``filename`` has a JPEG extension (case-insensitive)."""
    return os.path.splitext(filename)[1].lower() in _JPEG_EXTS


# pyexiv2 is a heavyweight native dependency (it bundles the exiv2 C++
# library). Import it lazily so the sidecar path — and the whole module —
# keeps working in environments where it is not installed. The import result
# is cached: a successful module, or the exception that explains why it is
# unavailable.
_pyexiv2_mod = None
_pyexiv2_err: Exception | None = None
_kestrel_ns_registered = False


def _load_pyexiv2():
    """Return the imported ``pyexiv2`` module, or raise a clear RuntimeError."""
    global _pyexiv2_mod, _pyexiv2_err, _kestrel_ns_registered
    if _pyexiv2_mod is not None:
        return _pyexiv2_mod
    if _pyexiv2_err is not None:
        raise RuntimeError(f'pyexiv2 unavailable: {_pyexiv2_err}')
    try:
        import pyexiv2  # type: ignore
    except Exception as e:  # pragma: no cover - import environment specific
        _pyexiv2_err = e
        raise RuntimeError(f'pyexiv2 unavailable: {e}') from e
    _pyexiv2_mod = pyexiv2
    # Register the Kestrel XMP namespace once so ``kestrel:*`` properties
    # serialise with our prefix. Safe to attempt once; ignore if the runtime
    # already knows it.
    if not _kestrel_ns_registered:
        try:
            pyexiv2.registerNs(_KESTREL_NS, _KESTREL_NS_PREFIX)
        except Exception:
            pass
        _kestrel_ns_registered = True
    return pyexiv2


def _build_embed_xmp_dict(
    rating: int,
    label: str,
    cull_status: str,
    filename: str,
    species: str,
    family: str,
    quality_score: float,
    fields: dict,
    favorite: bool = False,
    species_hierarchy: str = 'separate',
    species_top_level: str | None = _DEFAULT_SPECIES_TOP_LEVEL,
    species_label: str = '',
    best: bool = False,
) -> dict:
    """Build the ``{Xmp.* : value}`` dict written into a JPEG's XMP segment.

    Mirrors the field-gating of :func:`_build_xmp_packet` exactly so the
    embedded metadata matches the sidecar Kestrel would write for the same
    image. Only the selected fields are returned; ``kestrel:CullStatus`` and
    ``kestrel:SourceFile`` are always included as the Kestrel-authored marker.
    """
    f = _normalize_fields(fields)
    rating = max(0, min(5, rating))
    write_rating = f['rating']
    has_species = f['species'] and _is_meaningful(species)
    has_family = f['family'] and _is_meaningful(family)
    has_quality = f['quality'] and quality_score >= 0.0
    write_label = f['label'] and bool(label)
    write_favorite = f['favorite'] and favorite

    xd: dict = {}
    if write_rating:
        xd['Xmp.xmp.Rating'] = str(rating)
    if write_label:
        xd['Xmp.xmp.Label'] = label
    xd['Xmp.kestrel.CullStatus'] = cull_status
    xd['Xmp.kestrel.SourceFile'] = filename
    if has_species:
        xd['Xmp.kestrel.Species'] = species
    if has_family:
        xd['Xmp.kestrel.Family'] = family
    if has_quality:
        xd['Xmp.kestrel.QualityScore'] = f'{quality_score:.4f}'
    if f['favorite']:
        # None deletes the property, so un-favoriting clears an earlier write.
        xd['Xmp.kestrel.Favorite'] = 'True' if write_favorite else None

    subject, hierarchical = _build_keywords(
        rating=rating,
        write_rating=write_rating,
        write_favorite=write_favorite,
        has_species=has_species,
        species=species_label or species,
        has_family=has_family,
        family=family,
        species_hierarchy=species_hierarchy,
        species_top_level=species_top_level,
        write_best=write_favorite and best,
    )
    if subject:
        xd['Xmp.dc.subject'] = subject
    if hierarchical:
        xd['Xmp.lr.hierarchicalSubject'] = hierarchical

    desc_parts = []
    if has_species:
        desc_parts.append(f'Species: {species}')
    if has_family:
        desc_parts.append(f'Family: {family}')
    if has_quality:
        desc_parts.append(f'Quality: {quality_score:.3f}')
    if write_rating:
        desc_parts.append(f'Rating: {"*" * rating}')
    if desc_parts:
        # pyexiv2 renders this as a LangAlt (dc:description is a lang-alt).
        xd['Xmp.dc.description'] = f'lang="x-default" {" | ".join(desc_parts)}'

    return xd


def _strip_favorite_keyword(existing_xmp: dict, xd: dict, xmp_key: str) -> None:
    """Drop the favorite keywords from ``xmp_key`` when no other keyword replaces it."""
    if xmp_key in xd:
        return
    old = existing_xmp.get(xmp_key) or []
    old = [old] if isinstance(old, str) else list(old)
    if any(k in old for k in _FAVORITE_KEYWORDS):
        kept = [k for k in old if k not in _FAVORITE_KEYWORDS]
        xd[xmp_key] = kept or None


def _embed_xmp_in_jpeg(
    image_path: str,
    rating: int,
    label: str,
    cull_status: str,
    filename: str,
    species: str,
    family: str,
    quality_score: float,
    fields: dict,
    favorite: bool = False,
    species_hierarchy: str = 'separate',
    species_top_level: str | None = _DEFAULT_SPECIES_TOP_LEVEL,
    species_label: str = '',
    best: bool = False,
) -> None:
    """Embed Kestrel XMP fields directly into a JPEG's APP1 XMP segment.

    Uses exiv2 (via pyexiv2), which rewrites *only* the metadata segment and
    leaves the compressed image data byte-for-byte identical. Existing XMP in
    the file is preserved (merge, not clobber) — only the Kestrel-owned
    properties are set/updated. Raises on any failure so the caller can record
    it per-file without aborting the batch.
    """
    pyexiv2 = _load_pyexiv2()
    xd = _build_embed_xmp_dict(
        rating, label, cull_status, filename, species, family, quality_score, fields,
        favorite=favorite,
        species_hierarchy=species_hierarchy,
        species_top_level=species_top_level,
        species_label=species_label,
        best=best,
    )
    img = pyexiv2.Image(image_path)
    try:
        if _normalize_fields(fields)['favorite'] and (
            'Xmp.dc.subject' not in xd or 'Xmp.lr.hierarchicalSubject' not in xd
        ):
            # No other keyword is being written, so the bag is not replaced;
            # drop a Kestrel|Favorite (or |Best) left by an earlier write by hand.
            existing_xmp = img.read_xmp()
            _strip_favorite_keyword(existing_xmp, xd, 'Xmp.dc.subject')
            _strip_favorite_keyword(existing_xmp, xd, 'Xmp.lr.hierarchicalSubject')
        img.modify_xmp(xd)
    finally:
        img.close()


_XMP_TMP_PREFIX = '.kestrel_xmp_'
_XMP_TMP_SUFFIX = '.xmp.tmp'


def _write_text_atomic(dest_path: str, content: str) -> None:
    """Write ``content`` to ``dest_path`` so readers never observe a partial file.

    ``open(dest, 'w')`` truncates the destination before the new bytes land.
    A crash after that truncate leaves an existing sidecar empty or half-written
    (S0-06). ``write_text_atomic`` writes a temp file and replaces instead, so a
    concurrent reader observes either the complete previous file or the complete
    new one.

    Two details matter more here than for the CSV:

    * The replace is retried. On Windows it fails while any other process holds
      the destination open, and sidecars are the files most exposed to that --
      Lightroom, Bridge and Capture One watch and hold them by design, whereas
      the CSV lives inside ``.kestrel`` where only Kestrel touches it.
    * The temp file's permissions are corrected before the replace. ``mkstemp``
      creates at 0600 and the replace carries that through, which would make
      every sidecar owner-only. See ``_apply_sidecar_mode``.
    """
    write_text_atomic(dest_path, content, newline=None,
                      prefix=_XMP_TMP_PREFIX, suffix=_XMP_TMP_SUFFIX,
                      before_replace=lambda tmp: _apply_sidecar_mode(tmp, dest_path))


def write_xmp_metadata(
    root_path: str,
    image_data,
    overwrite_external: bool = False,
    use_auto_labels: bool = False,
    fields: dict | None = None,
    embed_jpeg: bool = False,
    species_hierarchy: str = 'separate',
    species_top_level: str | None = _DEFAULT_SPECIES_TOP_LEVEL,
    species_language: str = '',
):
    """Write XMP sidecar files for each image, embedding star rating, culling
    label, and analysis metadata (species, family, quality score).

    Each entry in ``image_data`` is expected to be a dict with:
        filename       – bare filename (e.g. "IMG_0001.jpg")
        rating         – integer 0-5
        culled         – "accept" or "reject"
        culled_origin  – "auto", "manual", or "verified" (optional)
        species        – detected species name (optional)
        family         – detected family name (optional)
        quality        – raw quality score float 0.0–1.0 (optional)
        favorite       – True / "1" when the photo is a favorite (optional)
        best           – True / "1" when the favorite is a Best pick (optional)

    XMP sidecar files are written as ``<basename>.xmp`` alongside the
    original in ``root_path``.

    Safety rules:
      - Sidecar bytes are written to a temp file in the same directory and
        ``os.replace``d into place. ``open(path, 'w')`` is never used on an
        existing ``.xmp``, so a crash cannot leave the previous sidecar
        truncated.
      - If a ``.xmp`` file already exists and is a Kestrel sidecar that is
        unchanged since Kestrel last wrote it (its recorded content
        fingerprint still matches, or it predates fingerprinting), it is
        safe to overwrite and will be updated.
      - If a ``.xmp`` file already exists but was written by external
        software (Lightroom, darktable, Capture One, etc.), OR is a Kestrel
        sidecar that was edited externally after Kestrel wrote it (its
        fingerprint no longer matches), AND ``overwrite_external`` is False,
        the file is skipped and its filename is added to ``skipped_conflicts``
        in the response so the caller can ask the user for confirmation.
      - If ``overwrite_external`` is True, such conflicting files are also
        overwritten.

    Args:
        root_path: Path to images.
        image_data: List of dicts.
        overwrite_external: Whether to overwrite non-Kestrel XMPs.
        use_auto_labels: If True, write Red/Green color labels for AI-generated ('auto') culls.
                         Labels are always written for user culls ('manual' and 'verified').
        fields: Optional dict selecting which fields to write. Recognised keys
                are ``rating``, ``label``, ``species``, ``family``, ``quality``,
                ``favorite``;
                each value is coerced to bool. Missing keys default to True so
                callers that omit the argument keep legacy "write everything"
                behaviour.
        embed_jpeg: If True, additionally embed the same XMP fields directly
                into each JPEG's own XMP segment (in place, via exiv2). This
                modifies the original JPEG files and is what makes Kestrel's
                ratings visible to Adobe Lightroom, which ignores .xmp sidecars
                for JPEGs. Non-JPEG files are unaffected. Pixel data is left
                untouched. Off by default.
        species_language: Bird-name language code (e.g. ``"zh"``) for the
                species keywords. Blank or ``"en"`` writes English. Names the
                language lacks stay English, and ``kestrel:Species`` always
                stays English because it is Kestrel's own stored value.

    Returns:
        { success, written, skipped_conflicts: [filenames], errors,
          embedded, embed_errors: [strings] }

        ``written`` counts sidecar files; ``embedded`` counts JPEGs whose
        in-file XMP was updated. ``embed_errors`` holds per-file embed
        failures (e.g. pyexiv2 unavailable) — these never abort the sidecar
        write.
    """
    field_flags = _normalize_fields(fields)
    try:
        if not root_path or not os.path.isdir(root_path):
            return {'success': False, 'error': 'Invalid root path'}

        # Canonicalize the root once. `_safe_sidecar_path` resolves each sidecar
        # to an absolute realpath under realpath(root), so the fingerprint key
        # (and the store location) must be derived from the same canonical root.
        # Using the raw `root_path` here made keys unstable: a relative root, a
        # different CWD, or a symlinked path could yield a different relpath
        # (even with '..' components) for the same file, missing a previously
        # recorded fingerprint and silently re-enabling overwrites.
        root_real = os.path.realpath(root_path)

        written = 0
        skipped_conflicts = []
        errors = []
        embedded = 0
        embed_errors = []

        # Hashes of sidecars as Kestrel last wrote them; used to tell "ours and
        # unchanged" (safe to overwrite) from "ours but edited externally".
        fingerprints = _load_xmp_fingerprints(root_real)
        species_names = _species_name_map(species_language)

        for entry in (image_data or []):
            try:
                filename = str(entry.get('filename', '')).strip()
                if not filename:
                    errors.append('(blank filename): skipped')
                    continue

                rating = int(entry.get('rating', 0) or 0)
                rating = max(0, min(5, rating))

                cull_status = str(entry.get('culled', '')).lower()
                origin = str(entry.get('culled_origin', '')).lower()
                
                label = ''
                if use_auto_labels or origin in ('manual', 'verified'):
                    if cull_status == 'accept':
                        label = 'Green'
                    elif cull_status == 'reject':
                        label = 'Red'

                species = str(entry.get('species', '') or '').strip()
                family = str(entry.get('family', '') or '').strip()
                species_label = species_names.get(species, '')
                favorite = _is_truthy(entry.get('favorite'))
                best = favorite and _is_truthy(entry.get('best'))

                quality_raw = entry.get('quality', None)
                try:
                    quality_score = float(quality_raw) if quality_raw is not None else -1.0
                except (TypeError, ValueError):
                    quality_score = -1.0

                # Jail sidecar writes to ``root_path``. A crafted filename
                # with traversal segments (``../sensitive``) or an absolute
                # path would otherwise let the caller write .xmp files
                # anywhere on disk.
                resolved_image = _safe_sidecar_path(root_real, filename)
                if resolved_image is None:
                    errors.append(f'{filename}: rejected (unsafe filename)')
                    warn(f'[metadata][security] write_xmp_metadata rejected unsafe filename: {filename!r}')
                    continue
                xmp_path = _xmp_path_under_root(root_real, resolved_image)
                if xmp_path is None:
                    errors.append(f'{filename}: rejected (unsafe sidecar path)')
                    warn(f'[metadata][security] write_xmp_metadata rejected unsafe sidecar path: {filename!r}')
                    continue
                xmp_filename = os.path.basename(xmp_path)
                # Sidecars are jailed to a bare basename in root, so the
                # fingerprint key is that basename — not a relpath that could
                # carry separators if a corrupt store or future caller drifted.
                fp_key = xmp_filename

                # Safety check: if XMP already exists, only overwrite it silently
                # when it is a Kestrel sidecar that is unchanged since we wrote it
                # (fingerprint match). External files, or Kestrel sidecars edited
                # externally afterward, go through the conflict path so the user's
                # edits are never silently destroyed.
                if os.path.exists(xmp_path):
                    if not _safe_to_overwrite_xmp(xmp_path, fp_key, fingerprints):
                        if not overwrite_external:
                            skipped_conflicts.append(xmp_filename)
                            warn(f'[metadata] write_xmp: skipping external/modified XMP {xmp_path}')
                            continue
                        else:
                            info(f'[metadata] write_xmp: overwriting external/modified XMP {xmp_path} (user confirmed)')

                # Embed XMP directly into JPEG originals when requested. This
                # merges into the file's own XMP segment (Lightroom ignores
                # .xmp sidecars for JPEGs) and only runs when the real image
                # file is present. Failures are recorded per-file and never
                # abort the batch or the sidecar write.
                #
                # This MUST stay below the conflict check above: it rewrites the
                # user's original in place, so it may only run for files the
                # batch is actually cleared to write. Running it first meant a
                # file whose sidecar was withheld pending confirmation had
                # already been modified.
                if embed_jpeg and _is_jpeg(filename) and os.path.lexists(resolved_image) \
                        and not regular_file_in_root(resolved_image, root_real):
                    embed_errors.append(f'{filename}: rejected (symlink or outside the folder)')
                    warn(f'[metadata][security] embed_jpeg refused a symlink or out-of-root file: {filename!r}')
                elif embed_jpeg and _is_jpeg(filename) and os.path.isfile(resolved_image):
                    try:
                        _embed_xmp_in_jpeg(
                            resolved_image,
                            rating=rating,
                            label=label,
                            cull_status=cull_status,
                            filename=filename,
                            species=species,
                            family=family,
                            quality_score=quality_score,
                            fields=field_flags,
                            favorite=favorite,
                            species_hierarchy=species_hierarchy,
                            species_top_level=species_top_level,
                            species_label=species_label,
                            best=best,
                        )
                        embedded += 1
                        info(f'[metadata] embed_jpeg: embedded XMP into {filename}')
                    except Exception as embed_err:
                        embed_errors.append(f'{filename}: {embed_err}')
                        warn(f'[metadata] embed_jpeg: failed for {filename}: {embed_err}')

                xmp_content = _build_xmp_packet(
                    rating=rating,
                    label=label,
                    cull_status=cull_status,
                    filename=filename,
                    species=species,
                    family=family,
                    quality_score=quality_score,
                    fields=field_flags,
                    favorite=favorite,
                    species_hierarchy=species_hierarchy,
                    species_top_level=species_top_level,
                    species_label=species_label,
                    best=best,
                )

                _write_text_atomic(xmp_path, xmp_content)

                # Record the hash of exactly what we just wrote, so a later
                # external edit is detected on the next write. Only persist a
                # real digest: if hashing the just-written file fails,
                # _file_sha256 returns None, and a stored None reads back as
                # "no fingerprint" — which _safe_to_overwrite_xmp treats as a
                # legacy file and silently overwrites, erasing the protection
                # this feature adds. In that case drop any stale entry instead,
                # so the sidecar cleanly falls back to legacy no-fingerprint
                # handling rather than an ambiguous null.
                _digest = _file_sha256(xmp_path)
                if _digest is not None:
                    fingerprints[fp_key] = _digest
                else:
                    fingerprints.pop(fp_key, None)

                written += 1
                info(f'[metadata] write_xmp: wrote {xmp_path}')

            except Exception as entry_err:
                errors.append(f'{entry.get("filename", "?")}: {entry_err}')

        if written:
            _save_xmp_fingerprints(root_real, fingerprints)

        info(
            f'[metadata] write_xmp_metadata: written={written}, '
            f'conflicts={len(skipped_conflicts)}, errors={len(errors)}, '
            f'embedded={embedded}, embed_errors={len(embed_errors)}'
        )
        return {
            'success': True,
            'written': written,
            'skipped_conflicts': skipped_conflicts,
            'errors': errors,
            'embedded': embedded,
            'embed_errors': embed_errors,
        }

    except Exception as e:
        error(f'[metadata] write_xmp_metadata error: {e}')
        return {'success': False, 'error': str(e)}
