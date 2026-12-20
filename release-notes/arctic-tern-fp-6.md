# v(Arctic Tern (FP 6)) — 2026-12-20

v(Arctic Tern (FP 6)) makes large libraries much faster to scroll, search and sort, and makes choosing your best shots easier, with a new **Best** level above Favorite and a species row above the photo that you can check and fix from the keyboard. It also adds **Reject undecided** to Cull mode and shows key hints on the controls when you tap **Alt**. Reject moves on Windows now finish for read-only photos, and analysis falls back to the CPU when a GPU refuses a model.

## Major Changes

- **Large libraries are much faster.**
  - Kestrel now builds scene cards as you scroll instead of all at once, so big libraries open and stay responsive.
  - In a 70,000-photo test library, scrolling is nearly three times smoother, typing in search is about nine times faster, and changing the sort or closing a scene is much quicker.
- **Best picks above Favorite.**
  - **Favorite** is now one button that cycles through three states: off, **Favorite** (heart), **Best** (gold award ribbon), then off again. **Shift+F**, or Shift+click on a heart, sets Best directly.
  - Best always includes Favorite: removing the favorite also clears Best, and clearing Best keeps the favorite.
  - The **Favorites** strip lists Best photos first. **Copy favorites to a folder** offers **Best only** when a folder has Best photos, and **Write Photo Metadata** writes `Kestrel|Favorite|Best` next to `Kestrel|Favorite`.
  - Best is not yet included in photo stats or Perch uploads, and videos cannot be marked Best.
- **A species row with a keyboard picker.**
  - Above the photo in the scene viewer and in Cull mode, a row shows one chip per species with Kestrel's confidence (green, amber or red dot), a **+** button, and **Confirm** for the whole scene. Family chips appear only when the species doesn't already imply them.
  - Click a chip, or press **T**, to open the picker. It lists Kestrel's top guesses numbered 1–9, then likely species from outside the folder's regions, recent picks, and search as you type.
  - Picking a name replaces that chip and confirms the scene. **R** confirms, and **Left** and **Right** move between species chips. **Delete** removes the species you are changing. Your own saved photo labels are not rewritten.
  - The picker also searches non-bird wildlife under **Other wildlife**, and it is hidden when the folder has **Ignore wildlife** on.
- **Check species in Cull mode.** A new **Check species** filter skips scenes whose species are already confirmed or all high-confidence, and the scene rail shows each scene's confidence dot. A scene with no species that clears the confidence threshold is grouped under **Unknown species**.
- **Reject undecided in Cull mode.** A new **Reject undecided** button, bound to **V** by default, rejects every photo in the current scene that you haven't decided yourself. Your own accepts and rejects and your favorites are kept, and a toast says how many were rejected.
- **Tap Alt for key hints.** In the scene viewer and in Cull mode, tap **Alt** to show each shortcut as a small badge on the control it drives, and tap it again to hide them. Alt combined with another key still works as before, and the badges follow your custom key bindings.
- **Reject moves work on Windows.**
  - **Move rejects** now works for read-only photos, such as ones set to protected on the camera. Kestrel used to fail on each of them and leave a copy in both places.
  - A reject that was left half-moved, with the photo already in `_KESTREL_Rejects`, now finishes instead of failing every later pass.
- **Analysis falls back to the CPU and checks the GPU.**
  - If a GPU driver refuses a model while it loads, Kestrel runs that part on the CPU and the folder still analyses. **Settings > Performance** shows which parts are on the CPU.
  - When **Advanced diagnostics** finds that GPU results differ from CPU results with no error, it offers a **Turn off the GPU for analysis** button.
  - **Use the GPU when available** in **Analyze folders** is now remembered across launches.
  - The quality model's input is prepared about ten times faster.
  - Enhanced GPU setup now checks the quality model on your machine, like every other model. Saved setups run it on DirectML until you run setup again.

## Minor Changes

- **Analyze folders** has **Select all** and **Select none** buttons, so you can check every subfolder that still has photos to analyze in one click.
- Scene thumbnails recover after a slow load or quick scene changes, and keyboard selection stays put while thumbnails load.
- **Write Photo Metadata** and Cull mode can write species keywords in your bird-name language. Set **Species name language** in **Settings > Metadata export**.
- The GPU and diagnostics **Report a problem** buttons put their details in the log, so the GPU report no longer pastes them into the text box.
- The scene viewer's shortcut legend shows the key you have bound for the previous scene.
- The new text in this release is translated into the 15 interface languages.

---

## 3-Bullet Summary (for version.json)

1. Large libraries are much faster to scroll, search and sort, plus Best picks above Favorite and a species row with a keyboard picker.
2. Check species and Reject undecided in Cull mode, tap-Alt key hints on screen, and Windows reject moves that handle read-only photos.
3. Analysis falls back to the CPU when a GPU refuses a model, diagnostics can turn the GPU off, and wildlife appears in the species picker.

## In-App WHATS_NEW Items (for analyzer/js/welcome.js)

- '<b>Much faster large libraries</b>: scene cards are built as you scroll, so big libraries scroll, search and sort far more smoothly. Reject moves also handle read-only photos on Windows, and analysis falls back to the CPU when a GPU refuses a model.'
- '<b>Best picks</b>: Favorite is now a three-step button, with <b>Shift+F</b> marking a <b>Best</b> photo in the gold ribbon style. Best shows first in the <b>Favorites</b> strip and can be copied on its own.'
- '<b>Species row</b>: check and fix each species above the photo with confidence dots, a keyboard picker (press <b>T</b>), and <b>Check species</b> in Cull mode. Wildlife appears in the picker too.'
- '<b>Reject undecided</b> in Cull mode rejects only the photos you haven’t decided yourself, so your accepts and favorites stay. Tap <b>Alt</b> in the scene viewer or Cull mode to see the key hints on the controls.'

### Headline for in-app banner
`New in v(Arctic Tern (FP 6)) — faster libraries, Best picks & a species row!`
