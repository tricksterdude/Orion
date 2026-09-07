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

If WScript.Arguments.Count > 0 Then
    If LCase(WScript.Arguments(0)) = "open" Then
        command = command & " -OpenDashboard"
    End If
End If

shell.Run command, 0, False
