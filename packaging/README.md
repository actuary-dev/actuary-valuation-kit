# Windows package of Valuation Studio

One zip file that installs a working Studio for one Windows user, with no Python, no
administrator rights and no internet connection.

For a quick look without this package, [`Start AVK.cmd`](Start%20AVK.cmd) is one small file to
double-click. It offers to install uv, downloads AVK with its assistant and opens a finished demo, so it needs an
internet connection the first time.

[`claude-desktop/build.py`](claude-desktop/build.py) writes the extension file for Claude Desktop
into `dist/claude-desktop` and tries it in a temporary folder:

```sh
uv run --project agentic python packaging/claude-desktop/build.py
```

## What is in it

| Part | Why |
| --- | --- |
| A private copy of Python | The user's own Python, if any, is neither used nor changed |
| The dependencies in `uv.lock`, installed by hash | The same versions as the tested environment |
| The AVK wheel, with the built Studio front end | The `avk` command and the Studio |
| `launcher.pyw` | Starts the Studio without a console, shows its address and a Quit button |
| `install.ps1`, `rollback.ps1`, `uninstall.ps1` | Per-user install, way back and removal |
| `files.txt`, `payload.json` | SHA-256 of every file, versions, licences and the commit |

Plotly and Narwhals are left out: they draw notebook charts, and the Studio never imports them.

## Build

You need 64-bit Windows, Git, [uv](https://docs.astral.sh/uv/) and a uv-managed Python 3.14
(`uv python install 3.14`). Build `studio/` first if the front end changed. From the project root,
with everything committed:

```powershell
uv run --no-sync python packaging/windows/build.py --out dist/windows
```

`--offline` uses only uv's cache. `--allow-dirty` marks a trial build `-dirty`; do not hand one
out. The result is `AVK-Studio-<version>-<commit>-windows-x64.zip` and a `.sha256` file beside it.
Archive names and time stamps are fixed, so equal content gives an equal zip.

## Test

```powershell
powershell -ExecutionPolicy Bypass -File packaging/windows/test-clean-machine.ps1 -Package <zip>
```

The script follows a new user: install, start, demonstration book, check, two valuations, upgrade,
way back and removal. It ends by comparing every file of the user's work before and after. The
profile folders are redirected to a temporary folder, developer tools are taken off the path and
proxies point nowhere. Start menu and registry entries are skipped. `result.json` holds the time of
each step. The installed files are deleted when every step passed and kept when one failed.

This still shares the computer's Windows components. For a computer that never had a developer
tool, put the zip, its `.sha256` file and `test-clean-machine.ps1` in one folder, set that folder in
`clean-machine.wsb` and open it. This needs Windows Sandbox (Pro or Enterprise). Before a release,
also install once by hand with the shortcut and the entry in Installed apps, then remove it.

The quick tests of the scripts use a tiny invented package:

```powershell
uv run pytest tests/packaging
```

## How installing works

Programs go to `%LOCALAPPDATA%\Programs\AVK Valuation Studio`, one folder per build under
`versions`. `current.json` names the active build and the one before it.

1. The zip's checksum, free space, path length and the target folder are checked.
2. The new build is extracted beside the active one. Every file is checked against its SHA-256.
3. The new build starts once. Only then does it become active.
4. The build before stays for `rollback.ps1`. Older ones are removed.

If any step fails, the active build stays active. Removal deletes only files the package listed and
names anything else it finds. Work in `%USERPROFILE%\avk-studio` is never touched. The compiled
formula cache in `%LOCALAPPDATA%\avk\Cache` stays too, unless `uninstall.ps1 -RemoveCache` is used.

## Signing is not done

The package is unsigned because the project has no code-signing certificate. Until it has one:

- SmartScreen may warn that the publisher is unknown.
- AppLocker or App Control for Business may block the scripts or the private Python. An
  administrator can allow the files by hash, from `files.txt`.
- Where policy enforces signed PowerShell scripts, `-ExecutionPolicy Bypass` has no effect and the
  install stops.
- Publish the SHA-256 somewhere other than the download page, so a user can check the zip with
  `Get-FileHash`.

With a certificate, sign `launcher.pyw`'s host and the PowerShell scripts before `build.py` writes
the zip files, because `files.txt` records the signed bytes:

```powershell
signtool sign /fd SHA256 /tr <time-stamp-url> /td SHA256 <files>
Set-AuthenticodeSignature -FilePath <script> -Certificate <certificate> -TimestampServer <url>
```

`build.py` has no signing option yet. The files under `python` from the Python build and from the
dependencies carry whatever signature their publishers gave them.

## Why not a setup program

Inno Setup or the WiX toolset would give a single `.exe` or `.msi`. Both are extra build tools, and an
unsigned setup program draws the same warning. The zip needs only Windows PowerShell, which every
supported Windows has. A setup program can wrap the same payload later.
