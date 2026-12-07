param(
    [Parameter(Mandatory)] [uri] $Dashboard,
    [ValidateSet('State', 'Agenda', 'Timer', 'Stopwatch', 'Focus', 'Reminder')] [string] $Action = 'State',
    [ValidateRange(1, 1440)] [int] $Minutes = 25,
    [ValidateRange(0, 2)] [int] $Slot = 0,
    [ValidateSet('start', 'pause', 'resume', 'cancel', 'restart', 'reset', 'skip', 'lap', 'clear-laps')] [string] $Command = 'start',
    [ValidateSet('Classic', 'Extended', 'Short')] [string] $Preset = 'Classic',
    [ValidateLength(0, 24)] [string] $Title = '',
    [ValidateLength(0, 48)] [string] $Body = ''
)

$ErrorActionPreference = 'Stop'
if (!$Dashboard.IsAbsoluteUri -or $Dashboard.Scheme -ne 'http' -or $Dashboard.UserInfo -or $Dashboard.Query -or $Dashboard.Fragment) {
    throw 'Supply the trusted-LAN dashboard HTTP address and port.'
}
if ($Title -notmatch '^[ -~]*$' -or $Body -notmatch '^[ -~]*$') { throw 'The OLED text fields accept ASCII.' }
$base = $Dashboard.GetLeftPart([UriPartial]::Authority)
function Read-Dashboard([string] $Path) {
    Invoke-RestMethod -Uri ($base + $Path) -TimeoutSec 5 -MaximumRedirection 0
}
function Send-Dashboard([string] $Path, [hashtable] $Data) {
    $session = Read-Dashboard '/api/v1/control/session'
    $Data.csrf = $session.csrf
    Invoke-RestMethod -Uri ($base + $Path) -Method Post -TimeoutSec 6 -MaximumRedirection 0 `
        -ContentType 'application/json' -Headers @{ Origin = $base } -Body ($Data | ConvertTo-Json -Depth 4 -Compress)
}

switch ($Action) {
    'State' { Read-Dashboard '/api/v1/productivity/state'; return }
    'Agenda' { Read-Dashboard '/api/v1/productivity/schedule'; return }
    'Timer' {
        if ($Command -notin @('start', 'pause', 'resume', 'cancel', 'restart')) { throw 'Unsupported timer command.' }
        $wire = "timer $Command $Slot"
        if ($Command -eq 'start') { $wire = "$wire $($Minutes * 60) $Title".TrimEnd() }
    }
    'Stopwatch' {
        if ($Command -notin @('start', 'pause', 'resume', 'reset', 'lap', 'clear-laps')) { throw 'Unsupported stopwatch command.' }
        $wire = "stopwatch $Command"
    }
    'Focus' {
        if ($Command -notin @('start', 'pause', 'resume', 'cancel', 'restart', 'skip')) { throw 'Unsupported focus command.' }
        $wire = "focus $Command"
        if ($Command -eq 'start') {
            $lengths = @{ Classic = '25 5 15'; Extended = '50 10 20'; Short = '15 5 15' }[$Preset]
            $wire = "$wire $lengths 4 0 1 0 $Title".TrimEnd()
        }
    }
    'Reminder' {
        if (!$Title.Trim()) { throw 'Provide a reminder title.' }
        $schedule = Read-Dashboard '/api/v1/productivity/schedule'
        $item = @{ id = 0; title = $Title.Trim(); body = $Body.Trim(); kind = 'reminder'; repeat = 'once';
            start = [long]$schedule.ts + $Minutes * 60; offset = [int][DateTimeOffset]::Now.Offset.TotalMinutes;
            days = 0; interval = 0; enabled = $true; end = 0 }
        Send-Dashboard '/api/v1/productivity/schedule' @{ op = 'save'; revision = $schedule.revision; item = $item }
        return
    }
}
Send-Dashboard '/api/v1/control/set' @{ op = 'productivity'; command = $wire }
