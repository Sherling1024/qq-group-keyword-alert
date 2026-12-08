# Auto-start NapCat (with quick login) and the QQ keyword alert tool.
# Run by the Startup-folder shortcut (install-autostart.ps1). ASCII-only:
# Windows PowerShell 5.1 reads BOM-less UTF-8 as ANSI and would garble Chinese.

$ErrorActionPreference = 'SilentlyContinue'
$ToolDir = $PSScriptRoot
$NapCatDir = 'C:\path\to\NapCat.Shell_2'   # EDIT ME: your NapCat folder
$QQNumber = '123456789'                # EDIT ME: your QQ number
$LogDir = Join-Path $ToolDir 'logs'
$LogFile = Join-Path $LogDir 'autostart.log'

# OneBot WebSocket port: read once from the tool config so both stay in sync.
# (A Windows reserved port range made 3001 unbindable, hence a custom port.)
$OneBotPort = 3001
$toolCfg = Join-Path $ToolDir 'config.json'
if (Test-Path $toolCfg) {
    $raw = Get-Content -LiteralPath $toolCfg -Raw -Encoding UTF8
    if ($raw -match 'ws://[^"]*:(\d{2,5})') { $OneBotPort = [int]$Matches[1] }
}

if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
}

function Write-Log([string]$Message) {
    $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
}

function Test-Port([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync('127.0.0.1', $Port)
        $ok = $task.Wait(800)
        return ($ok -and $client.Connected)
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Get-ToolProcess {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
        Where-Object { $_.CommandLine -and ($_.CommandLine -like '*main.py*') }
}

Write-Log '--- auto-start begin ---'

# Give the desktop, network and QQ's own autostart some time.
Start-Sleep -Seconds 20

# Load the optional login.env (account + password MD5) so NapCat can fall
# back to password login when the saved quick-login token has expired.
$envFile = Join-Path $ToolDir 'login.env'
if (Test-Path $envFile) {
    Get-Content -LiteralPath $envFile | ForEach-Object {
        if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\S.*?)\s*$') {
            $name = $matches[1]
            $value = $matches[2]
            [Environment]::SetEnvironmentVariable($name, $value, 'Process')
            if ($name -eq 'NAPCAT_QUICK_ACCOUNT') {
                [Environment]::SetEnvironmentVariable('ACCOUNT', $value, 'Process')
            }
        }
    }
    Write-Log 'login.env loaded (password fallback enabled).'
} else {
    Write-Log 'login.env not found; only quick login / QR fallback is available.'
}

$napCatReady = Test-Port $OneBotPort
if ($napCatReady) {
    Write-Log ('NapCat already listening on {0}, skip launch.' -f $OneBotPort)
} else {
    Write-Log 'NapCat is not running, launching with quick login.'
    $qq = Get-Process -Name QQ -ErrorAction SilentlyContinue
    if ($qq) {
        # Plain QQ (started by its own Run entry) would block NapCat's hook.
        Write-Log 'Closing the plain QQ instance so NapCat can take over.'
        $qq | ForEach-Object { $_.CloseMainWindow() | Out-Null }
        Start-Sleep -Seconds 3
        $qq = Get-Process -Name QQ -ErrorAction SilentlyContinue
        if ($qq) {
            Write-Log 'QQ is still running, trying a force stop.'
            $qq | Stop-Process -Force -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 3
        }
        if (Get-Process -Name QQ -ErrorAction SilentlyContinue) {
            Write-Log 'QQ could not be stopped (self protection); NapCat may fail to attach.'
        }
    }
    $launcher = Join-Path $NapCatDir 'launcher-user.bat'
    if (Test-Path $launcher) {
        $arguments = '/c "{0}" {1}' -f $launcher, $QQNumber
        Start-Process -FilePath 'cmd.exe' -ArgumentList $arguments -WorkingDirectory $NapCatDir -WindowStyle Hidden
        for ($i = 0; $i -lt 90; $i++) {
            Start-Sleep -Seconds 2
            if (Test-Port $OneBotPort) { break }
        }
        $napCatReady = Test-Port $OneBotPort
        if ($napCatReady) {
            Write-Log ('NapCat is up on port {0}.' -f $OneBotPort)
        } else {
            Write-Log 'NapCat did not become ready within 180s (quick login may need a QR scan once).'
        }
    } else {
        Write-Log ('launcher-user.bat not found under {0}' -f $NapCatDir)
    }
}

# Start the tool even if NapCat is not ready, so the UI is visible for a manual QR login.
$tool = Get-ToolProcess
if ($tool) {
    $first = $tool | Select-Object -First 1
    Write-Log ('Alert tool already running (pid {0}), skip launch.' -f $first.ProcessId)
} else {
    $pythonw = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\pythonw.exe'
    if (-not (Test-Path $pythonw)) {
        $pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
    }
    if (-not $pythonw) {
        Write-Log 'pythonw.exe not found, cannot start the alert tool.'
    } else {
        Start-Process -FilePath $pythonw -ArgumentList 'main.py' -WorkingDirectory $ToolDir
        Start-Sleep -Seconds 8
        if (Get-ToolProcess) {
            Write-Log 'Alert tool started (pythonw).'
        } else {
            # pythonw has no console, so a crash would be invisible: retry with python.exe
            $python = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
            if (Test-Path $python) {
                Write-Log 'pythonw launch produced no process, retrying with python.exe.'
                Start-Process -FilePath $python -ArgumentList 'main.py' -WorkingDirectory $ToolDir
            } else {
                Write-Log 'Alert tool did not start.'
            }
        }
    }
}

Write-Log '--- auto-start done ---'
