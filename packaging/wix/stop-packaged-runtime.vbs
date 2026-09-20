Option Explicit

' Stop only processes from THIS installed copy. The script lives in
' the install folder, so a custom drive (not C:) still matches, and a
' cinema source-tree tray is left alone. Win32_Process.Terminate can
' return before Windows has finished releasing the executable. Keep
' polling until the installed processes have been absent for several
' consecutive checks, or until the bounded timeout expires.
Dim fso, installRoot, trayScript, wmi
Dim procs, proc, path, command, found, quietPolls, deadline
Set fso = CreateObject("Scripting.FileSystemObject")
installRoot = LCase(Replace(fso.GetParentFolderName(WScript.ScriptFullName), "/", "\"))
If Right(installRoot, 1) <> "\" Then
    installRoot = installRoot & "\"
End If
trayScript = LCase("orion-tray.ps1")
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
deadline = DateAdd("s", 30, Now)
quietPolls = 0

Do
    found = False
    Set procs = wmi.ExecQuery( _
        "SELECT ProcessId, ExecutablePath, CommandLine FROM Win32_Process")

    For Each proc In procs
        If IsPackagedProcess(proc) Then
            found = True
            On Error Resume Next
            wmi.Get("Win32_Process.Handle='" & proc.ProcessId & "'").Terminate 0
            Err.Clear
            On Error GoTo 0
        End If
    Next

    If found Then
        quietPolls = 0
    Else
        quietPolls = quietPolls + 1
        If quietPolls >= 3 Then
            Exit Do
        End If
    End If

    WScript.Sleep 250
Loop While Now < deadline

Function IsPackagedProcess(candidate)
    IsPackagedProcess = False

    If Not IsNull(candidate.ExecutablePath) Then
        path = LCase(Replace(candidate.ExecutablePath, "/", "\"))
        If InStr(1, path, installRoot, 1) = 1 Then
            IsPackagedProcess = True
            Exit Function
        End If
    End If

    If Not IsNull(candidate.CommandLine) Then
        command = LCase(Replace(candidate.CommandLine, "/", "\"))
        If InStr(command, trayScript) > 0 Then
            If InStr(command, installRoot) > 0 Then
                IsPackagedProcess = True
            End If
        End If
    End If
End Function
