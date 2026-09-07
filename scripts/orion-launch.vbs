Option Explicit

Dim fileSystem, shell, scriptsDirectory, projectRoot, trayScript, command

Set fileSystem = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptsDirectory = fileSystem.GetParentFolderName(WScript.ScriptFullName)
projectRoot = fileSystem.GetParentFolderName(scriptsDirectory)
trayScript = fileSystem.BuildPath(scriptsDirectory, "orion-tray.ps1")

shell.CurrentDirectory = projectRoot
command = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File " & _
    Chr(34) & trayScript & Chr(34)

shell.Run command, 0, False
