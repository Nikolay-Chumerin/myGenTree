# Usability improvement plan

A critical usability review of myGenTree (version 0.11.0), followed by a plan you can carry out one step
at a time. Every step is self-contained. It names the problem, the change, the files involved, how to
tell it is done, and which tests to add. Tick a step's checkbox when it is merged.

## How to use this document

- Take the next unticked step whose dependencies are done. One step means one branch
  (`feature/…`, `fix/…` or `refactor/…` off `main`), as `.github/copilot-instructions.md` requires.
- Every step must keep the house rules:
  - UI strings go through `_()` and get a Russian entry in `mygentree/i18n.py`.
  - Every POST form includes `{{ csrf() }}`.
  - No external or CDN assets.
  - Data changes go through `storage.save()`.
  - Tests go in the matching `tests/test_*.py` file.
- **Done** means `python3 -m pytest` passes, the acceptance checks below hold in a browser at both 1280 px
  and 390 px (phone), and the Russian UI has no untranslated strings.
- User-visible steps bump the version after merging. Small steps can share one release.
- Effort: **S** is up to half a day, **M** is 1–2 days, **L** is 3 days or more.

## Who uses it and for what

| User | Context | Main tasks |
|---|---|---|
| **Archivist** (the owner) | Desktop, long sessions, hundreds to thousands of people | Enter and correct people, events, unions and photos; import and merge GEDCOM; keep backups |
| **Relative** | Phone or tablet, short visits, not a genealogist | Find a person, browse the tree, look at photos, sometimes fix a date or add a child |
| **Administrator** | NAS or desktop install | Sync, backup and restore, settings |

The design goal: **browsing is effortless for the relative, and data entry is fast and safe for the
archivist.** Most findings below hurt one of these two.

## Findings

Severity: 🔴 high (data loss, blocks a core task, or fails at scale) · 🟠 medium (friction in a frequent
task) · 🟡 low (polish or consistency).

| # | Sev | Finding | Evidence |
|---|---|---|---|
| F1 | 🔴 | **Validation errors throw the user's input away.** Server-side checks call `abort(400)` and render a bare error page with "Go back" (`javascript:history.back()`). Whether the form survives depends on the browser's cache. A person form with ten events can be lost because of one bad field. | `forms.py:35,49,67,75,85`; `views_people.py:473–546`; `templates/error.html` |
| F2 | 🔴 | **Choosing a person does not scale.** Every "pick a person" control is a native `<select>` holding the whole tree: the relate forms, the tree's *Focus*, the export pages and *Start person*. A profile page renders about 6 such selects (Add parent, sibling, partner, child, plus one per union), so a 2,000-person tree sends over 12,000 `<option>`s per profile. There is no type-to-filter on phones, and two people with the same name and no birth date look identical. | `_macros.html` `person_select`, `relate_fields`; `person.html` add-rel blocks; `tree.html` Focus select; `data.html` |
| F3 | 🔴 | **The event editor is hostile to non-genealogists.** It is a six-column table with exactly two blank rows; for more events you must save and reopen. Removing an event means ticking an unlabelled ✕ checkbox. Dates must be typed in GEDCOM notation (`ABT 1850`, `BET 1850 AND 1852`), and there is no feedback on how a date was understood until after saving. On a phone the table scrolls sideways. | `_macros.html` `event_rows`; `.event-editor { overflow-x: auto }` |
| F4 | 🔴 | **Destructive actions cannot be undone, and some don't even ask.** Deleting a person says outright that no copy is kept. *Unlink partner*, *Unlink from parents*, *Remove photo*, *Remove* media and *Merge unions* are single-click POSTs with no confirmation and no undo. | `confirm_delete.html` hint; `person.html` unlink, merge and photo forms; `media_block` |
| F5 | 🟠 | **Unions are edited elsewhere and behave differently from people.** Since 0.11.0 a person is viewed and edited in place, but a union still opens a separate form page. That page cannot add a child ("Add children from a partner's profile"), cannot add a partner, and its way back only leads to the first partner. It has no `back` handling, so starting from the tree or from the second partner loses your place. | `family_edit.html`; `views_people.py` `family_edit` |
| F6 | 🟠 | **Pages mix unrelated things.** *Settings* holds preferences, "About this installation", sample data and the **validation report**, which is really data-quality work, so the warnings link on *People* leads to Settings. *Data* is one long page with four unrelated tools (import, export with three different forms, backup, sync). | `settings.html`, `data.html`, `people.html:9` |
| F7 | 🟠 | **The people list is search only.** You cannot sort it by birth or death date, filter it (living, missing dates, no portrait, no parents) or page through it, and all rows render at once. The surname cloud pushes the list below the fold. Row actions are tiny lowercase links ("tree edit"). | `people.html`; `views_people.py` `people_list` |
| F8 | 🟠 | **No feedback while uploading.** Portrait and photo uploads submit as soon as a file is picked (`onchange="this.form.submit()"`), with no progress or busy state; a 10 MB photo over Wi-Fi looks frozen. Success messages cannot be dismissed and stay until the next page. | `person.html` portrait and photo forms; `base.html` flash; `.flash` CSS |
| F9 | 🟠 | **Quick-adding a relative can create duplicates.** "or create" makes a new person without checking whether one with the same name and birth year already exists. Import has duplicate detection; manual entry does not. | `relate_fields`; `views_people.py` `person_relate` |
| F10 | 🟠 | **The tree toolbar wraps on phones and is hard to use there.** The toolbar (zoom ±, Fit, layout, names, plus a long hint) wraps to several lines, and *Focus* and *Generations* sit in a form above the tree, so the tree gets the smallest share of a small screen. The tree has no search ("where is Anna?"). | `tree.html` controls and toolbar; phone screenshot |
| F11 | 🟡 | **Small bugs and rough edges.** The *Data* page's `<title>` is rendered as `Данные</div>`: a stray `</div>` inside `{% block title %}`. "Go back" on the error page is `javascript:history.back()`, which does nothing when the page was opened directly. | `data.html:3`; `error.html` |
| F12 | 🟡 | **Wording is inconsistent.** "Union", "family", "Partners & children" and "Edit parents' union" all name the same thing. "Delete", "Remove" and "Unlink" are used with overlapping meanings. Lowercase row actions ("tree", "edit") clash with Title-case buttons elsewhere. | templates, `i18n.py` |
| F13 | 🟡 | **Accessibility gaps.** There is no skip-to-content link. Icon-only buttons rely on `title`. Dialogs aren't checked for focus return. Nobody has run an automated audit (axe/Lighthouse), and dark-theme muted text may fall below 4.5:1 contrast. | `base.html`; `app.css` |
| F14 | 🟡 | **Fusing view and edit costs one click for frequent quick actions.** Adding a child now takes *Edit*, then *Add child*. This is the right default, but archivists who add many relatives feel it. | `person.html` (`edit-only`) |

What already works well and must not regress:
- The tree works with both mouse and touch, and has a card actions menu.
- The view/edit fusion shipped in 0.11.0.
- Shared group-photo portraits.
- Search that ignores case and treats ё and е alike.
- Previews and safety snapshots before import or restore.
- Sync guidance written for non-technical users.
- Russian-first i18n.
- No external assets.

## Principles for every step

1. **Never lose typed input.** On an error, show the form again with the values kept and the message next
   to the field.
2. **Prefer undo to confirmation.** Undo for frequent reversible actions; a confirmation only for
   irreversible or bulk ones.
3. **One way to edit each kind of record.** People and unions edit in place on the page that shows them.
4. **Scale to 5,000 people.** No control may render the whole tree into the page.
5. **Phone first for browsing, desktop first for data entry.** Both must work.
6. **Progressive enhancement.** Every core task still works without JavaScript (forms post normally);
   JavaScript makes it nicer.

---

## Roadmap

Phases are ordered by value per effort. Steps inside a phase are independent unless *Depends* says
otherwise.

### Phase 0 — Quick fixes (one release)

- [x] **0.1 Fix the Data page title and the error page's way back** (F11) · S · `fix/ux-quick-fixes`
  - *Change:*
    - Remove the stray `</div>` from `data.html:3`.
    - In `error.html`, link back to the referring page when it is a local URL (`auth.local_url`, passed by
      the error handlers), and otherwise to People.
  - *Accept:* the browser tab reads "Данные · myGenTree", and "Go back" works on a directly opened error
    URL.
  - *Tests:* `test_web.py` checks that the `<title>` of `/data` contains no `<`.
- [x] **0.2 Dismissable, self-hiding success messages** (F8) · S
  - *Change:*
    - Give each flash a ✕ button.
    - Success messages fade out after about 6 s unless hovered or focused; errors stay.
    - Add a `category` to `flash()` calls that report problems.
  - *Accept:* the message disappears by itself, and a screen reader still announces it (`role="status"`).
  - *Tests:* the template renders a close button.
- [x] **0.3 Confirm one-click destructive actions** (F4, interim until 4.1) · S
  - *Change:* add `onsubmit="return confirm(…)"` (the pattern used in `data.html`) to *Unlink partner*,
    *Unlink from parents*, *Merge unions*, *Remove photo*, *Remove* media and *Remove portrait*. The
    message names the person or file.
  - *Accept:* none of these actions happens on a single click.
  - *Tests:* the markup carries `onsubmit` on those forms.
- [x] **0.4 Busy state for uploads** (F8) · S
  - *Change:*
    - When an upload form submits, disable its button, show "Uploading…" with a CSS spinner, and set
      `aria-busy`.
    - Reject files over `MAX_CONTENT_LENGTH` on the client before uploading, so a huge photo doesn't end
      in a 413 page. The limit is exposed in a `data-max` attribute.
  - *Accept:* a large upload shows progress, and a file over the limit is refused instantly with the
    limit named.

### Phase 1 — Never lose work

- [x] **1.1 Form-level validation that keeps input** (F1) · M · `feature/inline-validation`
  - *Change:*
    - Add a `forms.FormError(field, message)` exception, raised by `apply_person_form`,
      `parse_events` and the relate parsing instead of calling `abort(400)` for user mistakes. Keep
      `abort(400)` only for tampered requests (unknown enum values sent by hand).
    - `person_new`, `person_edit`, `person_relate` and `family_edit` catch it and render the page again:
      - status **422**;
      - the submitted values kept (build the person dict from `request.form` without saving);
      - the profile in edit mode;
      - the error shown next to the field (`aria-invalid`, `aria-describedby`) plus a summary at the top.
    - For relate forms, re-open the `<details>` (or the tree dialog) that was submitted.
  - *Accept:*
    - Submitting a person with an empty name and three new events shows the error, and all three events
      are still there.
    - Nothing is saved.
  - *Tests:* `test_web.py` checks that the response is 422, the form values are echoed and the tree is
    unchanged. Update the existing 400 assertions where the error is the user's.
- [x] **1.2 Warn before leaving with unsaved edits** · S · *Depends:* none
  - *Change:*
    - Add a `beforeunload` guard while the profile's details form, a union form or the new-person form
      has unsaved changes. Generalise the `dirty` logic from `person.html` into a small shared script
      (`static/forms.js`) that any `form[data-guard]` gets.
    - Remove the duplicated code in `person.html`.
  - *Accept:* closing the tab or clicking a nav link with unsaved changes asks first; saving does not.

### Phase 2 — Scale: a real person picker

- [x] **2.1 People search endpoint** · S · `feature/person-picker`
  - *Change:*
    - Add `GET /api/people?q=…&limit=20&exclude=<id>`, returning `[{id, name, lifespan, portrait}]`.
      Use `tree_ops.search_people`; add birth year and parents' names so namesakes can be told apart.
    - Requires login, as the other `/api` routes do.
  - *Tests:* matching is case- and ё/е-insensitive, `exclude` works, `limit` is capped.
- [x] **2.2 Shared combobox component** (F2) · M · *Depends:* 2.1
  - *Change:*
    - Write `static/picker.js`: an ARIA 1.2 combobox (`role="combobox"`, listbox, arrow keys, Enter, Esc)
      bound to a text input and a hidden `<input name="existing_id">`.
    - Results show a portrait thumbnail, the name, the lifespan and "child of …".
    - Without JavaScript, the macro falls back to the existing `<select>`, but only when the tree has
      at most 300 people; above that it shows a plain search field that posts to the list page.
    - Replace `person_select` in `relate_fields` with this macro.
  - *Accept:*
    - A profile page no longer contains the whole tree; check the HTML size with the sample tree times
      100.
    - The picker can be used with the keyboard alone and on a phone.
  - *Tests:* the profile HTML has no `<option>` per person once over the threshold; a relate post with
    `existing_id` still works.
- [x] **2.3 Use the picker everywhere** · S · *Depends:* 2.2
  - *Change:* the tree's *Focus*, *Settings → Start person*, the export *Focus person* fields and the
    tree's relate dialog (`tree.html`, `tree.js`).
  - *Accept:* no `person_select` with the full tree is left (`grep person_select` finds only the macro
    and the fallback).
- [x] **2.4 Header search with suggestions** · S · *Depends:* 2.2
  - *Change:* the masthead search shows the top 8 matches as you type. Enter on a match opens the
    profile; Enter on free text opens the list, as now.
  - *Accept:* with three keystrokes and Enter you land on a profile.

### Phase 3 — Friendlier event and date entry

- [x] **3.1 Dynamic event rows** (F3) · M · `feature/event-editor`
  - *Change:*
    - Render existing events plus **one** blank row, with an "+ Add event" button that clones a
      `<template>` row and renumbers the `ev-N-*` names.
    - Replace the ✕ checkbox with a labelled "Remove" button that greys the row out and offers
      "Restore", keeping the `ev-N-remove` field for posting.
    - Without JavaScript, keep two blank rows.
  - *Accept:* five events can be added without saving in between; removing is obvious and reversible.
  - *Tests:* posting more than two new events and removed rows (as now) still works.
- [x] **3.2 Event rows as cards on phones** · S · *Depends:* 3.1
  - *Change:* below 640 px each event row becomes a stacked card (Type and Date on one line; Place,
    Description and Notes below) instead of a table that scrolls sideways. CSS only (grid on `tr`/`td`
    with `display:grid`).
  - *Accept:* no horizontal scrolling on 390 px wide screens.
- [x] **3.3 Date helper with live interpretation** · M · *Depends:* 3.1 · `feature/date-helper`
  - *Change:*
    - Next to each date field, show a live, read-only preview of how the date is understood (e.g.
      "≈ 1850", "between 1850 and 1852", "⚠ not a recognised date — will be kept as typed"). Get it from
      `GET /api/date?text=…` using `dates.parse_date`, or by porting the qualifier rules to JS.
    - Add a small qualifier menu (exact, about, before, after, between) that writes GEDCOM keywords for
      the user.
    - Accept localised input (`около 1850`, `до 1900`, `12.03.1901`) and normalise it to GEDCOM on save.
      Extend `dates.py` with the Russian keywords and a `DD.MM.YYYY` form.
  - *Accept:* a relative with no GEDCOM knowledge can enter "около 1850" and see "≈ 1850".
  - *Tests:* `test_core.py` covers the new `dates.parse_date` inputs, including a round trip to GEDCOM.
  - *Done as:* `dates.normalize` (applied on save) rather than widening `parse_date`, so stored values keep
    their meaning; the preview comes from `GET /api/date`. On phones the date now gets its own line in the
    event card, because the qualifier menu does not fit beside the type.

### Phase 4 — Safety net

- [x] **4.1 Undo for deletes and unlinks** (F4) · M · `feature/undo`
  - *Change:*
    - Before any destructive single-record action (delete person or union, unlink, merge unions, remove
      photo or media), write a snapshot with the existing backup mechanism (`storage` safety backups),
      tagged with the action.
    - The flash message gets an **Undo** button that posts to `POST /undo/<snapshot>` and restores that
      snapshot, but only if the tree has not changed since (compare a hash of `tree.json`). Otherwise
      it explains why undo is no longer possible.
    - Prune action snapshots older than 7 days or beyond the last 20.
    - The 0.3 confirmations can then be removed again for unlink and remove; keep them for delete.
    - Update the `confirm_delete.html` wording.
  - *Accept:* deleting a person and clicking Undo restores the person, their links and their portrait
    file.
  - *Tests:* undo after a delete restores everything; undo after a later edit is refused; pruning works.
  - *Docs:* `docs/backup-restore.md`.
  - *Done as:* snapshots live in their own `backups/undo/<token>/` folder (tree plus the removed files and a
    `meta.json`) rather than as `tree-*.json` safety backups, so the restore list stays clean. Merge keeps
    its confirmation along with delete.
- [x] **4.2 Duplicate check when creating people** (F9) · S · *Depends:* 2.1
  - *Change:* when "or create" in a relate form, or the new-person form, matches an existing person (same
    folded given name and surname, and a birth year that is the same or missing), show "Did you mean …?"
    with the matches and a "Create anyway" button. Reuse the import's duplicate scoring
    (`merge.suggest` / `merge._score`).
  - *Accept:* adding "Anna Ivanova, 1902" next to an existing identical record asks first.
  - *Tests:* a matching post returns the suggestion page or fragment and creates nothing; "Create anyway"
    creates the person.
  - *Done as:* `merge.possible_duplicates` (name keys and `_score`). In relate forms the matches are radio
    buttons (pick the existing person, or "No, create a new person") confirmed with the form's own submit
    button, so pressing Enter never picks one silently; the new-person page has a "Create anyway" button.

### Phase 5 — Unions edited in place

- [x] **5.1 Union editing on the profile** (F5, F14) · L · `feature/union-in-place`
  - *Change:*
    - In the profile's edit mode, each union block in *Partners & children* gets an inline "Edit" that
      expands into a form: marriage and divorce events (`event_rows` with family types), notes, each
      child's relation, partner, and adding a child.
    - It posts to `family_edit` with `back` set to the profile.
    - The *Parents* card links to the parents' union in the same way.
    - `GET /families/<fid>/edit` stays for direct links and gains `back` handling plus a back link per
      partner. Alternatively, redirect it to the first partner's profile with the union expanded
      (`#union-<fid>`).
  - *Accept:* the usual union tasks (set the wedding date, change a child to adopted, add a child) can be
    done without leaving the profile, and the user returns to where they started.
  - *Tests:* posting from the profile redirects back; `back` is respected; the old URL still works.
  - *Done as:* an *Edit union* / *Edit parents' union* section (`union_editor` macro) under each union in
    edit mode: events, each child's relation and notes, returning to `#union-<id>`. Partners and children are
    added and unlinked with the forms already on the profile; files and deleting stay on the union's page,
    which keeps `back` and links back to every partner. The event editor now switches to its card layout by
    its own width (a container query), so it fits the narrow column and no longer overflows at 1024 px.
- [x] **5.2 One name for "union"** (F12) · S
  - *Change:* pick one term per language: EN "Partnership" or keep "Union"; RU «Союз» or «Семья». Use it
    everywhere (headings, buttons, flashes, docs); "Unlink" means "remove from this union", "Remove"
    means "delete a file", "Delete" means "delete a record".
  - *Accept:* `grep` in templates and `i18n.py` shows one term; Russian reviewed by the owner.
  - *Done as:* EN "Union", RU «Союз» for the record in every heading, button, flash and label (the sync
    and validation lists too); "family" is left only where it means family in general (family tree, immediate
    family). The flash after unlinking now reads "Unlinked from the union.", and deleting a union "Deletes" it.
    The Russian wording still awaits the owner's review.

### Phase 6 — People and data quality

- [x] **6.1 Sortable, filterable, paged people list** (F7) · M · `feature/people-list`
  - *Change:*
    - Clicking a column header sorts by name, birth or death (`?sort=birth&dir=desc`, using the date
      sort key).
    - Filter chips: living, deceased, no dates, no portrait, no parents.
    - Pages of 100, with "Show all".
    - Collapse the surname cloud into a `<details>` that is open only when the tree is small.
    - Row actions become small buttons ("Tree", "Edit").
  - *Accept:* a 5,000-person tree loads the list in under 300 ms on the server; sorting and filters
    combine with `q`.
  - *Tests:* sort order and filters in `test_web.py`.
  - *Done as:* `tree_ops.list_people` (search + filters `f=…` + sort, undated last); pages of 100
    with "Show all"; surname cloud in `<details>` (open up to 100 people); phone table hides *Sex*.
    5,000 people: ~150 ms per page after making the ancestry-cycle check linear and `default_focus`
    index-based (both were quadratic). A small pre-existing horizontal overflow at 390 px remains.
- [ ] **6.2 A "Checks" page for data quality** (F6) · M · *Depends:* none
  - *Change:*
    - Move the validation report from Settings to its own page (`/checks`, reachable from People's
      warnings link and from the Data menu).
    - Add the useful checks archivists need: people with no dates, possible duplicates (reuse 4.2's
      scoring), children born before a parent, missing portrait files.
    - Every row links straight into the profile's edit mode (`?edit=1&back=/checks`).
  - *Accept:* Settings holds only settings and "About"; every issue is one click from its fix and back.

### Phase 7 — Clearer pages

- [ ] **7.1 Split *Data* into tabs** (F6) · S
  - *Change:* turn the existing sub-navigation into real tabs (`/data/import`, `/data/export`,
    `/data/backup`, `/data/sync`; `/data` redirects to the last used tab or to Export). Each tab is a
    short page.
    - Export: one form with a *What* selector (report, important dates, GEDCOM) instead of three long
      forms that repeat the scope and focus fields.
  - *Accept:* no Data tab is taller than about 2 screens; old anchors (`/data#sync`) still land on the
    right tab (a small script on `/data`).
- [ ] **7.2 Phone tree layout** (F10) · M
  - *Change:*
    - On screens narrower than 640 px:
      - show *Focus* and *Generations* behind a "⚙" button;
      - keep only zoom ± and Fit on the toolbar, and put layout and names in a ⋯ menu;
      - show the hint once, then hide it (remember that in `localStorage`).
    - Add a "Find in tree" field (the 2.2 picker limited to people in the drawn tree) that centres and
      highlights the card.
  - *Accept:* on a 390×844 screen the tree gets at least 75 % of the height, and finding a person in the
    tree takes typing plus Enter.

### Phase 8 — Accessibility and polish

- [ ] **8.1 Accessibility pass** (F13) · M
  - *Change:*
    - Add a skip link.
    - Give icon-only buttons `aria-label`.
    - Return focus to the opener when a dialog closes.
    - Fix contrast in both themes to WCAG AA.
    - Add `<caption>`s or `aria-label`s to tables.
    - Run axe (e.g. `npx @axe-core/cli` against a local server) on Tree, People, Profile (view and edit),
      Data and Settings until there are no serious violations.
  - *Accept:* the axe report is clean of "serious" and "critical" findings, and the core tasks (find a
    person, edit a date, add a child) can be done with the keyboard alone.
- [ ] **8.2 Quick add for archivists** (F14) · S · *Depends:* 5.1
  - *Change:* in view mode, show a single small "+ Add relative" menu on the relatives cards (parent,
    sibling, partner, child). Choosing one switches to edit mode and opens that form scrolled into view.
    This keeps view mode read-only while removing the extra click.
  - *Accept:* adding a child from view mode takes two clicks plus the form.
- [ ] **8.3 Browser smoke tests** · M · optional
  - *Change:* add a small Playwright script (dev-only, under `tests/browser/`, skipped when Playwright is
    missing) for the flows above: toggling edit mode, adding a child, uploading a portrait, the picker
    keyboard path, undo.
  - *Accept:* it runs locally with one command, documented in `README.md`.

### Fixes outside the roadmap

Problems reported while the plan was being worked through. Each fix has its own branch, like the
steps above.

- [x] **Profile event list layout** · S · `fix/event-list-layout`
  - *Problem:* the event description (an occupation such as "Millwright") was shown next to the type
    in the narrow label column, where it wrapped onto several lines, while the date and place sat in
    the value column.
  - *Change:* the label column holds only the event type. The value column shows the description,
    date and place in that order, wrapping as whole items, with notes on their own line.
  - *Tests:* `test_profile_event_list_keeps_the_type_apart_from_its_details`.
- [x] **Children of a new partner** · M · `feature/partner-adopts-children`
  - *Problem:* adding a partner to someone who already had children (in a union with an unknown
    partner) always started a new, childless union. The children then had to be moved into it by
    hand.
  - *Change:* "Add partner" (profile and tree dialog) lists the children whose other parent is
    unknown. They are all ticked for a first partner and unticked when there is already a known
    partner. The ticked children join the new partner's union, keeping their relation. A union
    whose children are all chosen becomes that union, keeping its events, and one emptied by the
    move is dropped.
  - *Tests:* `test_new_partner_takes_on_the_chosen_children`,
    `test_new_partner_without_chosen_children_starts_an_empty_union`.
- [x] **Partners beside, not between, siblings in the tree** · S · `fix/child-partner-placement`
  - *Problem:* a child's partner was always drawn after the child, so in a row of siblings it sat
    between brother and sister and looked like another child of the family.
  - *Change:* the first union of a child opens away from the other siblings shown, so the first
    child's partner goes before the child and the others' after. Siblings stay together, and only
    a middle child's partner still sits inside the row. A union reached through a partner keeps its
    old placement.
  - *Tests:* layout only (`tree.js`); checked in the browser in both orientations, including after
    opening the focus person's siblings.
- [x] **Overlapping cards after folding and unfolding** · S · `fix/tree-overlaps`
  - *Problem:* when a descendant's in-laws had ancestors in a generation already on screen (for
    example a grandchild's parents-in-law beside the focus person), the partner of the person the
    union was reached from could be drawn on top of one of those cards.
  - *Change:* the slot reserved for that person is merged into the union's contour instead of
    replacing that generation of it, so the partner is placed clear of every card in the row.
  - *Tests:* layout only (`tree.js`); random fold/unfold/union click sequences in the browser,
    checked for overlapping cards after each click: about 1,100 steps across several focus people,
    both orientations and full names, against overlaps in 3 of 12 runs before the fix.

---

## Manual walk-through after each phase

Run these on the sample tree, in Russian, at 1280 px and at 390 px:

1. Find "Анна" from the header and open her profile.
2. Add a child with a birth date "около 1925", then undo it.
3. Add three events at once, remove one, and save with an empty name. Fix the error; nothing should be
   lost.
4. Set a wedding date and mark a child as adopted, without leaving the profile.
5. Upload a large photo, reuse it for a second person and adjust the circle.
6. Find a person in the tree on the phone.
7. Export a report of a person's relatives as PDF.

## Out of scope for this plan

- Multi-user permissions, comments and change history per field (larger product decisions).
- Map, timeline and statistics views.
- Visual redesign; the current editorial style works.
