// Cull mode's rules, with no DOM and no app globals, so they can be tested
// under node. js/cull-mode.js feeds it plain photo records:
//
//   { key, q, manual, fav, time }
//     key     unique id (the file name)
//     q       Quality 0..1, or null when no bird was found
//     manual  'accept' | 'reject' when the user decided it themselves, else null
//     fav     true for a favorite
//     time    capture time in ms (NaN when unknown)
//
// Starting picks: in each scene the photos Kestrel decides (the "pool": not
// decided by the user, bird found) are sorted favorites first, then sharpest
// first. Those at or above the threshold are accepted, then the scene is
// topped up to "accept at least N" (counting the user's own accepts).
// Favorites are always among the accepts. A scene's cut, once the user drags
// it, replaces the threshold for that scene. Photos with no bird found follow
// the no-bird rule.
(function () {
  /** Star-band floors used when the rating profile can't be read. */
  const DEFAULT_EDGES = { two: 0.15, three: 0.40, four: 0.60, five: 0.85 };

  const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
  const byQ = (a, b) => (b.q ?? -1) - (a.q ?? -1);
  const byFavThenQ = (a, b) => (b.fav ? 1 : 0) - (a.fav ? 1 : 0) || byQ(a, b);
  const byTime = (a, b) => {
    const ta = isNum(a.time) ? a.time : Infinity;
    const tb = isNum(b.time) ? b.time : Infinity;
    return ta !== tb ? ta - tb : String(a.key).localeCompare(String(b.key), undefined, { numeric: true });
  };

  function edgesList(edges) {
    const e = edges || DEFAULT_EDGES;
    return [
      { star: 2, at: Number(e.two) },
      { star: 3, at: Number(e.three) },
      { star: 4, at: Number(e.four) },
      { star: 5, at: Number(e.five) },
    ].filter(x => isNum(x.at));
  }

  /** Star band (1-5) a Quality sits in. */
  function starFor(q, edges) {
    let star = 1;
    for (const e of edgesList(edges)) if (q >= e.at) star = e.star;
    return star;
  }

  /** The star edge nearest to ``v`` (for Shift-snapping the threshold). */
  function snapToEdge(v, edges) {
    let best = v, dist = Infinity;
    for (const e of edgesList(edges)) {
      const d = Math.abs(e.at - v);
      if (d < dist) { dist = d; best = e.at; }
    }
    return best;
  }

  /** Pass N+1's default threshold: the next star edge above pass N's. */
  function nextThreshold(thr, edges) {
    const up = edgesList(edges).map(e => e.at).filter(a => a > thr + 1e-6);
    return up.length ? Math.min(...up) : Math.min(0.95, thr + 0.15);
  }

  function pool(photos) {
    return photos.filter(p => !p.manual && p.q != null).sort(byFavThenQ);
  }

  /** How many of the scene's pool photos start accepted. */
  function acceptCount(photos, rules, cut) {
    const pl = pool(photos);
    const favs = pl.filter(p => p.fav).length;
    if (cut != null) return Math.max(favs, Math.min(cut, pl.length));
    let n = pl.filter(p => p.fav || p.q >= rules.threshold).length;
    const userAccepts = photos.filter(p => p.manual === 'accept').length;
    const min = Math.max(0, rules.min_per_scene ?? 1);
    if (n + userAccepts < min) n = Math.min(pl.length, min - userAccepts);
    // Keep at most: 0 means no limit. Favorites stay accepted past the limit.
    const max = Math.max(0, rules.max_per_scene ?? 0);
    if (max > 0) n = Math.max(favs, Math.min(n, Math.max(min, max) - userAccepts));
    return n;
  }

  /**
   * Plan one scene: Kestrel's decision for every photo the user hasn't
   * decided, the strip order, and where the divider sits.
   *
   * Order 'quality': [your accepts][Kestrel's accepts] | [Kestrel's rejects]
   * [your rejects][no bird found]. Order 'time': capture order, no divider.
   * ``divider`` is the index of the first photo right of the cut, or null
   * when the scene has nothing for Kestrel to decide. ``bands`` names each
   * non-empty group of the quality order ({ id, start, count }, ids 'yours-accept',
   * 'kestrel', 'yours-reject', 'no-bird') so the strip can label why a sharp
   * Kestrel pick sits after a softer photo the user accepted; null for 'time'.
   */
  function planScene(photos, rules, cut, order) {
    const pl = pool(photos);
    const k = acceptCount(photos, rules, cut);
    const decisions = new Map();
    pl.forEach((p, i) => decisions.set(p.key, i < k ? 'accept' : 'reject'));
    const noBird = photos.filter(p => !p.manual && p.q == null);
    for (const p of noBird) decisions.set(p.key, rules.no_bird === 'accept' ? 'accept' : 'reject');

    const userA = photos.filter(p => p.manual === 'accept').sort(byQ);
    const userR = photos.filter(p => p.manual === 'reject').sort(byQ);
    let list, divider = null, bands = null;
    if (order === 'time') {
      list = photos.slice().sort(byTime);
    } else {
      const left = [...userA, ...pl.slice(0, k)];
      list = [...left, ...pl.slice(k), ...userR, ...noBird];
      if (pl.length) divider = left.length;
      bands = [];
      let start = 0;
      for (const [id, n] of [['yours-accept', userA.length], ['kestrel', pl.length], ['yours-reject', userR.length], ['no-bird', noBird.length]]) {
        if (n) bands.push({ id, start, count: n });
        start += n;
      }
    }
    return { decisions, order: list.map(p => p.key), divider, bands, accepted: k, poolSize: pl.length };
  }

  /** Cut value for the pool photo keys left of a drop point, in pool order. */
  function cutFromLeftKeys(photos, leftKeys) {
    const pl = pool(photos);
    const left = new Set(leftKeys);
    let k = 0;
    pl.forEach((p, i) => { if (left.has(p.key)) k = Math.max(k, i + 1); });
    return k;
  }

  /** 20-bin histogram of Quality over photos with a bird. */
  function histogram(qs, bins = 20) {
    const out = new Array(bins).fill(0);
    for (const q of qs) {
      if (!isNum(q) || q < 0) continue;
      out[Math.min(bins - 1, Math.floor(q * bins))] += 1;
    }
    return out;
  }

  /**
   * Thumbnail width for a strip of ``n`` photos in ``width`` pixels: as big
   * as fits the whole scene in up to three rows, but never below ``minW``
   * (then the strip scrolls).
   */
  function stripLayout(n, width, minW, maxW, gap) {
    const rows = n <= 7 ? 1 : n <= 16 ? 2 : 3;
    const per = Math.max(1, Math.ceil(n / rows));
    let w = Math.min(maxW, Math.floor((width - (per - 1) * gap) / per));
    const scroll = w < minW;
    if (scroll) w = minW;
    return { w, rows, scroll };
  }

  /**
   * The photos "Reject undecided" rejects: those the user has not decided
   * themselves (Kestrel's suggestions and blanks). Favorites are kept, as
   * they always start accepted.
   */
  function undecidedKeys(photos) {
    return photos.filter(p => !p.manual && !p.fav).map(p => p.key);
  }

  /**
   * What changed in the scenes when analysis added photos to the folder.
   * ``before`` and ``after`` map scene id to its file names. ``added`` are new
   * scene ids; ``changed`` are scene ids that gained or lost photos, or had
   * them swapped (a scene boundary repaired after photos arrived out of order);
   * ``grown`` are the changed ones that only gained photos; ``gone`` are
   * scene ids with no photos left (theirs were renumbered into other scenes).
   */
  function sceneChanges(before, after) {
    const added = [], changed = [], grown = [];
    const gone = Object.keys(before).filter(id => !(id in after));
    for (const [id, keys] of Object.entries(after)) {
      const old = before[id];
      if (!old) { added.push(id); continue; }
      const had = new Set(old);
      const kept = keys.filter(k => had.has(k)).length;
      if (kept === old.length && keys.length === old.length) continue;
      changed.push(id);
      if (kept === old.length) grown.push(id);
    }
    return { added, changed, grown, gone };
  }

  /**
   * The scene to stay on after the scenes were rebuilt: the same scene if it
   * still holds the selected photo, otherwise the scene that photo moved to,
   * otherwise the same scene id, otherwise none (the caller picks a default).
   */
  function stayOn(curId, selKey, after) {
    const inCur = after[curId];
    if (inCur && (!selKey || inCur.includes(selKey))) return curId;
    if (selKey) {
      const moved = Object.keys(after).find(id => after[id].includes(selKey));
      if (moved != null) return moved;
    }
    return inCur ? curId : null;
  }

  window.KestrelCullLogic = {
    DEFAULT_EDGES, starFor, snapToEdge, nextThreshold, acceptCount, undecidedKeys,
    planScene, cutFromLeftKeys, histogram, stripLayout, edgesList, sceneChanges, stayOn,
  };
})();
