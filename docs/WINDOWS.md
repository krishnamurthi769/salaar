# Running Salaar on Windows

`make` is not installed on Windows. Every `make` target has a `.bat` and a `.ps1` next to
it, and the raw command underneath.

## The one you want right now

```powershell
python manage.py verify_sarvam
```

That is what `make verify-sarvam` does. Nothing else is needed.

Or, with the wrapper:

```powershell
.\verify.bat
.\verify.ps1
```

## The venv is the thing that usually breaks

Look at the activate line:

```
D:\salaardev\salaar-d10-live-sources\.venv\Scripts\Activate.ps1
```

That venv belongs to **`salaar-d10-live-sources`**, a different project. Activating it makes
`python` point at *that* project's interpreter, which may not have Salaar's dependencies —
and when one is missing you get an error that looks like a bug in Salaar.

**Create the venv inside the project you are actually running:**

```powershell
cd D:\salaardev\salaar-agent-wall\salaar
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements\base.txt -r requirements\dev.txt
```

Then `python manage.py verify_sarvam` uses the right interpreter.

Every `.bat` in this repo looks for `.\.venv\Scripts\python.exe` **first**, so it will use
the project's own venv even if a different one is activated.

## The commands, side by side

| Task | make (Linux/Mac) | Windows |
|---|---|---|
| Verify the real API | `make verify-sarvam` | `python manage.py verify_sarvam` or `.\verify.bat` |
| Run the tests | `make test` | `python -m pytest -q` or `.\test.bat` |
| Run the evals | `make evals` | `python evals\run.py` or `.\evals.bat` |
| Seed the demo | `make demo` | `python manage.py seed_demo` or `.\demo.bat` |
| Start the app | `make run` | `.\run.bat` |

## Put the key in `.env`

In the project folder, not the venv:

```
SARVAM_API_KEY=sk_your_key_from_the_startup_programme
```

Then:

```powershell
python manage.py verify_sarvam
```

Five lines come back. Send me the output — it is the first time we will know whether the
product actually works on Sarvam's API rather than on a fake.
