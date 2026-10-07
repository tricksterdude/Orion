param(
    [switch]$SmokeTest,
    [switch]$OpenDashboard
)

$ErrorActionPreference = "Stop"
# Source installs keep this script under scripts\. The MSI copies it
# next to background.exe, so ".." would be the parent of the install
# folder and Open StreamGaffer / the tray icon would miss every file.
$script:ProjectRoot = if (
    (Test-Path -LiteralPath (Join-Path $PSScriptRoot "background.exe") -PathType Leaf) -or
    (Test-Path -LiteralPath (Join-Path $PSScriptRoot "background.py") -PathType Leaf)
) {
    $PSScriptRoot
}
else {
    [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
}
$script:PackagedPythonw = Join-Path $script:ProjectRoot "runtime\pythonw.exe"
$script:DevelopmentPythonw = Join-Path $script:ProjectRoot ".venv\Scripts\pythonw.exe"
$script:Pythonw = if (
    Test-Path -LiteralPath $script:PackagedPythonw -PathType Leaf
) {
    $script:PackagedPythonw
}
else {
    $script:DevelopmentPythonw
}
$script:Background = Join-Path $script:ProjectRoot "background.py"
$script:DesktopWindow = Join-Path $script:ProjectRoot "scripts\desktop_window.py"
$script:IconPath = Join-Path $script:ProjectRoot "assets\orion.ico"
$script:LauncherScript = Join-Path $script:ProjectRoot "scripts\orion-launch.vbs"
$script:OrionUrl = "http://127.0.0.1:8765"
$script:RuntimeMutex = "Local\OrionHomeCinema"
$script:StopEvents = @(
    "Local\OrionHomeCinemaStop",
    "Local\StreamGafferStop"
)
$script:StartupPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$script:StartupName = "OrionHomeCinema"
$script:LogDirectory = if (
    Test-Path -LiteralPath (
        Join-Path $script:ProjectRoot "background.exe"
    ) -PathType Leaf
) {
    Join-Path $env:LOCALAPPDATA "Orion\logs"
}
else {
    Join-Path $script:ProjectRoot "logs"
}
$script:LogFile = Join-Path $script:LogDirectory "orion-tray.log"
# AVR preparation and rollback can precede Stremio's window wait.
$script:PlayerLaunchTimeoutSeconds = 180

function Write-TrayLog {
    param([string]$Message)

    try {
        New-Item -ItemType Directory -Path $script:LogDirectory -Force |
            Out-Null
        $line = "{0} | {1}" -f (
            [DateTime]::Now.ToString("yyyy-MM-dd HH:mm:ss")
        ), $Message
        Add-Content -LiteralPath $script:LogFile -Value $line -Encoding UTF8
    }
    catch {
    }
}

function Test-OrionRuntime {
    try {
        $mutex = [System.Threading.Mutex]::OpenExisting(
            $script:RuntimeMutex
        )
        $mutex.Dispose()
        return $true
    }
    catch [System.Threading.WaitHandleCannotBeOpenedException] {
        return $false
    }
    catch {
        return $false
    }
}

function Wait-OrionRuntime {
    param(
        [bool]$Expected,
        # Was 15 - too short under real machine load (other apps running,
        # first-time provider startup). A slow-but-genuine start was being
        # abandoned before the runtime ever finished, so Open-OrionDashboard
        # never got as far as opening a window at all - confirmed live,
        # 23 September 2026.
        [int]$TimeoutSeconds = 45
    )

    $timer = [System.Diagnostics.Stopwatch]::StartNew()

    while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
        if ((Test-OrionRuntime) -eq $Expected) {
            return $true
        }
        Start-Sleep -Milliseconds 100
    }

    return (Test-OrionRuntime) -eq $Expected
}

function Start-OrionRuntime {
    if (Test-OrionRuntime) {
        return Wait-OrionDashboard
    }

    $packagedRuntime = Join-Path $script:ProjectRoot "background.exe"

    if (Test-Path -LiteralPath $packagedRuntime -PathType Leaf) {
        Start-Process `
            -FilePath $packagedRuntime `
            -WorkingDirectory $script:ProjectRoot `
            -WindowStyle Hidden

        $started = Wait-OrionRuntime -Expected $true
        if ($started) {
            $started = Wait-OrionDashboard
        }
        Write-TrayLog $(
            if ($started) { "StreamGaffer started." }
            else { "StreamGaffer did not start within 45 seconds." }
        )
        return $started
    }

    if (-not (Test-Path -LiteralPath $script:Pythonw -PathType Leaf)) {
        Write-TrayLog "The local Python environment was not found."
        return $false
    }

    Start-Process `
        -FilePath $script:Pythonw `
        -ArgumentList ('"{0}"' -f $script:Background) `
        -WorkingDirectory $script:ProjectRoot `
        -WindowStyle Hidden

    $started = Wait-OrionRuntime -Expected $true
    if ($started) {
        $started = Wait-OrionDashboard
    }
    Write-TrayLog $(
        if ($started) { "StreamGaffer started." }
        else { "StreamGaffer did not start within 45 seconds." }
    )
    return $started
}

function Stop-OrionRuntime {
    if (-not (Test-OrionRuntime)) {
        return $true
    }

    $signalled = $false

    foreach ($name in $script:StopEvents) {
        try {
            $signal = [System.Threading.EventWaitHandle]::OpenExisting(
                $name
            )
            $signal.Set() | Out-Null
            $signal.Dispose()
            $signalled = $true
        }
        catch {
        }
    }

    if (-not $signalled) {
        Write-TrayLog "StreamGaffer did not accept the safe stop request."
        return $false
    }

    $stopped = Wait-OrionRuntime -Expected $false
    Write-TrayLog $(
        if ($stopped) { "StreamGaffer stopped safely." }
        else { "StreamGaffer is still completing recovery after 45 seconds." }
    )
    return $stopped
}

function Restart-OrionRuntime {
    if (-not (Stop-OrionRuntime)) {
        return $false
    }
    return Start-OrionRuntime
}

function Resolve-TrayIcon {
    $candidates = @(
        $script:IconPath,
        (Join-Path $PSScriptRoot "assets\orion.ico"),
        (Join-Path $PSScriptRoot "orion.ico"),
        (Join-Path $script:ProjectRoot "tray_app\assets\orion.ico"),
        (Join-Path $script:ProjectRoot "desktop_window\assets\orion.ico")
    )

    foreach ($path in $candidates) {
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            return [System.Drawing.Icon]::new($path)
        }
    }

    foreach ($exe in @(
        (Join-Path $PSScriptRoot "tray_app\tray_app.exe"),
        (Join-Path $script:ProjectRoot "tray_app\tray_app.exe"),
        (Join-Path $PSScriptRoot "background.exe"),
        (Join-Path $script:ProjectRoot "background.exe")
    )) {
        if (Test-Path -LiteralPath $exe -PathType Leaf) {
            return [System.Drawing.Icon]::ExtractAssociatedIcon($exe)
        }
    }

    return [System.Drawing.SystemIcons]::Application
}

function Test-OrionPortOpen {
    # A raw TCP connect, not an HTTP request - deliberately, after this
    # exact readiness check kept reporting "not ready" live tonight even
    # though a plain, separate check against the same URL succeeded at
    # the same moment. Invoke-WebRequest carries real extra machinery
    # or a slow-starting instance (proxy auto-detection, response
    # parsing, TLS/IE-engine dependencies depending on the host's own
    # PowerShell/.NET configuration) that a bare socket connect has none
    # of. Werkzeug (Flask's dev server, threaded=True) binds and starts
    # accepting connections before app.run() returns, and the API
    # thread starts before providers do in OrionRuntime.run() - so "the
    # port accepts a connection" is already a genuine readiness signal
    # for this app, not just a weaker proxy for one.
    param(
        [string]$ComputerName = "127.0.0.1",
        [int]$Port = 8765,
        [int]$TimeoutMilliseconds = 500
    )

    $client = $null

    try {
        $client = [System.Net.Sockets.TcpClient]::new()
        $connectResult = $client.BeginConnect(
            $ComputerName,
            $Port,
            $null,
            $null
        )
        $connected = $connectResult.AsyncWaitHandle.WaitOne(
            $TimeoutMilliseconds
        )

        if ($connected -and $client.Connected) {
            $client.EndConnect($connectResult)
            return $true
        }

        return $false
    }
    catch {
        return $false
    }
    finally {
        if ($null -ne $client) {
            $client.Close()
        }
    }
}

function Wait-OrionDashboard {
    # Was 20 - same real-world slow-start problem as Wait-OrionRuntime's
    # default above.
    param([int]$TimeoutSeconds = 45)

    $timer = [System.Diagnostics.Stopwatch]::StartNew()

    while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
        if (Test-OrionPortOpen) {
            return $true
        }
        Start-Sleep -Milliseconds 250
    }

    Write-TrayLog "Dashboard did not answer within $TimeoutSeconds seconds."
    return $false
}

function Open-OrionWindow {
    # Split out of Open-OrionDashboard so the tray's own Restart action
    # (runtime already confirmed up by Restart-OrionRuntime, not
    # Start-OrionRuntime) can reuse the exact same window-opening logic
    # without starting a second runtime on top of the one just restarted.
    $packagedWindow = Join-Path $script:ProjectRoot (
        "desktop_window\desktop_window.exe"
    )

    if (Test-Path -LiteralPath $packagedWindow -PathType Leaf) {
        Start-Process `
            -FilePath $packagedWindow `
            -WorkingDirectory (
                [System.IO.Path]::GetDirectoryName($packagedWindow)
            )
        return $true
    }

    # EXPECTED on every source/dev install, every single time a window
    # opens - $packagedWindow only exists in a packaged (Nuitka-built)
    # install, never in a source checkout. This line does not mean the
    # window failed to open; it just means the packaged-exe path was
    # checked first (as it should be) and wasn't there, so the pythonw
    # fallback below ran instead - which is the normal, working path for
    # a source install. Re-confirmed live 1 October 2026 after this line
    # was mistaken for a possible bug: the window opened correctly on the
    # exact restart that logged it. If investigating a real "window
    # didn't open" report, look for the actual symptom (no window on
    # screen) rather than this line's presence - it appears on every
    # restart regardless of whether anything is wrong.
    Write-TrayLog (
        "Native window was not found at $packagedWindow."
    )

    if (Test-Path -LiteralPath $script:Pythonw -PathType Leaf) {
        Start-Process `
            -FilePath $script:Pythonw `
            -ArgumentList ('"{0}"' -f $script:DesktopWindow) `
            -WorkingDirectory $script:ProjectRoot
    }
    else {
        Start-Process $script:OrionUrl
    }
    return $true
}

function Open-OrionDashboard {
    if (Start-OrionRuntime) {
        return Open-OrionWindow
    }
    return $false
}

function Get-OrionPlayerCatalog {
    if (-not (Test-OrionRuntime)) {
        return $null
    }

    try {
        return Invoke-RestMethod `
            -Uri "$($script:OrionUrl)/tray/players" `
            -Method Get `
            -TimeoutSec 5
    }
    catch {
        Write-TrayLog "Player list unavailable: $($_.Exception.Message)"
        return $null
    }
}

$script:PlayerMenuItems = @()

function Update-OrionPlayerMenu {
    param($Menu)

    foreach ($playerItem in $script:PlayerMenuItems) {
        $Menu.Items.Remove($playerItem)
        $playerItem.Dispose()
    }
    $script:PlayerMenuItems = @()

    $catalog = Get-OrionPlayerCatalog
    $insertAt = 2
    $players = @()

    if ($null -ne $catalog) {
        $players = @($catalog.players)
    }

    # Only when StreamGaffer itself could not be reached. An empty list from
    # a running StreamGaffer means no player is installed, and then there is
    # nothing to launch.
    if ($null -eq $catalog) {
        $players = @(
            @{ id = "stremio"; name = "Stremio"; can_open = $false },
            @{ id = "nuvio"; name = "Nuvio"; can_open = $false }
        )
    }

    foreach ($player in $players) {

        $playerItem = [System.Windows.Forms.ToolStripMenuItem]::new(
            "Launch $($player.name)"
        )
        $playerItem.Tag = [string]$player.id
        $playerItem.Enabled = [bool]$player.can_open
        $playerItem.Padding = (
            [System.Windows.Forms.Padding]::new(14, 7, 18, 7)
        )
        $playerItem.add_Click({
            param($sender, $eventArgs)

            $message = Invoke-OrionPlayer ([string]$sender.Tag)
            $notify.ShowBalloonTip(
                4000,
                "StreamGaffer",
                $message,
                [System.Windows.Forms.ToolTipIcon]::Info
            )
        })
        $Menu.Items.Insert($insertAt, $playerItem)
        $script:PlayerMenuItems += $playerItem
        $insertAt += 1
    }
}

function Invoke-OrionPlayer {
    param([string]$PlayerId)

    $catalog = Get-OrionPlayerCatalog

    if ($null -eq $catalog) {
        return "StreamGaffer could not load the available media players."
    }

    $player = @($catalog.players) |
        Where-Object { $_.id -eq $PlayerId } |
        Select-Object -First 1

    if ($null -eq $player -or -not $player.available) {
        return "That media player is not available on this computer."
    }

    try {
        $response = Invoke-RestMethod `
            -Uri "$($script:OrionUrl)/tray/players/$PlayerId/launch" `
            -Method Post `
            -Body @{ token = [string]$catalog.token } `
            -ContentType "application/x-www-form-urlencoded" `
            -TimeoutSec $script:PlayerLaunchTimeoutSeconds
        Write-TrayLog $response.message
        return [string]$response.message
    }
    catch {
        Write-TrayLog "Player launch failed: $($_.Exception.Message)"
        return "StreamGaffer could not launch the media player."
    }
}

$script:ShownGuidedSessionId = $null

function Get-OrionGuidedRecommendation {
    # The guided spatial-audio advice for the film that is playing, or $null.
    # Asked of the running app, and only when it is running. A short timeout
    # because this runs on the tray's own thread.
    if (-not (Test-OrionRuntime)) {
        return $null
    }

    try {
        $status = Invoke-RestMethod `
            -Uri "$($script:OrionUrl)/audio-guidance/status" `
            -Method Get `
            -TimeoutSec 2
    }
    catch {
        return $null
    }

    $message = [string]$status.guided_recommendation
    $sessionId = [string]$status.session_id

    if ([string]::IsNullOrWhiteSpace($message) -or
        [string]::IsNullOrWhiteSpace($sessionId)) {
        return $null
    }

    # The dashboard repeats the same advice on every poll, so each playback
    # session is announced once.
    if ($sessionId -eq $script:ShownGuidedSessionId) {
        return $null
    }

    $script:ShownGuidedSessionId = $sessionId
    return $message
}

function Get-PackagedTrayCommand {
    $exe = Join-Path $script:ProjectRoot "tray_app\tray_app.exe"

    if (Test-Path -LiteralPath $exe -PathType Leaf) {
        return ('"{0}"' -f $exe)
    }

    return $null
}

function Get-StartupCommand {
    $packaged = Get-PackagedTrayCommand

    if ($null -ne $packaged) {
        return $packaged
    }

    return ('wscript.exe //B //Nologo "{0}"' -f $script:LauncherScript)
}

function Get-LegacyStartupCommand {
    return (
        'powershell.exe -NoProfile -WindowStyle Hidden ' +
        '-ExecutionPolicy Bypass -File "{0}"' -f $PSCommandPath
    )
}

function Test-StartupEnabled {
    try {
        $value = Get-ItemPropertyValue `
            -Path $script:StartupPath `
            -Name $script:StartupName `
            -ErrorAction Stop
        $current = ([string]$value).Trim()
        return (
            $current -eq (Get-StartupCommand) -or
            $current -eq (Get-LegacyStartupCommand)
        )
    }
    catch {
        return $false
    }
}

function Set-StartupEnabled {
    param([bool]$Enabled)

    if ($Enabled) {
        New-Item -Path $script:StartupPath -Force | Out-Null
        New-ItemProperty `
            -Path $script:StartupPath `
            -Name $script:StartupName `
            -PropertyType String `
            -Value (Get-StartupCommand) `
            -Force | Out-Null
    }
    else {
        Remove-ItemProperty `
            -Path $script:StartupPath `
            -Name $script:StartupName `
            -ErrorAction SilentlyContinue
    }
}

function Close-OrionDesktopWindow {
    try {
        $hwnd = [OrionTrayDpi]::FindWindowW($null, "StreamGaffer")
        if ($hwnd -ne [IntPtr]::Zero) {
            [void][OrionTrayDpi]::PostMessageW(
                $hwnd,
                0x0010,
                [IntPtr]::Zero,
                [IntPtr]::Zero
            )
            Start-Sleep -Milliseconds 400
        }
    }
    catch {
    }

    $root = $script:ProjectRoot.TrimEnd("\") + "\"

    try {
        Get-CimInstance Win32_Process -ErrorAction Stop |
            ForEach-Object {
                $path = [string]$_.ExecutablePath
                $command = [string]$_.CommandLine
                $isWindow = $false

                if (
                    $path -and
                    $path.StartsWith(
                        $root,
                        [System.StringComparison]::OrdinalIgnoreCase
                    ) -and
                    $path.EndsWith(
                        "desktop_window.exe",
                        [System.StringComparison]::OrdinalIgnoreCase
                    )
                ) {
                    $isWindow = $true
                }

                if (
                    -not $isWindow -and
                    $command -and
                    $command.IndexOf(
                        "desktop_window.py",
                        [System.StringComparison]::OrdinalIgnoreCase
                    ) -ge 0 -and
                    $command.IndexOf(
                        $script:ProjectRoot,
                        [System.StringComparison]::OrdinalIgnoreCase
                    ) -ge 0
                ) {
                    $isWindow = $true
                }

                if ($isWindow) {
                    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
                }
            }
    }
    catch {
    }
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @"
using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;

public static class OrionTrayDpi
{
    [DllImport("user32.dll")]
    public static extern bool SetProcessDpiAwarenessContext(IntPtr value);

    [DllImport("gdi32.dll")]
    public static extern IntPtr CreateRoundRectRgn(
        int left,
        int top,
        int right,
        int bottom,
        int width,
        int height
    );

    [DllImport("gdi32.dll")]
    public static extern bool DeleteObject(IntPtr value);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr FindWindowW(string className, string windowName);

    [DllImport("user32.dll")]
    public static extern bool PostMessageW(
        IntPtr window,
        uint message,
        IntPtr wParam,
        IntPtr lParam
    );
}

public sealed class OrionMenuColors : ProfessionalColorTable
{
    private readonly Color background = Color.FromArgb(250, 250, 250);
    private readonly Color border = Color.FromArgb(218, 222, 228);
    private readonly Color selected = Color.FromArgb(235, 242, 249);

    public OrionMenuColors()
    {
        UseSystemColors = false;
    }

    public override Color ToolStripDropDownBackground { get { return background; } }
    public override Color ImageMarginGradientBegin { get { return background; } }
    public override Color ImageMarginGradientMiddle { get { return background; } }
    public override Color ImageMarginGradientEnd { get { return background; } }
    public override Color MenuBorder { get { return border; } }
    public override Color MenuItemBorder { get { return selected; } }
    public override Color MenuItemSelected { get { return selected; } }
    public override Color SeparatorDark { get { return border; } }
    public override Color SeparatorLight { get { return background; } }
}
"@ -ReferencedAssemblies System.Windows.Forms,System.Drawing

try {
    [OrionTrayDpi]::SetProcessDpiAwarenessContext([IntPtr](-4)) | Out-Null
}
catch {
    try {
        [System.Windows.Forms.Application]::SetHighDpiMode(
            [System.Windows.Forms.HighDpiMode]::SystemAware
        ) | Out-Null
    }
    catch {
    }
}

[System.Windows.Forms.Application]::EnableVisualStyles()

$createdNew = $false
$trayMutex = [System.Threading.Mutex]::new(
    $true,
    "Local\OrionHomeCinemaTray",
    [ref]$createdNew
)

if (-not $createdNew) {
    if ($OpenDashboard -and -not $SmokeTest) {
        Open-OrionDashboard | Out-Null
    }
    $trayMutex.Dispose()
    exit 0
}

$notify = $null
$menu = $null
$trayIcon = $null
$menuFont = $null
$guidedTimer = $null

try {
    Write-TrayLog ("Tray root is {0}." -f $script:ProjectRoot)

    if (-not $SmokeTest) {
        Start-OrionRuntime | Out-Null
        if ($OpenDashboard) {
            Open-OrionDashboard | Out-Null
        }
    }

    $notify = [System.Windows.Forms.NotifyIcon]::new()
    $trayIcon = Resolve-TrayIcon
    $notify.Icon = $trayIcon
    $notify.Text = "StreamGaffer"
    $notify.Visible = $true

    $menu = [System.Windows.Forms.ContextMenuStrip]::new()
    $fontName = if (
        [System.Drawing.FontFamily]::Families.Name -contains
            "Segoe UI Variable Text"
    ) {
        "Segoe UI Variable Text"
    }
    else {
        "Segoe UI"
    }
    $menuFont = [System.Drawing.Font]::new(
        $fontName,
        10.0,
        [System.Drawing.FontStyle]::Regular,
        [System.Drawing.GraphicsUnit]::Point
    )
    $menu.Font = $menuFont
    $menu.BackColor = [System.Drawing.Color]::FromArgb(250, 250, 250)
    $menu.ForeColor = [System.Drawing.Color]::FromArgb(31, 35, 41)
    $menu.ShowImageMargin = $false
    $menu.ShowCheckMargin = $false
    $menu.Padding = [System.Windows.Forms.Padding]::new(10)
    $menu.MinimumSize = [System.Drawing.Size]::new(320, 0)
    $menu.DropShadowEnabled = $true
    $menu.Renderer = [System.Windows.Forms.ToolStripProfessionalRenderer]::new(
        [OrionMenuColors]::new()
    )
    $openItem = $menu.Items.Add("Open StreamGaffer")
    $menu.Items.Add("-") | Out-Null
    $statusItem = $menu.Items.Add("Status")
    $statusItem.Enabled = $false
    $menu.Items.Add("-") | Out-Null
    $restartItem = $menu.Items.Add("Restart StreamGaffer")
    $stopItem = $menu.Items.Add("Stop StreamGaffer")
    $menu.Items.Add("-") | Out-Null
    $startupItem = $menu.Items.Add("Start with Windows")
    $startupItem.CheckOnClick = $false
    $menu.Items.Add("-") | Out-Null
    $exitItem = $menu.Items.Add("Exit StreamGaffer")

    foreach ($item in $menu.Items) {
        if ($item -is [System.Windows.Forms.ToolStripMenuItem]) {
            $item.Padding = [System.Windows.Forms.Padding]::new(14, 7, 18, 7)
        }
        elseif ($item -is [System.Windows.Forms.ToolStripSeparator]) {
            $item.Margin = [System.Windows.Forms.Padding]::new(8, 4, 8, 4)
        }
    }
    $notify.ContextMenuStrip = $menu

    $menu.add_Opened({
        $handle = [OrionTrayDpi]::CreateRoundRectRgn(
            0,
            0,
            $menu.Width + 1,
            $menu.Height + 1,
            16,
            16
        )

        if ($handle -ne [IntPtr]::Zero) {
            $previousRegion = $menu.Region
            $menu.Region = [System.Drawing.Region]::FromHrgn($handle)
            [OrionTrayDpi]::DeleteObject($handle) | Out-Null

            if ($null -ne $previousRegion) {
                $previousRegion.Dispose()
            }
        }
    })

    $menu.add_Opening({
        $running = Test-OrionRuntime
        $statusItem.Text = $(
            if ($running) { "Status: Running" }
            else { "Status: Stopped" }
        )
        $restartItem.Text = $(
            if ($running) { "Restart StreamGaffer" }
            else { "Start StreamGaffer" }
        )
        $stopItem.Enabled = $running
        Update-OrionPlayerMenu -Menu $menu
        $startupEnabled = Test-StartupEnabled
        $startupItem.Checked = $false
        $startupItem.Text = $(
            if ($startupEnabled) {
                ([char]0x2713).ToString() + "  Start with Windows"
            }
            else { "    Start with Windows" }
        )
        $notify.Text = $(
            if ($running) { "StreamGaffer - Running" }
            else { "StreamGaffer - Stopped" }
        )
    })

    $openItem.add_Click({
        Open-OrionDashboard | Out-Null
    })

    $restartItem.add_Click({
        # Pressed from the tray itself - unlike a restart triggered from
        # inside the dashboard or the phone (app/lifecycle.py's
        # keep_window_through_restart), there is no window open yet to
        # keep open here, so this always opens a fresh one once the
        # runtime is confirmed back, whether that's a genuine restart
        # or a first start from stopped.
        if (Test-OrionRuntime) {
            if (Restart-OrionRuntime) {
                Open-OrionWindow | Out-Null
            }
        }
        else {
            Open-OrionDashboard | Out-Null
        }
    })

    $stopItem.add_Click({
        Stop-OrionRuntime | Out-Null
    })

    $startupItem.add_Click({
        Set-StartupEnabled -Enabled (-not (Test-StartupEnabled))
        $startupItem.Text = $(
            if (Test-StartupEnabled) {
                ([char]0x2713).ToString() + "  Start with Windows"
            }
            else { "    Start with Windows" }
        )
    })

    $exitItem.add_Click({
        Close-OrionDesktopWindow
        Stop-OrionRuntime | Out-Null
        [System.Windows.Forms.Application]::ExitThread()
    })

    $notify.add_MouseClick({
        param($sender, $eventArgs)
        if ($eventArgs.Button -eq [System.Windows.Forms.MouseButtons]::Left) {
            Open-OrionDashboard | Out-Null
        }
    })

    # Shows the guided spatial-audio advice as a notification, once for
    # each playback session. A missed or odd answer never stops the tray.
    $guidedTimer = [System.Windows.Forms.Timer]::new()
    $guidedTimer.Interval = 5000
    $guidedTimer.add_Tick({
        try {
            $advice = Get-OrionGuidedRecommendation
            if ($null -ne $advice) {
                $notify.ShowBalloonTip(
                    8000,
                    "StreamGaffer",
                    $advice,
                    [System.Windows.Forms.ToolTipIcon]::Info
                )
            }
        }
        catch {
            Write-TrayLog "Guided advice check failed: $($_.Exception.Message)"
        }
    })

    if (-not $SmokeTest) {
        $guidedTimer.Start()
    }

    if ($SmokeTest) {
        $smokeTimer = [System.Windows.Forms.Timer]::new()
        $smokeTimer.Interval = 500
        $smokeTimer.add_Tick({
            $smokeTimer.Stop()
            [System.Windows.Forms.Application]::ExitThread()
        })
        $smokeTimer.Start()
    }

    [System.Windows.Forms.Application]::Run()
}
catch {
    Write-TrayLog "Tray controller failed: $($_.Exception.ToString())"
    throw
}
finally {
    if ($null -ne $guidedTimer) {
        $guidedTimer.Stop()
        $guidedTimer.Dispose()
    }
    if ($null -ne $notify) {
        $notify.Visible = $false
        $notify.Dispose()
    }
    if ($null -ne $menu) {
        $menu.Dispose()
    }
    if ($null -ne $menuFont) {
        $menuFont.Dispose()
    }
    if ($null -ne $trayIcon) {
        $trayIcon.Dispose()
    }
    if ($createdNew) {
        $trayMutex.ReleaseMutex()
    }
    $trayMutex.Dispose()
}
