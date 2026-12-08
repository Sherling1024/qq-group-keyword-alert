' Launch autostart.ps1 with a hidden window at logon.
' Kept ASCII-only on purpose: the script derives its own folder at runtime,
' so a Chinese installation path is never hard-coded here.

Dim fso, shell, baseDir, command
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
command = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & baseDir & "\autostart.ps1"""

shell.CurrentDirectory = baseDir
shell.Run command, 0, False
