$ErrorActionPreference = "SilentlyContinue"

# Only the per-user MSI payload under Programs\StreamGaffer.
$marker = "\Programs\StreamGaffer"
Get-CimInstance Win32_Process |
    Where-Object {
        $_.ExecutablePath -and
        ($_.ExecutablePath.Replace("/", "\") -like "*$marker*")
    } |
    ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
