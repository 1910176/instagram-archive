---
name: visual-material-annotation
description: Build, annotate, analyze, or extend reusable visual material libraries and scene indexes from photo sets, image archives, social-media carousels, reference sheets, or Notion galleries. Use for detailed image-by-image observation, scene and mood tagging, continuity groups, story or simulator illustration retrieval, public-image-based character/aesthetic analysis, and resumable batch updates. 适用于照片素材库、人物图库、社媒帖子轮播、场景索引、模拟器配图与逐图标注。
---

# Visual Material Annotation｜视觉素材库标注

## 1. Define the deliverable

- Check the user's current request, project-specific preferences, existing schema, prior annotations, and original source inventory. Reuse conventions rather than inventing a competing format.
- Confirm the scope if explicitly requested before starting writes. Establish counts of posts, static images, video placeholders, duplicates, and inaccessible originals; read only relevant records.
- Separate neutral observation, interpretive aesthetic analysis, and fictional use. User-specific tastes and character interpretations belong in project context, never in this general skill.

## 2. Inspect actual media

- Open the actual image for every record; do not infer its contents from filename, caption, date, surrounding images, thumbnail color, or generated metadata alone. Prefer authorized existing copies; do not re-download or re-upload an already accessible original.
- Inspect in small groups (normally 4–10 images; smaller for large files) and retain the stable ID alongside each image. For Notion, read the card and the actual embedded image/file reference, not only the text returned by a database query.
- If the image cannot be viewed, record the reason and mark it for review rather than fabricating detail. For a video with only a static cover, describe only that cover as such; leave missing video slots intact. Never claim to have watched motion or heard audio without access.
- Distinguish what the image shows from what its caption or other source establishes. A post date is not necessarily the capture date. Do not infer a real person's private relationships, inner emotions, identity of unfamiliar people, or motives as fact from an image.

## 3. Annotate with a consistent schema

Use existing property names and allowed option values if a library exists. Map the following concepts to the schema; do not change unrelated views, original metadata, or taxonomy without reason. See [field guide](references/annotation-fields.md) for examples.

- Stable source ID, human-readable batch/post/frame number, source link, caption, date, original file, media kind, and order: retain as-is.
- Descriptive title: a short frame-specific description, not generic praise or a repeated caption.
- Visible details: action, expression/gaze if visible, posture, framing, camera angle, clothing/accessories, objects, setting, lighting/color, companions or traces of a photographer. Use details useful for retrieving the specific image, not a checklist of irrelevant objects.
- Primary scene and multi-select scene tags; viewpoint (selfie, mirror, other photographer, group, first-person view, composite, unknown).
- Visual mood: observable aesthetic impression, not a claim about someone's psychological state. Select a small set of discriminative labels.
- Usage channel: distinguish plausible fresh selfie/first-person photo, existing image forwarded from elsewhere, social post, and narrative illustration. Other-shot images cannot be newly photographed by the person depicted without a plausible camera/photographer.
- Interaction or narrative context: tags and one concrete fictional use or retrieval cue, grounded in what the image permits. Do not prewrite a player's reaction; don't force romantic meanings onto ordinary images.
- Continuity: group only frames supported by shared attire, environment, objects, or visual cues; make uncertainty explicit. Note constraints such as time of day, clothes, companions, setting, viewpoint, visible device, or scene mismatch. A group suggests possible continuity, not proof of capture order.
- Highlight exceptional or easily missed details only when they matter to the user's stated taste or retrieval scenario. Mark analysis complete only after the actual image was reviewed and required fields were written.

## 4. Save incrementally, verify, resume

1. Fetch the real database schema and existing sample rows. Select the existing records by stable identifier and approved batch; never blindly create duplicate cards.
2. Record a progress checkpoint (total, processed, missing/blocked, next post/frame). Use original post order for context, but save smaller inspected groups immediately. Preserve photos, original links, captions, old records, and unrelated entries.
3. Update only intended annotation fields, in batches supported by the tool. Read back each batch by IDs, verify exact count/status and expected key fields; do not label an unverified batch complete. When a write is uncertain, check existing rows before retrying.
4. Save a completed small group before beginning another; treat verified database status and stable IDs as the authoritative checkpoint, including after interruption. Keep progress visible in the user's existing Notion page/database or agreed progress location; stop or pause on access failure or explicit user direction. Report actual saved versus pending counts, not an optimistic estimate.
5. On resume, query the saved status and stable IDs. Skip verified completed records; resume the first incomplete one. If the user wants to conserve quota, use the existing media and work in small bounded checkpoints; do not launch unrequested heavy jobs.

## 5. Synthesize and make retrieval useful

If requested, create a separate analysis with concrete image references, comparing individual frames and carousel sequences, recurring visual choices, ordinary daily life, styling, gestures, humor, public self-presentation, and changes across batches. Use precise visual evidence and the user's relevant preferences; distinguish plausible interpretations from speculation and fictional characterization. Before writing, review the relevant earlier analyses and long-term subject dossier. Distinguish new observations, corroboration, and counterexamples; cite specific frames rather than repeatedly restating prior traits. Keep batch analysis separate from the cumulative dossier, and add only genuinely new, supported findings to that dossier when its update is requested.

Prefer directly embedded existing image references in analytical prose, with stable card links and frame numbers. Arrange relevant sequences/comparisons side by side (typically 2–3 columns); show only evidence used in the analysis. In Notion, use the existing native image/file reference from the source card rather than uploading a duplicate, and verify the file identity and embedded count after writing. If native reuse is unavailable, retain a card link; never replace it with an expiring URL. Do not invent biographical facts or present fiction as reality.

Build or refresh the scene index for practical retrieval: by interaction, visual mood, viewpoint, usable channel, and continuity group; include a per-post list keyed to stable IDs with links to cards and original posts. When requested, export a compact portable Markdown index with the same fields and links. Include usage rules: first match the actual story situation, viewpoint/credible camera and upload channel, and continuity (setting, clothes, companions, time); only then prioritize mood and beauty. Reopen the actual image immediately before using it and reject conflicts. If no appropriate image exists, continue without one rather than shoehorn a visually appealing mismatch into a scene.

## 6. Acceptance checks

- Reconcile the complete requested inventory, including missing media and any unresolved access issue.
- Check distinct IDs, required field completeness, and that no unviewed images are marked analyzed.
- Verify a few specific retrieval queries across multiple tags and channels; test a pair of linked frames, a clothing/setting conflict, and a no-match case.
- Confirm the final gallery, analysis and index links and report counts of completed and pending records. Do not claim total completion without readback evidence.
