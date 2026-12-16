# MedRad Agent (desktop)

The Windows app that sends a staff laptop's activity to MedRad and makes the
live screen view in HR → Attendance → Tracking work. It replaces the Meta IT
Tracker desktop app.

## How it behaves

- **Installs itself.** Running the downloaded `MedRad-Agent.exe` installs it
  for that Windows user (no admin rights) in
  `%LOCALAPPDATA%\Programs\MedRad Agent`. It starts with Windows (minimised),
  adds a Start menu entry and registers `medrad-agent://` links. It also appears
  in Settings → Apps, where Uninstall removes it. Running a newer download
  replaces the installed version.
- **Connects with a one-time code, never a password.** MedRad shows a code that
  works once, for two minutes, next to its own address. The app trades the code
  for a device token, which is kept encrypted for the Windows user. The token
  stops working when the laptop is signed out, when it's removed in MedRad, or
  when the person's password changes.
- **Tracking follows attendance.** The app has no Start, Stop or Break buttons.
  Every 30 seconds it asks MedRad whether the person is checked in. It records only
  while they are checked in, not on a break, and have agreed to the notice.
- **The notice comes first.** Nothing is collected until the person agrees to
  the tracking notice, in the app or in MedRad.
- **Screen view** captures nothing until a super admin opens the viewer, and
  only while the person is checked in. It shows the main screen. On a laptop
  with more screens, the viewer has a Main screen / Second screen switch.
- **Offline** activity waits on the laptop and is sent when the connection
  returns.
- **One day per shift.** A night shift is filed under the day of its check-in.
- **Closing the window minimises it**, so tracking carries on.

What is recorded: the foreground app, window titles for a short allow-list of
work apps (browser titles scrubbed), idle and locked time, and counts of key
presses, clicks and scrolls. What is typed is never recorded.

## Setting up a laptop (IT)

1. In MedRad, switch on **Desktop activity** and/or **Screen view** for the
   person (super admin: HR → Attendance → Tracking → Who is tracked).
2. On the laptop, signed in to Windows as that person, open MedRad and download
   the app. The download is under HR → Attendance → Tracking → **Desktop app**,
   or **Download MedRad Agent** in the connect window. Run it once.
3. Get a code. Use either of these:
   - The person signs in to MedRad on that laptop and opens **My Attendance →
     Connect this laptop**, then presses **Open MedRad Agent** and **Connect**.
   - The super admin opens **Who is tracked → the person's devices → Connect a
     laptop** and reads out the address and code. The person types them into
     the app and presses **Connect**.
4. If the app shows the tracking notice, the person reads it and presses
   **I agree**.
5. The person checks in on MedRad. On that laptop (Chrome or Edge), MedRad then
   opens the app if it is not running. The first time, the browser asks to open
   MedRad Agent: tick **Always allow** and press **Open**. Within 30 seconds the app shows **Tracking**,
   and their row in HR → Attendance → Tracking no longer says "Desktop app not
   signed in".

If a laptop stops reporting (its "seen" time in Tracking stays old while the
person is checked in), the app's log is at `%LOCALAPPDATA%\MedRad Agent\agent.log`.
It holds connection problems and errors only, never what is typed or shown.

To remove it, use Settings → Apps → MedRad Agent → Uninstall. For a silent
removal, run `"%LOCALAPPDATA%\Programs\MedRad Agent\MedRad Agent.exe" --uninstall --quiet`.
Either way the laptop is signed out of MedRad. If the laptop is offline at that
moment, sign it out in Who is tracked → devices.

## Moving off Meta IT Tracker

1. Deploy this MedRad version and set up each laptop as above. The Tracker app
   can stay installed for now; the two don't interfere.
2. Run both for about a week. Each day, compare HR → Attendance → Tracking with
   Tracker. Every tracked person should show desktop activity and no "Desktop
   app not signed in" or "No activity received" warning.
3. Then uninstall the Tracker app from each laptop and switch the Tracker
   server off. Its old reports stay in Tracker, read-only. They are not copied
   into MedRad.

## Releasing a new version (developer, on Windows)

```powershell
cd desktop-agent
.\build-agent.ps1
```

This builds `dist\MedRad Agent.exe` and copies it to
`frontend\public\downloads\MedRad-Agent.exe`. Commit that file. After the
frontend is rebuilt on the server, MedRad serves it at
`/downloads/MedRad-Agent.exe`. Laptops get the new version when IT runs the new
download on them.

## Develop

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
.\.venv\Scripts\python.exe -m pytest tests
.\.venv\Scripts\python.exe run_agent.py
```

`run_agent.py` from source never installs itself; only the packaged `.exe`
does. The backend's `tests/test_tracking_foundations.py` (sections I and J)
drives this app's own code against MedRad's real tracking API.
