    // Simple UI zoom controls (Chromium webviews support CSS zoom)
    let uiZoom = 1;
    function applyZoom() {
      const zoomEl = document.getElementById('mainZoom');
      if (!zoomEl) return;
      const z = uiZoom;
      // Use non-transform zoom so position:sticky on headers continues to work.
      // Prefer CSS `zoom` when available; fall back to transform-only if not supported.
      try {
        zoomEl.style.zoom = z.toFixed(2);
        // Ensure no transform is set (transform can break sticky behavior)
        zoomEl.style.transform = '';
        zoomEl.style.width = '';
        zoomEl.style.height = '';
      } catch (e) {
        // Fallback: use transform if browser doesn't support zoom (sticky may be affected)
        const s = uiZoom.toFixed(2);
        zoomEl.style.transform = `scale(${s})`;
        zoomEl.style.width = `calc(100% / ${s})`;
        zoomEl.style.height = `calc(100% / ${s})`;
      }
    }

    function sanitizePath(p) {
      if (!p) return '';
      // Normalize to forward slashes, trim quotes
      return String(p).replace(/^\"|\"$/g, '').replace(/\\/g, '/');
    }

    function joinPath(a, b) {
      a = sanitizePath(a); b = sanitizePath(b);
      if (!a) return b; if (!b) return a;
      return a.replace(/\/$/, '') + '/' + b.replace(/^\//, '');
    }

    function parseCsvText(text) {
      if (!window.KestrelCsv || typeof window.KestrelCsv.parse !== 'function') {
        throw new Error('CSV parser unavailable (csv_parser.js not loaded)');
      }
      return window.KestrelCsv.parse(text, { header: true, skipEmptyLines: true });
    }


    // Blob URL cache per path.
    //
    // createObjectURL keeps the underlying image bytes alive until
    // revokeObjectURL is called, so a plain Map would leak: entries were never
    // revoked on eviction, and clear() (called on folder change from
    // multi-folder.js / scene-dialog.js / queue.js) dropped the map entries but
    // left the blobs allocated. Over a long session browsing many images this
    // grows unbounded. This Map subclass keeps the same has()/get()/set()/clear()
    // API used across the app, but additionally:
    //   - bounds the cache to the most-recently-used BLOB_URL_CACHE_MAX entries
    //     (get() bumps recency; set() evicts the oldest beyond the cap), and
    //   - revokes the blob: URL of every entry it drops (on eviction and clear).
    // The cap is generous enough to cover everything on screen at once, and
    // evicted entries are by definition not currently displayed, so revoking
    // them is safe (an already-loaded <img> keeps rendering after revoke).
    const BLOB_URL_CACHE_MAX = 512;

    function _revokeBlobUrl(url) {
      if (typeof url === 'string' && url.startsWith('blob:')) {
        try { URL.revokeObjectURL(url); } catch (_) { /* already revoked */ }
      }
    }

    class BlobUrlCache extends Map {
      get(key) {
        if (!super.has(key)) return undefined;
        // Refresh recency: re-insert so this key becomes most-recently-used.
        const val = super.get(key);
        super.delete(key);
        super.set(key, val);
        return val;
      }
      set(key, val) {
        // Callers must not overwrite an existing key with a *different* URL:
        // getBlobUrlForPath de-duplicates concurrent loads so the same key is
        // never re-created (see there). We therefore never revoke here — the
        // stored URL may already be handed to an <img> that is still loading,
        // and revoking it early would break that load. Re-inserting only bumps
        // recency for the LRU order.
        if (super.has(key)) super.delete(key);
        super.set(key, val);
        // Evict least-recently-used entries beyond the cap, freeing their blobs.
        while (super.size > BLOB_URL_CACHE_MAX) {
          const oldestKey = super.keys().next().value;
          _revokeBlobUrl(super.get(oldestKey));
          super.delete(oldestKey);
        }
        return this;
      }
      clear() {
        if (this === blobUrlCache) _pendingBlobReads.clear();
        for (const url of super.values()) _revokeBlobUrl(url);
        super.clear();
      }
    }

    const blobUrlCache = new BlobUrlCache();
    const _pendingBlobReads = new Map();

    /** Convert a base64 string to a Blob Object URL.  Unlike data: URIs, blob:
     *  URLs are decoded asynchronously by the browser's image-decode thread,
     *  keeping the main thread free during scroll. */
    function _base64ToBlobUrl(b64, mime) {
      const bin = atob(b64);
      const buf = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
      return URL.createObjectURL(new Blob([buf], { type: mime || 'image/jpeg' }));
    }

    async function getBlobUrlForPath(relOrAbsPath, rootOverride) {
      if (!relOrAbsPath) return null;
      const effectiveRoot = rootOverride || rootPath;

      // Normalize separators immediately (cheap)
      const rel = String(relOrAbsPath).replace(/\\/g, '/');

      // Cache check first — avoids ALL further work on already-loaded images
      // (this is the hot path during scroll-back through cached thumbnails)
      const cacheKey = `${effectiveRoot}:${rel}`;
      if (blobUrlCache.has(cacheKey)) return blobUrlCache.get(cacheKey);

      // PRIORITY 1: Python API (desktop app - all platforms)
      if (hasPywebviewApi && window.pywebview?.api?.read_image_file && effectiveRoot) {
        // Share the IPC read itself across the strip, stage and scene cards.
        if (_pendingBlobReads.has(cacheKey)) return _pendingBlobReads.get(cacheKey);
        let timer;
        const pending = Promise.resolve().then(async () => {
          const result = await Promise.race([
            window.pywebview.api.read_image_file(rel, effectiveRoot),
            new Promise(resolve => { timer = setTimeout(() => resolve(null), 12000); }),
          ]);
          // Clearing a folder invalidates outstanding reads as well as cached URLs.
          if (_pendingBlobReads.get(cacheKey) !== pending || !result?.success || !result.data) return null;
          if (blobUrlCache.has(cacheKey)) return blobUrlCache.get(cacheKey);
          const url = _base64ToBlobUrl(result.data, result.mime);
          blobUrlCache.set(cacheKey, url);
          return url;
        }).catch(error => {
          console.error('Python API image read failed:', error);
          return null;
        }).finally(() => {
          clearTimeout(timer);
          if (_pendingBlobReads.get(cacheKey) === pending) _pendingBlobReads.delete(cacheKey);
        });
        _pendingBlobReads.set(cacheKey, pending);
        return pending;
      }

      return null;
    }

    function parseNumber(v) {
      const n = parseFloat(v);
      return Number.isFinite(n) ? n : -1;
    }

    // Every render parses every photo's capture time, often twice (the EXIF
    // "YYYY:MM:DD" form fails the first Date parse), so results are memoized
    // by string. The cap only bounds memory; any miss is recomputed the same way.
    const _captureMsCache = new Map();
    const _CAPTURE_MS_CACHE_MAX = 500000;

    function parseCaptureTimeMs(v) {
      if (v == null) return Number.NaN;
      const raw = String(v).trim();
      if (!raw) return Number.NaN;
      const hit = _captureMsCache.get(raw);
      if (hit !== undefined) return hit;
      let d = new Date(raw);
      if (isNaN(d)) d = new Date(raw.replace(' ', 'T'));
      const t = d.getTime();
      const ms = Number.isFinite(t) ? t : Number.NaN;
      if (_captureMsCache.size >= _CAPTURE_MS_CACHE_MAX) _captureMsCache.clear();
      _captureMsCache.set(raw, ms);
      return ms;
    }

    // Parse secondary species columns.
    // New format: JSON array strings e.g. '["Greater Yellowlegs","Vaux\'s Swift"]'.
    // Legacy format: numpy str() repr e.g. "[\'Greater Yellowlegs\' \"Vaux\'s Swift\"]".
