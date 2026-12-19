# Digital Queue Management System for Health Camps

A beginner-friendly Flask + SQLite starter project for a college demonstration.

## Features
- Patient registration with automatic daily token number
- Patient priority categories: Emergency, Elderly, Pregnant, Disabled and Normal
- Queue order: emergency first, then priority patients, then normal FIFO order
- Admin queue screen to call the next patient and mark a patient completed
- Patient token status lookup with queue position and an estimated waiting time
- Dashboard statistics and patient list
- SQLite database is created automatically

## Requirements
- Python 3.10 or newer
- VS Code (recommended)

## Run on Windows PowerShell

Open this folder in VS Code, then open Terminal > New Terminal.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

If PowerShell blocks activation, use Command Prompt instead:
```cmd
venv\Scripts\activate.bat
```

Then open http://127.0.0.1:5000 in your browser.

## Main pages
- `/` Dashboard
- `/register` Patient registration
- `/queue` Queue control
- `/status` Patient token lookup
- `/patients` Patient records

## Notes for the college prototype
- This starter version stores data locally in `queue.db`.
- Estimated waiting time is a simple demonstration estimate of 5 minutes per person ahead; it is not a clinical or operational guarantee.
- The current version is intended for a controlled project demo. Add authentication, data protection, backups and stronger validation before any real patient use.
- SMS notifications and QR scanning are not included yet; we can add them in later development steps.
