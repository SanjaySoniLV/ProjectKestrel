"""image-loader.js IPC throttle queue is bounded (WP-25)."""

from pathlib import Path

import pytest

ANALYZER = Path(__file__).resolve().parents[2]
IMAGE_LOADER = ANALYZER / "js" / "image-loader.js"


def _src() -> str:
    return IMAGE_LOADER.read_text(encoding="utf-8")


def _schedule_body() -> str:
    src = _src()
    start = src.find("function _scheduleLoad")
    assert start != -1
    nxt = src.find("\n    function ", start + 1)
    if nxt == -1:
        nxt = src.find("\n    const _lazyObserver", start + 1)
    return src[start:nxt]


@pytest.mark.unit
def test_img_load_queue_has_a_numeric_cap():
    src = _src()
    assert "_IMG_LOAD_QUEUE_MAX" in src
    # Cap must be a finite literal, not a comment-only mention.
    assert "const _IMG_LOAD_QUEUE_MAX =" in src
    body = src.split("const _IMG_LOAD_QUEUE_MAX =", 1)[1].split("\n", 1)[0]
    n = int(body.strip().rstrip(";"))
    assert 0 < n <= 1024


@pytest.mark.unit
def test_schedule_load_drops_oldest_when_queue_is_full():
    body = _schedule_body()
    assert "_imgLoadThrottle.queue.push(fn)" in body
    assert "_imgLoadThrottle.queue.shift()" in body
    assert "_IMG_LOAD_QUEUE_MAX" in body
    push_i = body.find("_imgLoadThrottle.queue.push(fn)")
    # Oldest-drop sits on the overflow path before the push.
    overflow = body.find("queue.length >= _IMG_LOAD_QUEUE_MAX")
    if overflow == -1:
        overflow = body.find("queue.length > _IMG_LOAD_QUEUE_MAX")
    assert overflow != -1
    assert overflow < push_i
    assert body.find("queue.shift()", overflow) != -1
    assert body.find("queue.shift()", overflow) < push_i


@pytest.mark.unit
def test_scene_churn_and_thumbnail_recovery():
    import subprocess

    harness = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const images = [];
let observer;
const context = vm.createContext({
  console, Blob, URL, atob, clearTimeout, hasPywebviewApi: true, window: {pywebview: {api: {}}},
  setTimeout: (fn, ms) => setTimeout(fn, ms >= 1000 ? 80 : 1),
  document: {querySelectorAll: () => images.filter(i => i.isConnected && i.dataset.lazyWaiting)},
  IntersectionObserver: class {
    constructor(cb) { observer = this; this.cb = cb; }
    observe(img) { queueMicrotask(() => this.cb([{target: img, isIntersecting: true}])); }
    unobserve() {}
  }
});
for (const file of process.argv.slice(1)) vm.runInContext(fs.readFileSync(file, 'utf8'), context);
function add(resolve, decode = async () => {}) {
  const img = {isConnected: true, dataset: {}, decode};
  images.push(img);
  context.lazyLoadImg(img, resolve);
  return img;
}
const tick = () => new Promise(resolve => setTimeout(resolve, 5));
(async () => {
  let reads = 0;
  context.window.pywebview.api.read_image_file = async () => {
    reads++;
    return {success: true, data: 'AQ=='};
  };
  const urls = await Promise.all(Array.from({length: 12}, () => context.getBlobUrlForPath('a', 'root')));
  assert.equal(reads, 1, 'concurrent identical reads');
  assert.equal(new Set(urls).size, 1);
  let finish;
  const block = new Promise(resolve => { finish = resolve; });
  const old = Array.from({length: 100}, () => add(() => block));
  await tick();
  old.forEach(i => { i.isConnected = false; });
  const live = Array.from({length: 450}, (_, i) => add(async () => 'image-' + i));
  await tick();
  finish('stale');
  let attempts = 0, decodes = 0;
  const retry = add(async () => ++attempts === 1 ? null : 'retry');
  add(async () => 'decoded', () => ++decodes === 1 ? new Promise(() => {}) : Promise.resolve());
  for (let i=0; i<100 && (!retry.src || decodes<2 || live.some(im => !im.src)); i++) await tick();
  assert(old.every(i => !i.src));
  assert(live.every((img, i) => img.src === 'image-' + i), 'overflow lost a visible thumbnail');
  assert.equal(retry.src, 'retry');
  assert.equal(decodes, 2);
  assert.equal(vm.runInContext('_imgLoadThrottle.active', context), 0);
  let complete;
  context.window.pywebview.api.read_image_file = () => new Promise(r => { complete = r; });
  const stalled = context.getBlobUrlForPath('b', 'root');
  assert.equal(await stalled, null);
  context.window.pywebview.api.read_image_file = async () => ({success: true, data: 'Ag=='});
  const fresh = await context.getBlobUrlForPath('b', 'root');
  assert(fresh);
  complete({success: true, data: 'AQ=='});
  await tick();
  assert.equal(await context.getBlobUrlForPath('b', 'root'), fresh);
  context.window.pywebview.api.read_image_file = () => new Promise(r => { complete = r; });
  const staleRead = context.getBlobUrlForPath('pending', 'root');
  await tick();
  vm.runInContext('blobUrlCache.clear()', context);
  // Navigation can invalidate a read while the bridge is responding.
  complete({success: true, data: 'AQ=='});
  assert.equal(await staleRead, null);
  assert.equal(vm.runInContext('blobUrlCache.size', context), 0);
  context.window.pywebview.api.read_image_file = async () => ({success: true, data: 'Ag=='});
  for (let scene = 0; scene < 30; scene++) {
    const strip = Array.from({length: 48}, (_, index) =>
      add(() => context.getBlobUrlForPath('thumb' + index, 'folder' + (scene % 2))));
    for (let i = 0; i < 20 && strip.some(img => !img.src); i++) await tick();
    assert(strip.every(img => img.src && img.src.startsWith('blob:')));
    strip.forEach(img => { img.isConnected = false; });
  }
  assert.equal(vm.runInContext('_pendingBlobReads.size', context), 0);
})().catch(e => {console.error(e);process.exitCode = 1;});
"""
    subprocess.run(["node", "-e", harness, str(IMAGE_LOADER), str(ANALYZER / "js/blob-zoom.js")],
                   check=True, timeout=10)
