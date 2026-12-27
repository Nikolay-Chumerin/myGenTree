# Security

myGenTree is meant for a home LAN or a single desktop. This page lists what the application
does to protect itself and the risks that remain.

## Built-in protections

- **Authentication:** a single admin account (`ADMIN_PASSWORD_HASH`, Werkzeug scrypt), or Synology
  DSM accounts (optionally restricted by `DSM_ALLOWED_USERS`, with 2-step codes passed through).
  The desktop launcher uses a random per-run token.
- **Login throttle:** after 5 failed sign-ins from one address within 5 minutes, further attempts
  get HTTP 429 without checking the password.
- **Sessions:** HttpOnly, SameSite=Lax cookies; `Secure` when `SESSION_COOKIE_SECURE=true`.
- **CSRF:** a per-session token is required on every POST.
- **Redirects:** `next`/`back` targets must be local paths (`auth.local_url`).
- **XSS:** Jinja autoescaping everywhere, no `|safe`, and links rendered only for http(s) URLs.
  Stored media are served with the type of their allow-listed extension, never the type stored in
  tree data.
- **Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: same-origin`, `Content-Security-Policy: frame-ancestors 'none'; object-src 'none';
  base-uri 'self'`.
- **Files:**
  - Uploads accept an allow-listed set of extensions, get server-generated names and are size-limited.
  - Every stored file goes through `Storage.path_in`, which rejects hidden names and symlinks
    escaping the folder.
  - ZIP restores accept only known entries, reject `..`, slashes and dot-files, and cap the
    uncompressed size.
  - The ZIP backup and repository pulls skip symlinks.
- **Secrets:**
  - The tree, `.env` and `credentials.json` are written atomically with mode 600.
  - Repository tokens live outside the data directory and are never sent to a different host.
- **Desktop:** binds to 127.0.0.1 only and only talks to an instance recorded as
  `http://127.0.0.1:<port>`.

## Known risks and mitigations

| Risk | Mitigation |
| --- | --- |
| `SESSION_COOKIE_SECURE` defaults to off, so the session cookie travels over plain HTTP. | Serve through an HTTPS reverse proxy and set `SESSION_COOKIE_SECURE=true`. |
| No `script-src` CSP, because templates still use inline scripts and `on…` handlers. | Move the inline scripts into `static/` files, then add `script-src 'self'`. |
| The login throttle is in memory and per process, so a restart resets it. Requests through a reverse proxy share the proxy's address. | Keep the app on the LAN or behind a VPN. Add DSM / fail2ban rules on the proxy. Use `ProxyFix` only with a trusted proxy. |
| A single shared admin account with no 2FA. | Prefer DSM accounts (2-step verification) via `DSM_URL` and `DSM_ALLOWED_USERS`. |
| Upload contents are not inspected. The type comes from the extension, and PDFs are shown inline by the browser. | Accept uploads only from trusted users. A content check (e.g. image magic bytes) could be added. |
| `StrictHostKeyChecking=accept-new` trusts the first SSH host key of the data repository. | Pre-populate `known_hosts` for the repository host. |
| The desktop launcher terminates the process id recorded in its instance file when replacing an older version. | The file lives in the user's own data directory. Do not make that directory writable by others. |
| Secrets (`SECRET_KEY`, password hash) live in the `.env` file. | Keep `.env` mode 600 (`mygentree init` does this) and out of version control and backups. |
| Restore/pull replaces the whole tree with validated but trusted content. | Restore only your own backups. A `pre-restore` / `pre-pull` backup is always taken first. |
