Option Explicit

' Only the per-user MSI payload under Programs\StreamGaffer, plus the
' cinema PowerShell tray whose process is powershell.exe.
Dim marker, trayScript, wmi, procs, proc, path, command
marker = LCase("\Programs\StreamGaffer")
trayScript = LCase("orion-tray.ps1")
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
Set procs = wmi.ExecQuery( _
    "SELECT ProcessId, ExecutablePath, CommandLine FROM Win32_Process")
For Each proc In procs
    If Not IsNull(proc.ExecutablePath) Then
        path = LCase(Replace(proc.ExecutablePath, "/", "\"))
        If InStr(path, marker) > 0 Then
            On Error Resume Next
            wmi.Get("Win32_Process.Handle='" & proc.ProcessId & "'").Terminate 0
            On Error GoTo 0
        End If
    End If
    If Not IsNull(proc.CommandLine) Then
        command = LCase(proc.CommandLine)
        If InStr(command, trayScript) > 0 Then
            On Error Resume Next
            wmi.Get("Win32_Process.Handle='" & proc.ProcessId & "'").Terminate 0
            On Error GoTo 0
        End If
    End If
Next
