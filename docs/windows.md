# Running myGenTree on Windows

This page covers running the desktop app on one Windows PC. A Russian version for family members
is in [README.ru.md](../README.ru.md#установка-на-windows-локально-на-своём-компьютере).

## Requirements

- Windows 10 or 11, 64-bit.
- No Python is needed. The app is a single self-contained `.exe`.
- [Git for Windows](https://git-scm.com/download/win) is needed only for **Data → Sync** with a
  repository.

## Install and start

1. **Download the app.** Open <https://github.com/Nikolay-Chumerin/myGenTree/releases/latest> and
   download `myGenTree-<version>-windows-x64.exe` from **Assets**.
2. **Move it to a permanent folder,** for example `C:\Users\<you>\myGenTree`. Optionally create a
   desktop shortcut: right-click → *Send to* → *Desktop (create shortcut)*.
3. **Double-click it.** The executable is unsigned, so SmartScreen shows "Windows protected your
   PC". Choose **More info → Run anyway**. If an antivirus quarantines it, see
   [Antivirus warnings](#antivirus-warnings).
4. **Use the app.** The default browser opens at `http://127.0.0.1:<port>`, already signed in.
   There is no console window.
   - The app listens only on this PC.
   - When you are done, press **Close myGenTree** in the page header, then close the tab.
   - Closing only the browser leaves the app running in the background. Starting the `.exe` again
     reopens the browser; you can also end `myGenTree.exe` in Task Manager.
   - If the app cannot start, it shows a message box with the reason.

## Data location

- **Default folder:** `%APPDATA%\myGenTree`, which holds `tree.json`, `portraits\`, `media\` and
  `backups\`. Paste the path into the Explorer address bar to open it.
- **Use another folder:** choose it under **Settings → Data folder → Use this folder**, or drop the
  folder onto `myGenTree.exe`. Use this for another disk or a cloud-synced folder.
- **Saved choice:** the folder choice is kept in `%APPDATA%\myGenTree\desktop.json`.
- **Sync tokens:** tokens saved on the *Sync* page are kept in
  `%LOCALAPPDATA%\myGenTree\credentials.json`, outside the data folder.
- **PDF reports:** PDF export uses the Arial font that ships with Windows.

## Sync with a shared tree

1. **Install Git for Windows** with the default options.
2. **Check it:** open *Command Prompt* and run `git --version`.
3. **Restart myGenTree:** press *Close myGenTree* and start the `.exe` again. The app only sees the
   new `PATH` after a restart.
4. **Start from an empty tree.** Don't add people or load the sample before the first sync: the
   first sync merges the local tree into the shared one.
5. **Connect the repository.** Open **Data → Sync** and enter:
   - the repository address, e.g. `https://github.com/Nikolay-Chumerin/myGenTree-data.git`;
   - an access token.

   Then press *Save settings* and *Sync now*.
6. **Get a token.** For a private repository owned by someone else, there are two options:
   - **Owner-issued token (simplest):** the owner creates a fine-grained token limited to that
     repository, with *Contents: Read and write*, one per relative, and hands it over privately.
     The relative needs no GitHub account, and the owner can revoke each token separately.
   - **Collaborator with a classic token:** the owner invites the relative's GitHub account under
     *Settings → Collaborators*. The relative then uses a classic token with the `repo` scope,
     because fine-grained tokens cannot access repositories owned by another user. A classic token
     grants access to all of that account's repositories.

## Update and remove

- **Update:** download the new `.exe` and start it. If an older version is still running on the
  same data folder, it is stopped first. The data stays where it is.
- **Remove:** delete the `.exe`. Delete `%APPDATA%\myGenTree` and `%LOCALAPPDATA%\myGenTree` only if
  you no longer need the tree. Download a backup ZIP first.

## Antivirus warnings

The `.exe` is built by GitHub Actions from this repository's source with PyInstaller. Such
self-unpacking executables are sometimes reported as a trojan (e.g. `Trojan:Win32/Wacatac`) by
Microsoft Defender and other engines: a false positive, because malware is packaged the same way.
The build compiles its own PyInstaller bootloader and embeds version information, which avoids most
of these reports, but a new release can still be flagged until Microsoft has classified it.

- **Restore the file:** *Windows Security → Virus & threat protection → Protection history*, select
  the entry, *Actions → Allow on device* (or *Restore*).
- **Report the false positive** so Defender stops flagging that release for everyone: upload the
  `.exe` at <https://www.microsoft.com/en-us/wdsi/filesubmission> as *Software developer* /
  *Incorrectly detected as malware*. Microsoft usually clears it within a few days.
- **Check it yourself:** upload the file to <https://www.virustotal.com>; a handful of hits out of
  ~70 engines is typical for false positives.
- **Remove the warnings for good:** only a code-signing certificate does this (Azure Artifact
  Signing, SignPath for open-source projects, or a commercial certificate). It is not set up because
  it requires a paid subscription or a verified identity.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "git is not installed" on *Sync* | Install Git for Windows and restart the app. |
| Console windows flash during *Sync* | Fixed in 0.9.6: git now runs without a window. Update the app. |
| "Could not connect / upload to the data repository" | Check the address, the token's expiry, and the *Contents: Read and write* permission. |
| The browser does not open | Start the `.exe` again; a running app reopens the browser. |
| "Data folder … not found" at start | The saved folder is missing (e.g. an unplugged drive). Reconnect it or start the app with another folder. |
| A "myGenTree" message box appears at start | The app could not start; the message says why (e.g. an older version that could not be stopped). |
