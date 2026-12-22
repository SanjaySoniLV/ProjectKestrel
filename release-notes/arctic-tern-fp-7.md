# v(Arctic Tern (FP 7)) — 2026-12-22

[Perch has a long-awaited refresh!](https://projectkestrel.org/notes/perch-update-2026/) It has been redesigned, and this version of the desktop app is updated to support its new features. Kestrel also asks for feedback and donations less often.

## Major Changes

- **Ready for the redesigned Perch.** Perch, where you can share a whole birding outing, has a new look, a slideshow, cover photos, sets of colors and more ways to share. When you publish from this version, the app sends what the new Perch can show:
  - **Your favorites.** Kestrel tells Perch which photos you marked as favorites. Best photos count as favorites.
  - **Suggested species.** Scenes you haven't confirmed now upload with the species Kestrel suggests, shown in a lighter tag, and how sure it is of each. Names you confirmed always take priority.
  - **Your camera's own time.** Capture times appear on Perch exactly as in Kestrel, for every visitor. A correction made with **Adjust capture time** before publishing carries over.
  - Suggested species and camera times apply to perches published from FP 7 onward.
- **Better sync with Perch.** Favorites you change after publishing can now be synced to Perch, along with species names. Click **On Perch** in the folder's header, then **Sync to Perch**.
  - This works for perches you published before FP 7 too.
  - Species names go to the right scenes even after you regroup or split them, and names confirmed during an upload are offered for sync.
  - Favorites are sent for folders analyzed on Windows and published from a Mac.
- **Fewer prompts.**
  - Requests for feedback and donations now share one schedule with two other small cards, one about Perch and one asking how you use Kestrel. You see at most one every 30 days, and each kind at most once every six months.
  - The pop-up that marks how many photos you have analyzed follows the same 30-day gap and appears at fewer milestones.
  - After you open the donation page or choose **I've already donated**, Kestrel doesn't ask for a donation for six months. The Mac App Store version never asks for one.
  - The thumbs up/down on sharpness is gone. If you shared bird crops with an earlier version, you can still see and delete them in **Settings > Privacy**.

## Minor Changes

- **Cull mode keeps your keyboard selection.** The photo you select with the keyboard stays selected when the strip scrolls under a still mouse pointer. Contributed by [capecodnative](https://github.com/capecodnative) in [PR #315](https://github.com/SanjaySoniLV/ProjectKestrel/pull/315). Thank you!
- **Your stats are safer.** On Windows, Kestrel could start your lifetime stats over if another program was using the stats file at that moment. It now waits, never saves over stats it couldn't read, and keeps a backup. If your stats look too low, open your older folders again and Kestrel counts them.
- **No more needless save question.** With auto-save on, opening Perch right after an edit saves it first instead of asking what to do. An edit made while Kestrel is saving is no longer left unsaved.
- **Adjust capture time** shifts every photo by the same amount, even when the folder spans a daylight-saving change.
- The feedback form has a new type, **My story**, with a box to tick if it may be shared on the Kestrel website.
- What's New shows the changes that users suggested under **Suggested by you**.
- The waxbill family is now called **Waxbill/Munia sp.** instead of "Scaly-breasted Munia", which is one species in it.
- The new text in this release is translated into the 15 interface languages.

## Also new if you're coming from FP 5

FP 6 came out only days ago, so here are its main changes too. The [FP 6 release notes](https://projectkestrel.org/notes/arctic-tern-fp-6/) have the details.

- **Large libraries are much faster** to scroll, search and sort.
- **Best picks:** **Favorite** has a level above it. Press **Shift+F** to mark a **Best** photo.
- **Species row:** check and fix each species above the photo, or press **T** to pick one with the keyboard. **Check species** in Cull mode shows only the scenes that need a look.
- **Reject undecided** in Cull mode rejects only the photos you haven't decided yourself.
- Tap **Alt** to see the key hints on the controls.
- **Move rejects** works for read-only photos on Windows, and analysis falls back to the CPU when a GPU refuses a model.

---

## 3-Bullet Summary (for version.json)

1. Perch by Project Kestrel has been redesigned, with associated improvements to the desktop app: favorites, suggested species and camera times carry over.
2. Fewer prompts: Kestrel asks for feedback and donations less often, with at most one card every 30 days.
3. From FP 6: much faster large libraries, Best picks above Favorite, a species row with a keyboard picker, and steadier selection in Cull mode.

## In-App WHATS_NEW Items (for analyzer/js/welcome.js)

Already in `welcome.js`, with the FP 6 items kept because few people have seen them.

### Headline for in-app banner
`New in v(Arctic Tern (FP 7)) — Perch has a long-awaited refresh!`
