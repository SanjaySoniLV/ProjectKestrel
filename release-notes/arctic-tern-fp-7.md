# v(Arctic Tern (FP 7)) — 2026-12-22

v(Arctic Tern (FP 7)) sends more of what Kestrel knows to Perch: the species it suggests for scenes you haven't confirmed, how sure it is of each one, and your favorites. Capture times on newly published perches are the camera's own time. In Cull mode, the photo you selected with the keyboard stays selected. Kestrel also asks for feedback, donations and stories on one shared schedule, and the thumbs up/down on sharpness is gone.

## Major Changes

- **Perch gets Kestrel's suggested species.**
  - Scenes you haven't confirmed now upload with the species and families Kestrel suggests, and Perch shows them as suggestions in a lighter tag. Before, a scene with no species set by you had no species on Perch.
  - The names are the ones you see in Kestrel, with your confidence threshold applied. Each suggestion also carries its species match, which is how sure Kestrel is of the name.
  - **Species confidence appears only on perches published from FP 7 onward.** Perches you have already published do not get it.
  - Names you confirmed always take priority and are sent without a species match. If you confirm a scene after publishing, Kestrel offers to send the change to the perch, even when the names stayed the same.
- **Favorites go to Perch.** When you publish an outing, Kestrel now tells Perch which photos you marked as favorites. Best photos count as favorites, but Perch is not told which ones are Best.
- **Capture times on Perch are the camera's own time.** Cameras don't save a time zone, so Kestrel now sends the time exactly as the camera wrote it, and it is not converted for each visitor. This applies to perches published from FP 7 onward.
- **Cull mode keeps your keyboard selection.** When you moved through photos with the keyboard, the strip could scroll under a still mouse pointer and select a different photo. Now the pointer only takes over when you move it onto another photo or click one. Contributed by [capecodnative](https://github.com/capecodnative) in [PR #315](https://github.com/SanjaySoniLV/ProjectKestrel/pull/315). Thank you!

## Minor Changes

- **Kestrel's cards share one schedule.**
  - A small card in the corner may ask for feedback, a donation or your story of how you use Kestrel, or tell you about Perch. You see at most one card every 30 days, and each kind at most once every six months.
  - The first card waits until you have used Kestrel on at least three days. Cards don't appear while an analysis is running, in Cull mode or over an open dialog.
  - The pop-up that marks how many photos you have analyzed follows the same 30-day gap and appears at fewer milestones.
  - After you open the donation page or choose **I've already donated**, Kestrel doesn't ask for a donation for six months. The Mac App Store version never asks for one.
  - The donation link now includes which button opened it. It says nothing about you.
- **The thumbs up/down on sharpness is removed**, along with the window for ranking bird crops. If you shared crops with an earlier version, you can still see the list and delete them from the server in **Settings > Privacy**, under **Bird crops you shared**.
- The feedback form has a new type, **My story**, with a box to tick if it may be shared on the Kestrel website. The email field is now next to the message and is still optional.
- What's New groups the changes that users suggested under **Suggested by you**, and has buttons to send a suggestion or your story.
- The waxbill family is now called **Waxbill/Munia sp.** instead of "Scaly-breasted Munia", which is one species in it. Folders you have already analyzed show the new name too.
- The new text in this release is translated into the 15 interface languages.

---

## 3-Bullet Summary (for version.json)

1. New Perch uploads include Kestrel's suggested species with how sure it is of each, your favorites, and the camera's own capture times.
2. Cull mode keeps the photo you selected with the keyboard, even when the strip scrolls under the mouse pointer (contributed by capecodnative).
3. Feedback, donation, Perch and story cards share one schedule, at most one every 30 days, and the thumbs up/down on sharpness is removed.

## In-App WHATS_NEW Items (for analyzer/js/welcome.js)

Project Kestrel card:

- '<b>Perch uploads carry more</b>: perches you publish from this version on include your favorites, the species Kestrel suggests for scenes you haven’t confirmed, and how sure it is of each. Perches you already published don’t change.'
- '<b>Capture times on Perch</b> are now your camera’s own time, the same for every visitor.'

Project Kestrel card, "Suggested by you":

- '<b>Steadier Cull mode</b>: the photo you select with the keyboard stays selected when the strip scrolls under the mouse pointer. Contributed by capecodnative on GitHub.'

Perch card (tag: What’s new):

- '<b>A new look</b>: a cleaner page with a species list, sharper close-ups of each bird, and a <b>slideshow</b> for perches and groups.'
- '<b>Make it yours</b>: choose a theme and a cover photo, and add a place and a link to your eBird checklist.'
- '<b>Easier to share</b>: save an image of your perch for an Instagram post or story, and get an email when someone you follow publishes, if you ask for it.'
- '<b>I’d love to hear what you think.</b> Use the <b>Feedback</b> button on any Perch page to tell me what you like and what’s missing.'
- Link: 'See what’s new on Perch →' https://projectkestrel.org/notes/perch-update-2026/

### Headline for in-app banner
`New in v(Arctic Tern (FP 7)) — suggested species, favorites & camera time on Perch!`
