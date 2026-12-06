# v(Arctic Tern (FP 4)) — 2026-12-05

v(Arctic Tern (FP 4)) brings **analysis version 4.0** with a new sharpness model trained for Kestrel and optional head-visibility and foliage-cover influence, **15 interface languages** with translated bird names, expanded **favorites** workflows, **video scenes** on the timeline, **lifetime photography stats** and **Kestrel Rewind**, **hierarchical species keywords** for Lightroom Classic, **folder descriptions and tags**, a **Compact** grid layout, and a new **About** section in Settings.

## Major Changes

- **Analysis version 4.0, a new quality model, and head/foliage influence.**
  - Every new analysis now scores sharpness with a new quality model trained for Kestrel under **analysis version 4.0**, replacing the older quality scorer switch in Settings.
  - **Head visibility influence** and **Occlusion influence** in **Settings > Star ratings** let you choose how much a clearly visible (or hidden) head and heavy leaves or branches in front of the bird nudge the quality score (**None**, **Slight (default)**, **Moderate**, or **Strong**). Sharpness always counts most, and thin twigs across a clear bird do not count as occlusion.
  - In the scene viewer, small chips beside the Accept/Reject toggle (such as **Head visible** or **Leaves in front**) show what affected each photo's score. Hover a chip to see the base Sharpness score and the factor's exact change; click it to jump straight to **Settings > Star ratings**.
  - In **Cull mode**, **Starting picks** adds two **What counts besides sharpness** sliders (**Visible head and face** and **Leaves or branches in front**) for the current pass, updating the quality histogram, accepted count, and filmstrip live as you drag.
  - **Fast folder upgrades to analysis version 4.0.** Folders from analysis version 2.x or 3.x can upgrade in place from their saved crops (**Upgrade to 4.0** on a folder header, **Upgrade to analysis version 4.0** in **Folder Actions**, **Upgrade all** in the sidebar, or **Upgrade to analysis version 4.0 (fast, keeps your culls)** in the Analyze dialog) with no RAW decoding. Upgrades go straight into the analysis queue; folders that need a full re-analysis instead are skipped with a notice. Your decisions, star ratings, and edited tags are kept, and each database is backed up first.
- **15 interface languages and translated bird names.**
  - **Settings > General > Language** adds 15 interface languages alongside English (**Deutsch**, **Français**, **Español**, **Português (Brasil)**, **Русский**, **日本語**, **简体中文**, **हिन्दी**, **বাংলা**, **தமிழ்**, **മലയാളം**, **Bahasa Indonesia**, **ไทย**, **Tiếng Việt**, and **Kiswahili**), plus **Same as my computer**.
  - **Settings > General > Bird names** lets you display species names in 27 languages from the IOC World Bird List (or follow the interface language), while keeping English names in saved tags, XMP exports, and searches so your library stays consistent.
  - **Send feedback** adds an **A translation problem** tile for reporting awkward or incorrect translations along with the active language and screen.
- **More ways to work with your favorites.**
  - A collapsible **Favorites** strip appears above each folder's timeline showing all favorite photos (and favorite videos) in capture order, with **Open all in \<editor\>** to open the originals together.
  - Clicking any photo in the **Favorites** strip opens a **Favorites** view in the scene viewer where you can step through all favorites in the folder, accept, reject, or star-rate them as usual, and click **View in scene** to jump to that photo's scene.
  - **Copy or move favorites to another folder.** Choose **Copy favorites to a folder…** in **Folder Actions** (or **Copy to a folder…** from Cull mode's **Favorites** list) to copy — or turn on **Move instead of copy** to move — your favorites along with their matching RAW, JPEG, and `.xmp` sidecar files. Files already in the destination are never replaced: identical files are skipped, name conflicts are saved with `-2`, `-3`, and so on, and rejected favorites are copied but never moved.
  - **Write favorites into photo metadata.** **Write Photo Metadata** adds a **Favorite** field (on by default), writing `kestrel:Favorite` and the `Kestrel|Favorite` keyword to `.xmp` sidecars and embedded JPEGs without changing star ratings or Accept/Reject color labels. Un-favoriting a photo clears the tag the next time metadata is written.
- **Video scenes on the timeline.**
  - Videos sitting alongside your photos (including MP4, MOV, M4V, WebM, AVI, MTS, MKV, and other common camera formats) now appear as read-only video cards on the timeline and in capture-time sort, showing a paused frame thumbnail and duration badge.
  - Click a video to open the full-screen video viewer (`Space` plays or pauses, Left/Right arrows step between videos in the folder, `F` marks a favorite). Formats the built-in player cannot decode offer **Open in your video player**.
  - Kestrel never modifies, moves, tags, or culls video files; favorites are stored separately in Kestrel's folder data. Use **Show videos** in the **View** menu to show or hide them.
- **Lifetime photography stats, optional account sync, and Kestrel Rewind.**
  - A new **Settings > Stats** section summarizes every folder you have opened or analyzed since v7.4.0: total photos processed, hours of analysis, **Your top 5 species** (**By photos** or **By scenes**), **Culling** (**Kept**, **Rejected**, **Favorites**, **Opened in your editor**), **Birds and wildlife**, **How you photograph** (**Photos per burst**, **Photos per day out**, **Photographing since**), and **Folders in your stats** (with **Remove** and **Add back** per folder). Stats are collected whenever a folder is loaded, and the section shows how many folders are counted so far.
  - **Share your stats** saves clean **Overview** and **Top 5 species** PNG cards containing only your numbers and species, never folder names or paths, with the top bird's photo framed square so it isn't cut off.
  - When signed in, an opt-in **Sync my stats to my account** switch (off by default) syncs only counts, dates, and English species names across computers, with a **Delete synced stats** option. Bird thumbnails and folder locations stay on your computer.
  - **Kestrel Rewind** turns a year of bird photography into a shareable recap of up to seven cards: your year in numbers, top species by photos and by scenes, busiest month, days out, culling, and a summary. Open it from **Settings > Stats** (with **Add folders** to scan a folder of previously analyzed outings) or from a corner notice in December and early January that hides itself after a few seconds. Step through the cards with the arrows and use **Save image** or **Save all**.
- **Hierarchical species keywords and Metadata export settings.**
  - A new **Settings > Metadata export** section holds your **Default fields to write** (preselected in **Write Photo Metadata** and used when finishing a Cull mode pass) and **Species keyword layout**.
  - Choose **Grouped by family** to export a single family-grouped hierarchy (with an optional **Top-level keyword**, `Birds` by default, or blank to start at the family name) for Adobe Lightroom Classic while keeping flat names in `dc:subject` so Lightroom imports the tree without duplicates, or keep **Separate branches (default)**.
- **Folder descriptions, user tags, and matching-folder search.**
  - An inline bar beneath each folder header on the timeline lets you click to add a short description (**Click to add description…**) and comma-separated tags (**Click to add tags…** / **+ Add tags…**).
  - Searching now matches folder descriptions and tags as well, showing a collapsible **Folders that matched your query** panel above search results with **Load only this folder** to isolate that shoot.
- **Compact grid layout and Settings > About.**
  - **View > Layout** adds a **Relaxed** (default) / **Compact** toggle so you can pack more scene cards and time headers on screen at once.
  - A new **Settings > About** section shows the app version, release name, analysis version, and system, **Copy version info**, an update notice when a newer release is available, and open-source credits for the models, bird lists, and software Kestrel builds on.

## Minor Changes

- On Windows, **Report a problem** in the GPU-mode strip now includes your graphics adapter names, vendors, and driver versions in the report text even when Enhanced GPU Performance setup has never been run.
- When a folder you pick cannot be opened or read (for example because it is a single file, missing, or blocked by macOS folder permissions), Kestrel now shows a toast explaining why instead of treating the folder as empty, and logs the reason. Direct-download macOS builds also include folder-access permission prompts for Desktop, Documents, Downloads, removable volumes, and network volumes.
- The scene viewer's focus-on-bird hint now displays your actual bound shortcut key, and hides the undo hint when no key is bound.
- Fixed black video thumbnails on the timeline by displaying the paused video element directly rather than copying GPU-decoded frames to a canvas.
- Folder upgrades and new analysis runs now wait for each other cleanly in the queue instead of colliding on shared models, and cancelling a queued upgrade takes effect right away.
- **Enhanced GPU Performance** setups now stay valid across app updates as long as the validated models and ONNX Runtime are unchanged. When a setup does go out of date, Kestrel offers to run setup again at startup. Upgrade logs now record which GPU mode was used.
- The **Favorites** strip now updates as soon as you favorite or un-favorite a photo, and the folder description, tags, and Favorites strip take up less space. Folder tags use the same compact chip style as species tags.
- Finishing a Cull mode pass now writes the **Favorite** field to metadata like **Write Photo Metadata** does.
- Copying or moving favorites, moving rejects, and embedding metadata into JPEGs now skip files that are links pointing outside the folder.
- Fixed folder tags being cleared when you clicked away from the description field.
- Species thumbnails in Stats and Kestrel Rewind now pick favorite photos first, then accepted photos, then highest quality, and never use rejected photos. Unconfirmed scenes only count secondary species when they appear in at least half of the scene's photos (and at least two frames).
- Lifetime photography stats now catch up automatically for folders that were opened while an analysis or Cloud Compute merge was still writing, and milestone prompts lead with your top three species and culling stats when available.
- Code-quality and test improvements: translation completeness checks added to the repository's quality checks, page-size and style baselines tightened, test data isolated from user app folders, Windows UTF-8 test fixes, and new unit and integration tests across the added features.

---

## 3-Bullet Summary (for version.json)

1. Analysis version 4.0 with a new sharpness model, optional head-visibility and foliage-cover influence, and fast upgrades from saved crops.
2. 15 interface languages and 27 bird-name languages, plus lifetime photography stats, Kestrel Rewind, and video scenes on the timeline.
3. Expanded favorites workflows (Favorites strip, browsing view, copy/move to folder, metadata export), Lightroom family-grouped species keywords, folder notes and tags, Compact layout, and Settings > About.

## In-App WHATS_NEW Items (for analyzer/js/welcome.js)

- '<b>Analysis version 4.0</b> brings a new sharpness model trained for Kestrel, optional head-visibility and foliage-cover influence in Settings and Cull mode, and fast folder upgrades from saved crops.'
- '<b>15 interface languages &amp; translated bird names</b>: switch the interface language and bird common names in <b>Settings &rarr; General</b>.'
- '<b>More ways to use Favorites</b>: browse favorites in the new <b>Favorites</b> strip above each folder, copy or move them (with RAWs and sidecars) to another folder, and export favorites into photo metadata.'
- '<b>Video scenes on the timeline</b>: camera videos appear beside your photos at their capture time and play in a built-in full-screen viewer.'
- '<b>Your stats and Kestrel Rewind</b>: see your lifetime photography stats in <b>Settings &rarr; Stats</b>, and turn your year in birds into shareable <b>Kestrel Rewind</b> cards.'
- '<b>And more</b>: export family-grouped species keywords for Lightroom, add folder descriptions and tags, and try the new <b>Compact</b> layout.'

### Headline for in-app banner
`New in v(Arctic Tern (FP 4)) — Analysis 4.0, 15 languages, Favorites export, video scenes & Kestrel Rewind!`
