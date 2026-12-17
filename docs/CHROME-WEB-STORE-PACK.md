# Chrome Web Store pack — the exit from Developer mode

Until Visaly is in the Chrome Web Store, Chrome forces every user
through Developer mode → Load unpacked → choose a folder. An
**unlisted** store listing removes all of that: Add to Chrome → Add
extension, in the profile the person already uses. Everything that
can be prepared without the owner's account is prepared:

- `python3 scripts/package_store_extension.py` — rebuilds the
  extension, packs `extension/visaly-extension.zip`, and verifies it
  (manifest at the root, MV3, exactly the extension files — no
  `README.md`, no `build.json` stamp — localhost-only standing
  access, no remote code). The zip is reproducible: the same tree
  packs to the same bytes. Run it right before uploading so the zip
  is fresh; note the SHA-256 it prints.
- `extension/store/listing.md` — name, descriptions, single-purpose
  statement and per-permission justifications, paste-ready.
- `extension/store/privacy-policy.md` — draft policy (add a contact
  email, publish it at a public URL, paste that URL in the listing).
- `extension/store/reviewer-notes.md` — test instructions that state
  the localhost dependency up front.
- `extension/store/screenshot-checklist.md` — exactly which
  screenshots to capture, with no personal data.

## What only the owner must do (plain words)

1. Create a Chrome Web Store developer account with your own Google
   account and pay Google's one-time developer registration fee
   (US$5 at the time of writing; Google sets the amount). Identity
   verification may be asked for. Nobody else can do this for you,
   and Visaly must never ask for that password or card.
2. In the developer dashboard, add a new item and upload
   `extension/visaly-extension.zip` (built by the script above).
3. Paste the listing copy from `extension/store/listing.md`, upload
   the screenshots from the checklist, and set visibility to
   **Unlisted**.
4. Publish the privacy policy draft at a public web address (add your
   contact email first) and paste its URL into the listing; paste the
   reviewer notes into the review-notes field.
5. Submit for review and answer any reviewer questions (the expected
   one is the optional broad host access — the answer is in the
   listing copy: it is optional, user-granted, and revocable).
6. When approved, copy the listing URL and set it as
   `VISALY_EXTENSION_STORE_URL` (or `extension.store_url` in
   policy.json). The portal guide then collapses to Add to Chrome →
   pair → Allow, and the Developer-mode steps disappear for store
   installs. Verify once in a multi-profile Chrome that Add to Chrome
   lands in the chosen profile.

Nothing here publishes anything by itself: no account is created, no
fee is paid and no submission is made until the owner does the steps
above.
