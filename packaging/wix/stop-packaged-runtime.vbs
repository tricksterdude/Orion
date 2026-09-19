Option Explicit

' Stop only processes from THIS installed copy. The script lives in
' the install folder, so a custom drive (not C:) still matches, and a
' cinema source-tree tray is left alone.
Dim fso, installRoot, trayScript, wmi, procs, proc, path, command
Set fso = CreateObject("Scripting.FileSystemObject")
installRoot = LCase(Replace(fso.GetParentFolderName(WScript.ScriptFullName), "/", "\"))
If Right(installRoot, 1) <> "\" Then
    installRoot = installRoot & "\"
End If
trayScript = LCase("orion-tray.ps1")
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
Set procs = wmi.ExecQuery( _
    "SELECT ProcessId, ExecutablePath, CommandLine FROM Win32_Process")
For Each proc In procs
    If Not IsNull(proc.ExecutablePath) Then
        path = LCase(Replace(proc.ExecutablePath, "/", "\"))
        If InStr(1, path, installRoot, 1) = 1 Then
            On Error Resume Next
            wmi.Get("Win32_Process.Handle='" & proc.ProcessId & "'").Terminate 0
            On Error GoTo 0
        End If
    End If
    If Not IsNull(proc.CommandLine) Then
        command = LCase(Replace(proc.CommandLine, "/", "\"))
        If InStr(command, trayScript) > 0 Then
            If InStr(command, installRoot) > 0 Then
                On Error Resume Next
                wmi.Get("Win32_Process.Handle='" & proc.ProcessId & "'").Terminate 0
                On Error GoTo 0
            End If
        End If
    End If
Next
