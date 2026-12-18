# Dentellix Desktop

## Description

Dentellix Desktop is the Windows-side agent of the Dentellix dental insurance eligibility system. It runs next to a clinic's OpenDental database and keeps an encrypted local copy of the tables needed for eligibility checks. Sending data to Dentellix Cloud is on hold while the cloud is under development. All connections are outbound: the cloud never connects in to the clinic.

On startup the agent:

1. Opens its local encrypted database (`data/client.db`).
2. Loads the saved settings, or asks for them on first run.
3. Checks the OpenDental MySQL connection.
4. Logs in to Dentellix Cloud, or reuses a saved token that is still valid. If the login fails, the agent logs a warning and continues.
5. Copies the OpenDental tables into the local database, then picks up changes 30 minutes after each cycle ends.

### Project status

The project is in early development.

| Working | Not yet implemented |
| --- | --- |
| Startup and configuration | Staging and upload of appointments to the cloud (on hold) |
| Cloud login and token reuse | WebSocket control channel and heartbeat |
| Local copy of the OpenDental tables | Service supervision |
| Temporary local test server | PDF and XML documents |
| | Windows installer (NSIS) |

## Resources

### Environment

| Requirement | Details |
| --- | --- |
| Operating system | Windows 10 or later |
| Python | 3.12 |
| OpenDental database | MySQL or MariaDB, reachable from this machine |
| Dentellix Cloud | Account email, password, client key and server URL are asked for on first run; the server does not need to be running |

### Python packages

Versions are pinned in [requirements.txt](dentellix-desktop/requirements.txt).

| Package | Version | Used for |
| --- | --- | --- |
| sqlmodel | 0.0.50 | ORM for the local database |
| sqlcipher3 | 0.6.5 | Encrypted SQLite |
| aiomysql | 0.3.2 | OpenDental connection |
| cryptography | 51.0.1 | Encryption of stored secrets |
| httpx | 0.29.0 | HTTPS calls to the cloud |
| bottle | 0.13.5 | Local test web server |
| websockets | 17.4 | Cloud control channel (planned) |
| xhtml2pdf | 0.2.29 | PDF reports (planned) |

### Project layout

Design documents are in [documents/](documents/). The application is in [dentellix-desktop/](dentellix-desktop/):

```
main.py            Entry point and startup sequence
config.py          Paths and runtime settings
db/                Local SQLite, OpenDental access, repositories
net/               Cloud HTTP client
security/          Encryption and settings collection
services/          Authentication and OpenDental sync
web/, static/      Temporary local test server and page
docs/              Document generation (planned)
installer/         Windows installer (planned)
tests/             Unit tests
```

## Setup

Run these in PowerShell.

1. Clone the repository and open the application folder. All later commands run from here:

   ```powershell
   git clone https://github.com/Daniyal45/Dentellix-Desktop.git
   cd Dentellix-Desktop\dentellix-desktop
   ```

2. Create and activate a virtual environment:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope Process RemoteSigned` and try again.

3. Install the dependencies:

   ```powershell
   pip install -r requirements.txt
   ```

4. Set the encryption key **before the first run**:

   ```powershell
   $env:DXAGENT_ENCRYPTION_KEY = "<your-key>"
   ```

   The key encrypts the local database and the stored secrets. It must match the cloud server's key and cannot contain a single quote. The line above applies to the current terminal only; to keep it, run `setx DXAGENT_ENCRYPTION_KEY "<your-key>"` and open a new terminal. A database created with one key cannot be opened with another.

### Optional settings

| Environment variable | Purpose |
| --- | --- |
| `DXAGENT_ENCRYPTION_KEY` | Encryption key. Always set it outside local development. |
| `DXAGENT_HOME` | Folder for `data/`, `logs/` and `config/`. Defaults to the project folder. |

To change the defaults, create `config/settings.json`:

```json
{
  "mirror_interval_seconds": 1800,
  "log_level": "INFO"
}
```

## Start the app

```powershell
python main.py
```

On the first run you are asked for:

- OpenDental database host (default `127.0.0.1`), name, user, password and port
- Client key
- Account email and password
- Cloud base URL, for example `http://localhost:8000`

The answers are saved in the local database, with passwords and the client key encrypted. On later runs you are asked whether to reuse them; answer `N` to enter them again.

Press `Ctrl+C` to stop. Logs are written to `logs/agent.log`.

### Local test server (temporary)

A small web page for checking the data read from OpenDental. It is for development only: it has no authentication and returns patient data. Run `python main.py` once first so the database settings exist.

```powershell
python -m web.bottle_app        # http://localhost:5050
python -m web.bottle_app 8081   # custom port
```

| Route | Returns |
| --- | --- |
| `/` | Test page |
| `/api/patients` | Patients |
| `/get/appointments` | Appointments |
| `/get/inssubs` | Insurance subscribers |
| `/get/insplans` | Insurance plans |
| `/get/providers` | Providers |
| `/get/carriers` | Carriers |

All data routes are paged: pass the returned `NextAfter` value as `?after=`.

### Run the tests

```powershell
python -m unittest
```

### Check the code for errors (pyflakes)

[pyflakes](https://pypi.org/project/pyflakes/) finds unused imports, undefined names and similar mistakes. It is a development tool, pinned in [requirements-dev.txt](dentellix-desktop/requirements-dev.txt) and not needed to run the app. Install it once, inside the virtual environment:

```powershell
pip install -r requirements-dev.txt
```

Then, from the `dentellix-desktop` folder, check the whole project (no output means no problems found):

```powershell
python -m pyflakes web db services net security scripts tests docs config.py main.py
```
