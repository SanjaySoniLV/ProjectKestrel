# v(Arctic Tern (FP 5)) — 2026-12-08

v(Arctic Tern (FP 5)) fixes a problem that could hide your favorites after you saved head or occlusion influence or upgraded a folder, and favorites already affected come back on their own. It also labels the groups in Cull mode's **Sharpest first** order and adds **Advanced diagnostics**, a self-check that runs Kestrel's analysis on a sample photo bundled with the app, on your CPU and your GPU.

## Major Changes

- **Favorites no longer disappear.**
  - Saving a changed **Head visibility influence** or **Occlusion influence**, or upgrading a folder, could rewrite favorites in a form Kestrel did not read back as favorites, so the hearts vanished from the screen and from metadata writes. Kestrel now writes favorites the same way every time.
  - Favorites already affected come back on their own, with nothing to do. **Write Photo Metadata** reads them as favorites again too.
- **Cull mode's "Sharpest first" names its groups.**
  - When a scene already has photos you accepted or rejected earlier, the strip marks those cards with a coloured bar and lists the groups under it: **Previously accepted**, **Kestrel's suggestions**, **Previously rejected**, and **No bird found**, each with its count.
  - Each group is still sorted sharpest first. The groups refresh when the order changes (entering Cull mode, starting a new pass, or changing **Starting picks**), not on every click or scene change.
- **Advanced diagnostics.**
  - **Settings > Performance** has a **Run advanced diagnostics** button. It analyses one sample photo bundled with Kestrel through the normal pipeline, on the CPU and, when your system offers one, on the GPU, with each detector, and compares each step (detection, animal check, species, subject mask, quality, and head and occlusion scoring) against the expected result.
  - The bug report has a matching option, **Run advanced diagnostics and include the report**. The report covers system and GPU details, provider placement, timings, warnings, the analysis settings that matter, and the log tail. It contains no machine ID, account, or file paths.
  - While a diagnostics run is going, Kestrel holds back new folder analyses and asks you to try again when it finishes.

## Minor Changes

- After you save a new head or occlusion influence, an open scene viewer now shows its photo again with the updated quality score and its place in the filmstrip, instead of the old score until you reopen it. Split view still needs to be reopened.
- The new Cull mode group labels and the diagnostics text are translated into the 15 interface languages.

---

## 3-Bullet Summary (for version.json)

1. A bug fix update for Arctic Tern (FP 4): favorites no longer disappear after a quality setting change or folder upgrade, and the scene viewer shows updated quality scores.
2. Analysis version 4.0 with a new sharpness model, optional head-visibility and foliage-cover influence, and fast upgrades from saved crops.
3. 15 interface languages and 27 bird-name languages, plus lifetime photography stats, Kestrel Rewind, and video scenes on the timeline.

## In-App WHATS_NEW Items (for analyzer/js/welcome.js)

The Arctic Tern (FP 4) items stay, with one bullet added at the top:

- '<b>FP 5</b> fixes bugs with favorites disappearing after a quality setting change or folder upgrade and with stale quality scores in the scene viewer, names the groups in Cull mode’s Sharpest first order, and adds <b>Advanced diagnostics</b> in <b>Settings → Performance</b>.'
