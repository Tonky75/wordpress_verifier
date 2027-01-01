# WordPress Backup Verifier

English | [Italiano](README_IT.md)

**Is your WordPress backup really complete?** Compare it file by file with your
live site over SFTP and get an Excel report of what's missing or different.

![Main window with the SFTP connection, backup folder and scan controls](screenshot/2027-01-01%2021-53-18.png)

*Main window, shown in Italian. The interface is also available in English.*

## The problem

A backup can finish without an obvious error and still have gaps: an interrupted
transfer, a truncated upload, a folder that was never included. You usually find
out when you need to restore it.

WordPress Backup Verifier checks the files beforehand. It reads every regular
file on the server and in your local copy, compares size, SHA-256 and CRC32, and
tells you:

- **what is missing** from the backup, or exists only in the backup;
- **what is different**, even when the file size is the same;
- **what could not be checked**, and why.

It is a free, open-source desktop application for Linux. It needs no WordPress
plugin and never modifies or synchronizes your files. It checks files only, not
the contents of the MySQL/MariaDB database.

[Get started](#installation-and-launch-on-linux) · [How to use it](#usage)

## Features and scope

- Inventories and hashes local and remote regular files; symbolic links are
  excluded.
- Compares files by relative path. For files present on both sides, differences
  in size, SHA-256, and CRC32 are considered substantive.
- Reports creation and modification dates as informational metadata; dates do
  not determine whether file contents differ.
- Stores the latest scan results in SQLite and creates an Excel report listing
  missing files and files with substantive differences.
- Supports multiple locally encrypted connection configurations.

The application compares files. It does not validate whether the website runs,
inspect MySQL/MariaDB database contents, detect malware, or verify that the
site can be restored. Database files found in the backup are hashed as regular
files; their contents are not analyzed.

## Requirements

- Python 3.10 or later.
- Linux with a Qt desktop environment; the application uses PySide6.
- A reachable SFTP server and SSH key-based authentication.
- The server host key must already be in `~/.ssh/known_hosts`; unknown host keys
  are rejected.

Python dependencies are listed in [requirements.txt](requirements.txt).
Licensing details are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Installation and launch on Linux

From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

Do not install packages into the system Python with `sudo pip`.

## Languages

At startup the interface is in Italian if the system is in Italian, and in
English otherwise. The **Language** menu lets you choose another language, active
after a restart, and load your own translations:

1. **Export template to translate…** creates a text file with every text.
2. Save it as UTF-8 with the language code as its name, for example `de.lang` or,
   to customize English, `en-custom.lang`.
3. **Load language file…** checks it and adds it to the menu.

Texts that are missing or have wrong placeholders fall back to the built-in ones.
Loaded files are kept in the `languages` folder of the user's configuration
directory; the chosen language is in `settings.json`, unencrypted because it holds
no connection data. Built-in texts are in [lang/](lang/): add every new text to
both files.

## Usage

The full guide opens from the **Help > Guide**
menu, the toolbar, or `F1`. It is the file [help/guide.html](help/guide.html),
which can also be read in a browser. With Italian texts the application opens
[help/guida.html](help/guida.html).

1. Enter the host, port, username, private-key path, and remote directory.
   Connection fields are not pre-populated.
2. Select the local backup directory and a path for the SQLite database.
3. Start with the default parallelism setting (4).
4. Select **Start scan and compare**. An Excel
   report named `YYYY-MM-DD-HHMMSS-report_confronto.xlsx` is automatically
   created next to the database when the scan finishes.
5. To regenerate a report from saved results, select
   **Compare database / Export Excel**.
   This does not reconnect to the SFTP server.

The report includes the paths and values observed on both sides, including file
sizes, available dates, SHA-256, and CRC32. Date differences are shown as
metadata but do not by themselves make a file substantively different.

Files present on both sides but unreadable on at least one are reported as
**Not verified** with the reason, not as missing. The summary
includes the scan status and any warnings.

## Results and cancellation

The database contains the results (`remote_files` and `local_files`), the scan
status (`scans`), and errors for individual files (`scan_errors`). The last
completed scan is deleted only when a new one completes: if the new scan is
cancelled or fails, **Compare database / Export Excel** still uses the
completed one and says so. If only an incomplete scan exists, files found on one
side only are reported as not verified. Completed hashes are written in batches; partial hashes are not saved.

Selecting **Cancel** stops discovery of new files and ongoing hashing.
SFTP connections are closed to unblock stalled reads. Complete results already
buffered are saved. Closing the window requests the same cancellation and waits
for the worker to finish.

SFTP does not portably provide a file creation date, so the remote
`creation_date` field remains empty. On Linux, `ctime` is not a creation date.

## Encrypted configuration

![Configuration manager with the list of saved configurations and the editing form](screenshot/2027-01-01%2021-55-06.png)

*Configuration manager, shown in Italian.*

**Manage configurations…** opens a dedicated window
for creating, editing, duplicating, and deleting multiple named configurations.
**Use** fills the main window fields without starting a scan; **From current fields** does the reverse, preparing a new configuration
from the values already entered.

A single master password protects all configurations. It is requested when the
window opens, not at application startup. It is not stored: while the window is
open the application keeps the derived key in memory, and discards it on close.

All configurations, including their names, are kept in one file encrypted with
AES-256-GCM using a key derived with scrypt, saved outside the repository in the
user's configuration directory. Restrictive file permissions are set on Linux
and macOS. On every save the previous version is kept, still encrypted, as
`config.enc.json.bak`; to restore it, close the application and copy it over
`config.enc.json`. Changing the master password re-encrypts this copy as well.

A file created by versions that supported a single configuration is converted
when first unlocked, under the name "Imported configuration". The encrypted
original is kept as `config.enc.json.v1.bak` until the master password is
changed. Earlier versions of the application cannot read the new format.

The SSH key passphrase may be included in the encrypted content. The private
key itself is neither copied nor modified; only its path is stored. An
incorrect master password or altered file produces an explicit error; there is
no plaintext fallback. If the master password is forgotten, no configuration can
be recovered: the unlock prompt only allows deleting them all and starting over.

Use a separate SQLite database for each site: a completed scan deletes previous
results stored in the same database. The application warns when two
configurations use the same file.

## Data and privacy

The application reads local files and remote files through the SFTP endpoint
configured by the user; it contains no telemetry features. The database and
report may contain file names and paths, sizes, dates, and hashes. Treat them as
potentially sensitive and review them before sharing.

`.gitignore` excludes common key files, local configuration, SQLite databases,
Excel reports, and temporary files. `.gitignore` does not remove files already
tracked or protect Git history. Before making a repository public, review all
tracked files and the complete history for secrets, personal data, local paths,
or website data. Never put real credentials in source code, tests, logs, or
published reports.

## Support the project

If this tool helped you check a backup, a star on GitHub helps other WordPress
users find it. Bug reports and suggestions are welcome in the
[issues](https://github.com/Tonky75/wordpress_verifier/issues).

## License and distribution

This project is licensed under the GNU General Public License, version 3 or (at
your option) any later version; see [LICENSE](LICENSE). Licenses for direct
dependencies are summarized in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
An unofficial Italian translation reference is provided in [LICENSE_IT](LICENSE_IT);
the English license text is the legally authoritative version.

The application uses SSH and cryptographic libraries. The GPL does not replace
applicable export-control, cryptography, sanctions, or trade-restriction laws.
Anyone publishing, distributing, or offering the application must determine
the obligations relevant to their jurisdiction, destination, and users, and
seek legal advice where needed.

## Development and tests

Tests use the Python standard-library `unittest` framework and do not require
an SFTP server:

```bash
python -m unittest discover -s tests -v
```

Set `QT_QPA_PLATFORM=offscreen` to run UI tests without a display.

## Operational notes

- SFTP directories are enumerated one READDIR request at a time; the channel
  timeout is 120 seconds.
- Remote files are read over SFTP in pipelined windows. Parallelism applies to
  files; high values can overload the server or connection.
- An SFTP connection that drops while hashing is reopened, with at most three
  attempts. If the server can no longer be reached, the scan ends with an error.
- Directory listing errors stop the scan; errors reading an individual file are
  recorded and included in the report.
- Do not rename or move the application or its virtual environment while a
  scan is running. After moving it, restart the application from its new
  location.
- For consistent results, do not modify the website or backup during a scan.
