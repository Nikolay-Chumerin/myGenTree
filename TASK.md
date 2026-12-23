Act as a senior full-stack engineer. Implement a complete, locally hosted family-tree web application in this repository.

Before doing anything, read and follow ./CODING.md. Treat it as binding project-level guidance. In particular:

- State assumptions and unresolved ambiguities before coding.
- Prefer the simplest implementation that fully satisfies the requirements.
- Avoid speculative features and unnecessary abstractions.
- Make only changes directly required by this project.
- Define a short implementation plan with verifiable success criteria.
- Implement, run tests, inspect failures, and iterate until the success criteria pass.
- Do not claim that something works unless you have verified it.

## Objective

Build a private, self-hosted genealogical tree manager inspired by the core functionality of geni.com, but do not copy proprietary code, branding, text, or visual design.

The application must:

- run locally without cloud services;
- require no database server;
- store authoritative data in human-readable, version-control-friendly files;
- import and export standard GEDCOM files;
- remain simple to develop, inspect, back up, and migrate;
- run eventually on a Synology DS918+ with DSM 7 and Container Manager;
- work on a normal Linux development machine before NAS deployment.

Deliver a functional MVP, not a mock-up or architecture-only response.

## Technical constraints

Choose the smallest practical stack. Default to:

- Python 3.12;
- Flask;
- Jinja2 server-rendered HTML;
- minimal vanilla JavaScript;
- JSON files as canonical storage;
- pytest;
- one Docker container;
- no Node.js build chain unless strictly necessary.

You may change this choice only if you explain, before coding, why another stack is materially simpler or safer.

Do not use:

- PostgreSQL, MySQL, MariaDB, MongoDB, Redis, Neo4j, SQLite, or another database;
- external APIs, CDNs, analytics, telemetry, or hosted assets;
- a SPA framework;
- Kubernetes or multiple containers;
- unnecessary ORM, repository, service, event-bus, or plugin abstractions.

All runtime assets must be available locally.

## Data storage

Use a transparent layout similar to:

data/
  tree.json
  media/
  backups/

The canonical tree must be stored in UTF-8 JSON with stable indentation and deterministic ordering where practical. Use durable, opaque IDs such as UUIDs. Relationships must reference IDs, not names.

The model must represent at least:

- Person:
  - ID;
  - given names;
  - surname;
  - optional birth surname;
  - optional alternative names;
  - sex as represented by GEDCOM, plus unknown/not recorded;
  - birth and death events;
  - arbitrary additional events;
  - notes;
  - source citations;
  - media references;
  - privacy/living-person flag.
- Family or union:
  - ID;
  - zero, one, or two partners;
  - children;
  - marriage, divorce, and other relevant events;
  - notes and sources.
- Event:
  - type;
  - date expressed without inventing precision;
  - place;
  - notes;
  - sources.
- Source:
  - ID;
  - title;
  - citation text;
  - repository or URL when present;
  - notes.
- Media metadata:
  - ID;
  - local relative path;
  - title;
  - MIME type;
  - references to associated records.

Preserve unknown, partial, approximate, before/after, and ranged dates without coercing them into false ISO dates.

Perform writes atomically using a temporary file plus replace. Use a process-level write lock sufficient for this single-instance application. Never silently discard imported or edited information.

Create timestamped backups before destructive imports or migrations. Keep backup behavior simple and documented.

## Core functionality

Implement:

1. Tree navigation
   - interactive pedigree/descendant tree centered on a selected person;
   - configurable displayed depth with a conservative default;
   - clickable people;
   - pan/zoom if it can be implemented with a small local dependency or concise vanilla JavaScript;
   - a readable non-graph fallback.

2. Person management
   - list and search people;
   - view a person profile;
   - create, edit, and delete a person;
   - add or remove parents, partners, and children;
   - represent biological, adopted, foster, and step relationships where GEDCOM permits;
   - prevent dangling references;
   - warn before destructive changes.

3. Family and event management
   - create and edit unions/families;
   - record birth, death, marriage, divorce, burial, residence, and custom events;
   - attach notes, sources, and local media.

4. GEDCOM interoperability
   - import GEDCOM 5.5.1;
   - export valid GEDCOM 5.5.1 using UTF-8;
   - support GEDCOM 7 when reasonably achievable without excessive complexity;
   - if full GEDCOM 7 support is not practical in the MVP, clearly document the supported subset and preserve unsupported input records rather than silently deleting them;
   - retain GEDCOM cross-reference IDs when useful for round-trip diagnostics;
   - report import warnings with record and line context;
   - detect likely duplicates during import and present them for review;
   - never merge people automatically based only on name;
   - provide export scopes: entire tree, ancestors of a focus person, and descendants of a focus person;
   - include tests using small representative GEDCOM fixtures;
   - verify export by importing the generated file again and comparing the supported semantic content.

5. Native portability
   - allow download of the complete canonical JSON data;
   - allow validated restore from canonical JSON;
   - provide a complete ZIP backup containing JSON and media;
   - reject unsafe ZIP paths and oversized uploads using documented limits.

## Privacy and security

This contains sensitive information about living people.

Implement:

- local authentication with one administrator account;
- password hashing using a maintained standard library or a small maintained dependency;
- authentication required for all tree and media routes;
- CSRF protection for state-changing forms;
- secure session-cookie settings configurable for HTTP development and HTTPS deployment;
- input validation and HTML escaping;
- safe upload filenames and MIME/extension validation;
- protection against path traversal;
- configurable upload and request-size limits;
- no public registration;
- no password recovery email;
- no external network calls;
- conservative logging that excludes passwords and private person details.

Read secrets from environment variables. Do not commit credentials. Include an example environment file with placeholders.

Do not expose the container directly to the public Internet in the example deployment. Document LAN-only operation and recommend VPN or a properly configured HTTPS reverse proxy for remote access.

## User interface

Create a restrained, responsive interface usable on desktop and tablet.

Required pages:

- login;
- dashboard/tree overview;
- interactive tree;
- people list and search;
- person profile;
- person edit form;
- family/relationship edit form;
- GEDCOM import preview and result;
- GEDCOM export;
- backup/restore;
- settings/about page showing application and schema versions.

Prioritize clarity and accessibility over visual effects. Use semantic HTML, proper labels, keyboard-accessible controls, and adequate contrast.

## Validation rules

At minimum, detect and report:

- references to nonexistent records;
- duplicate record IDs;
- a person being their own ancestor, parent, partner, or child;
- ancestry cycles;
- duplicate relationship edges;
- malformed dates without destroying the original value;
- impossible structural relations;
- missing required fields;
- media paths escaping the media directory.

Treat historically unusual ages or dates as warnings, not automatic errors.

## Repository deliverables

Create:

- application source;
- HTML templates and local static assets;
- data schema documentation;
- a small clearly fictional sample tree;
- unit and integration tests;
- GEDCOM test fixtures;
- Dockerfile;
- compose.yaml;
- .dockerignore;
- .gitignore;
- .env.example;
- README.md;
- documentation for backup, restore, GEDCOM compatibility, limitations, and Synology deployment.

The container must:

- run as a non-root user;
- expose one configurable HTTP port;
- mount /app/data as the persistent volume;
- include a health check;
- use a small pinned base image;
- persist no important data outside /app/data;
- have a restart policy in compose.yaml;
- build for linux/amd64, matching the Synology DS918+.

Avoid floating dependency versions. Pin direct Python dependencies. Do not add dependencies that duplicate standard-library functionality without a clear reason.

## Synology deployment documentation

Provide exact instructions for DSM 7 Container Manager:

- create a persistent shared folder;
- place compose.yaml and the environment file in a project directory;
- map the NAS data directory to /app/data;
- build or load the linux/amd64 image;
- start the project;
- verify the health endpoint;
- access it over the LAN;
- update without losing data;
- back up and restore the mounted data directory;
- optionally place it behind the Synology reverse proxy with HTTPS.

Keep Synology-specific assumptions isolated from the application.

## Testing and acceptance criteria

Write tests before or alongside each material feature.

The implementation is complete only when all of these are verified:

1. A clean checkout starts locally with one documented command.
2. The application starts with an empty data directory.
3. The sample tree can be loaded and browsed.
4. A person and family can be created, edited, linked, and deleted without corrupting references.
5. Tree and list views handle missing and partial data.
6. GEDCOM 5.5.1 import creates the expected people, families, events, notes, and sources.
7. GEDCOM export passes the implemented syntax validation.
8. Export followed by re-import preserves supported semantic data.
9. Invalid imports do not modify existing data.
10. Writes are atomic and create backups where required.
11. Authentication, CSRF, path traversal, and upload-limit tests pass.
12. Docker image builds and the container health check passes.
13. Restarting the container preserves all data.
14. The repository contains no credentials, generated caches, or runtime data.
15. README instructions have been exercised against the actual implementation.

Run the full test suite and provide the exact commands and final results.

## Execution procedure

Proceed in this order:

1. Read CODING.md and inspect the repository.
2. State assumptions, important trade-offs, and anything that truly blocks implementation.
3. Propose the minimal architecture and file layout.
4. Define the implementation plan and verification check for each step.
5. Implement the smallest vertical slice: storage, one person, profile view, and tests.
6. Add relationships and tree validation.
7. Add GEDCOM 5.5.1 import/export and round-trip tests.
8. Add authentication, forms, backup/restore, and security tests.
9. Add the tree visualization.
10. Add Docker and Synology deployment files.
11. Run all tests, build the image, start it, and exercise core workflows.
12. Review the diff against CODING.md and remove accidental complexity.
13. Report:
    - implemented functionality;
    - architecture and dependency choices;
    - test and build results;
    - known limitations;
    - exact local and Synology startup instructions.

Do not stop after scaffolding, pseudocode, or a plan. Continue through implementation and verification unless a genuinely blocking ambiguity requires my decision. When an ambiguity is non-blocking, choose the simplest conservative behavior, document the assumption, and continue.