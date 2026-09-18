Option Explicit

' Only the per-user MSI payload under Programs\StreamGaffer.
Dim marker, wmi, procs, proc, path
marker = LCase("\Programs\StreamGaffer")
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
Set procs = wmi.ExecQuery("SELECT ProcessId, ExecutablePath FROM Win32_Process")
For Each proc In procs
    If Not IsNull(proc.ExecutablePath) Then
        path = LCase(Replace(proc.ExecutablePath, "/", "\"))
        If InStr(path, marker) > 0 Then
            On Error Resume Next
            wmi.Get("Win32_Process.Handle='" & proc.ProcessId & "'").Terminate 0
            On Error GoTo 0
        End If
    End If
Next
