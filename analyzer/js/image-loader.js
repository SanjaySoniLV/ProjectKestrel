    const sleep = (ms) => new Promise(r => setTimeout(r, ms));

    // Limit pywebview calls, including point-in-time bursts during scene changes.
    const _IMG_LOAD_QUEUE_MAX = 256;
    const _imgLoadThrottle = { active: 0, max: 16, queue: [], deferred: false };
    function _scheduleLoad(fn) {
      const state = _imgLoadThrottle;
      if (state.active < state.max) {
        state.active++;
        fn().finally(() => {
          state.active--;
          if (state.queue.length) _scheduleLoad(state.queue.shift());
          if (state.deferred && state.queue.length < _IMG_LOAD_QUEUE_MAX / 2) {
            state.deferred = false;
            // Only connected images survive this query. Don't retain entire
            // abandoned strips in an overflow list or spin while saturated.
            for (const img of document.querySelectorAll('img[data-lazy-waiting]')) {
              delete img.dataset.lazyWaiting;
              if (img._lazyLoader) _lazyObserver.observe(img);
            }
          }
        });
      } else {
        if (_imgLoadThrottle.queue.length >= _IMG_LOAD_QUEUE_MAX) {
          const old = _imgLoadThrottle.queue.shift();
          if (old.img.isConnected && old.img._lazyLoader === old) {
            old.img.dataset.lazyWaiting = '1';
            state.deferred = true;
          }
        }
        _imgLoadThrottle.queue.push(fn);
      }
    }

    const _lazyObserver = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        const img = entry.target;
        if (!entry.isIntersecting && img.isConnected) continue;
        _lazyObserver.unobserve(img);
        if (img.isConnected && img._lazyLoader) _scheduleLoad(img._lazyLoader);
      }
    }, { rootMargin: '300px' });

    function lazyLoadImg(img, resolverFn) {
      // The observer already gates visibility. Browser lazy loading can defer
      // decode indefinitely when the strip moves outside the viewport.
      img.loading = 'eager';
      let attempts = 0;
      const current = () => img.isConnected && img._lazyLoader === load;
      const load = async () => {
        if (!current()) return;
        let timer;
        try {
          const url = await resolverFn();
          if (!current()) return;
          if (url) {
            img.src = url;
            await Promise.race([img.decode(), new Promise((_, reject) => {
              timer = setTimeout(() => reject(new Error('Thumbnail decode timed out')), 8000);
            })]);
            if (current()) delete img._lazyLoader;
            return;
          }
        } catch (error) {
          if (attempts >= 2 && current()) console.warn('Thumbnail decode failed', error);
        } finally {
          clearTimeout(timer);
        }
        if (!current()) return;
        if (++attempts <= 2) {
          setTimeout(() => { if (current()) _lazyObserver.observe(img); }, 200 * attempts);
        } else {
          delete img._lazyLoader;
        }
      };
      load.img = img;
      img._lazyLoader = load;
      _lazyObserver.observe(img);
    }

    // Generic debounce helper
    function debounce(fn, ms) {
      let timer;
      return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), ms); };
    }

    // Version counter so concurrent renderScenes calls can bail out early
    let _renderScenesVersion = 0;
    // Version counter so loadMultipleFolders can be cancelled mid-flight
    let _loadFoldersVersion = 0;

