' Launches PowerShell with zero visible console window (built-in Windows Script Host).
Dim shell, psScript, cmd
Set shell = CreateObject("WScript.Shell")
psScript = WScript.Arguments(0)
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & psScript & """"
shell.Run cmd, 0, False
