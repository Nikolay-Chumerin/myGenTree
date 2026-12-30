# Known limitations

- **Single user.** One administrator account, no roles, no per-person privacy controls (the
  "living" status only drives the label and the GEDCOM `_LIVING` tag). Multiple simultaneous editors are serialised by a lock but there is no conflict merging.
- **JSON file storage.** Intended for hundreds to low thousands of people. The whole tree is
  loaded and written on each change; very large trees will slow down.
- **GEDCOM.** Export is 5.5.1 only. GEDCOM 7 is parsed best-effort (a warning is shown), ANSEL is
  approximated. Media referenced by GEDCOM `OBJE` (e.g. Geni photo URLs) is not copied — such
  attachments show as "file missing"; upload the picture by hand, then use *Use as portrait*. Portraits
  are not exported to GEDCOM (they travel with the ZIP backup instead).
  Duplicate detection (on import and when creating a person) is name + birth year only and never merges automatically.
- **Tree view.** Ancestors and descendants together around one person (no fan chart); layout is a simple
  generational tree without collision-free routing for very wide generations. Printing the graph uses the
  browser's print dialog; for a document, use **Export → Readable report** (linked list of people as HTML, Markdown, DOCX or PDF).
- **Dates.** Stored verbatim; only GEDCOM-style forms (plus ISO `YYYY-MM-DD`) are understood for sorting/validation.
  Everyday Russian/English input (`около 1850`, `12.03.1901`) is converted to GEDCOM when saved from the editor.
  Non-Gregorian calendars are kept as text.
- **Search** is substring matching on names; no fuzzy/soundex search.
- **Translation** covers the interface; GEDCOM import warnings and validation messages stay in English.
- **No HTTPS in the container.** Terminate TLS at the Synology reverse proxy.
- **Desktop app.** The executables are unsigned (SmartScreen warns on first start; antivirus heuristics may still
  flag a new release until Microsoft has seen it), open in the system
  browser rather than their own window, don't update themselves, and are built for x64 only (Linux needs
  glibc 2.35+). Two app instances on one data folder (desktop plus server) are not locked against each other.
- **No automated backup rotation**; `data/backups/` grows until pruned.
- Readable report labels follow the current UI language; living people are not filtered out, so check a report before sharing it.
