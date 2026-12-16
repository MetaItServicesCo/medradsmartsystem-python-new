"""MedRad desktop agent.

Runs on a staff laptop. While MedRad says the person is checked in (and they
have agreed to the tracking notice) it samples the foreground window, rolls the
samples into blocks and uploads them, and keeps the live screen-view socket
open. It captures the screen only while a super admin is watching. Attendance
is marked in MedRad, never here.
"""

__version__ = "1.1.0"
