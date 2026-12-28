# v(Greater Roadrunner) — 2026-12-28

**Greater Roadrunner is the fastest Kestrel yet.** On my own laptop, everyday photos analyze up to 4x faster and flocks even faster than that. You can also start analyzing while your card is still copying. Folders you've already analyzed stay as they are, with nothing to redo.

## Major Changes

- **Much faster analysis.** Kestrel now works on the next photo while it finishes the current one, and its models run faster on Windows GPUs.
  - On my Intel laptop with enhanced GPU performance, photos with one bird went from 2.05 to 0.49 seconds each, not counting the time to load the models.
  - A set of 40 flock photos, analyzed with 10 birds each, went from 7 and a half minutes to about 1 minute.
  - Your computer will differ. The gain depends on your GPU, your camera and how many birds are in each photo.
  - In a 100-photo test, Kestrel's peak memory use dropped from 8.4 GB to 5.6 GB.
  - If the GPU fails during analysis, Kestrel goes back to one photo at a time on its own.
- **Analyze while your photos are still copying.** Add the folder and start. Kestrel analyzes each photo once it has fully arrived.
  - The queue shows how many photos are done so far. Analysis ends 30 seconds after the last new photo, or when you click **Finish now**.
  - Photos can arrive in any order and still end up in the right scenes. This also fixes scenes in folders you analyze in several parts.
  - Scenes you've named, tagged or reviewed are never split or merged.
- **Faster RAW loading.** Kestrel has a new built-in RAW decoder for most Canon, Sony, Nikon, Fujifilm, Olympus/OM System, Panasonic and DNG files.
  - It also analyzes files from the Sony A7 V, which Kestrel couldn't open before, and gets the colors right for the Canon EOS R6 Mark III.
  - Nikon High Efficiency (HE and HE*) files still use the JPEG your camera saves inside the RAW file. [Learn more](https://projectkestrel.org/docs/nikon-unsupported-raws/)
- **Help when a graphics driver keeps crashing (Windows).** After two crashes in a month, Kestrel tells you that the driver is the cause and offers to use the CPU or open a troubleshooting guide.

## Before You Analyze

- **If you use enhanced GPU performance,** run setup again in **Settings > Performance**. Until you do, Kestrel uses standard GPU acceleration.
- **If you don't have a GPU and used the Fast detection model,** analysis may take longer. **Fast** has been retired, and Kestrel now always uses the more accurate model.

## Minor Changes

- **Fewer wrong names in mixed flocks.** In multi-subject mode, an extra species needs to appear in two photos, or be at least 90% certain in one, before it's added to the scene. This applies to folders you've already analyzed too, and names you confirmed stay.
- Photos analyzed with Cloud Compute are no longer analyzed again by mistake when you run the same folder on your computer.
- The live analysis view keeps each photo up long enough to see its birds and labels. It skips some photos to keep up, but every photo is analyzed.
- The models that come with Kestrel take up about 340 MB less space.
- The new text is translated into the 15 interface languages.

## Also new if you're coming from v7.5.0

The [v7.6.0](https://projectkestrel.org/notes/arctic-tern-fp-6/) and [v7.7.0](https://projectkestrel.org/notes/arctic-tern-fp-7/) release notes have the details.

- **Large libraries are much faster** to scroll, search and sort.
- **Best picks:** press **Shift+F** to mark a **Best** photo, one level above **Favorite**.
- **Species row:** check and fix each species above the photo, or press **T** to pick one with the keyboard. **Check species** in Cull mode shows only the scenes that need a look.
- **Reject undecided** in Cull mode rejects only the photos you haven't decided yourself.
- Tap **Alt** to see the key hints on the controls.
- **The redesigned Perch:** perches you publish include your favorites, suggested species and your camera's own capture times.
- **Fewer prompts:** Kestrel asks for feedback and donations less often.

---

## 3-Bullet Summary (for version.json)

1. Much faster analysis: up to 4x faster on everyday photos and even more on flocks.
2. Start analyzing while your card is still copying. Kestrel picks up new photos as they arrive.
3. Faster RAW loading for most cameras, and help when a graphics driver keeps crashing on Windows.

## In-App WHATS_NEW Items (for analyzer/js/welcome.js)

Already in `welcome.js`. They cover about the past month of updates.

### Headline for in-app banner
`Greater Roadrunner: our fastest release yet`
