# Dentellix Desktop

## Description

Dentellix Desktop is the Windows-side agent of the Dentellix dental insurance eligibility system. It runs next to a clinic's OpenDental database, reads upcoming appointments, and prepares them for eligibility checks through Dentellix Cloud. All connections are outbound: the cloud never connects in to the clinic.

On startup the agent:

1. Opens its local encrypted database (`data/client.db`).
2. Loads the saved settings, or asks for them on first run.
3. Checks the OpenDental MySQL connection.
4. Logs in to Dentellix Cloud, or reuses a saved token that is still valid.
5. Reads appointments from today through the next 3 days, every 15 minutes, and stages them locally as one chunk per date.

### Project status

The project is in early development.

| Working | Not yet implemented |
| --- | --- |
| Startup and configuration | Upload of staged appointments to the cloud |
| Cloud login and token reuse | WebSocket control channel and heartbeat |
| Appointment extraction and local staging | Service supervision |
| Temporary local test server | PDF and XML documents |
| | Windows installer (NSIS) |

## Resources

### Environment

| Requirement | Details |
| --- | --- |
| Operating system | Windows 10 or later |
| Python | 3.12 |
| OpenDental database | MySQL or MariaDB, reachable from this machine |
| Dentellix Cloud | A running server, plus an account email, password and client key |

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
services/          Authentication and appointment sync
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
  "extract_interval_seconds": 900,
  "lookahead_days": 3,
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

Both data routes are paged: pass the returned `next_after` value as `?after=`.

### Run the tests

```powershell
python -m unittest
```
