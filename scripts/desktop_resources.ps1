# Read-only sampled Windows process tree; optional isolated CPU counter self-test.
param([int]$TrackerPid=0,[ValidateRange(1,120)][int]$Seconds=20,[switch]$SelfTest)
$ErrorActionPreference="Stop"
$logical=[int](Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
if ($logical -lt 1) { throw "Unable to determine machine CPU count." }
function Snapshot([int]$RootId) {
    $all=@(Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,CreationDate,KernelModeTime,UserModeTime,WorkingSetSize,PrivatePageCount)
    $ids=[System.Collections.Generic.HashSet[int]]::new()
    [void]$ids.Add($RootId)
    do {
        $changed=$false
        foreach ($p in $all) { if ($ids.Contains([int]$p.ParentProcessId) -and $ids.Add([int]$p.ProcessId)) { $changed=$true } }
    } while ($changed)
    $rows=@{}
    foreach ($p in $all) {
        if (-not $ids.Contains([int]$p.ProcessId)) { continue }
        if ($null -eq $p.CreationDate) { continue }
        $key="$($p.ProcessId):$($p.CreationDate.ToUniversalTime().Ticks)"
        $cpu=$null
        if ($null -ne $p.KernelModeTime -and $null -ne $p.UserModeTime) {
            $cpu=([double]$p.KernelModeTime+[double]$p.UserModeTime)/10000000.0
        }
        $rows[$key]=[pscustomobject]@{id=[int]$p.ProcessId;cpu=$cpu;working=[double]$p.WorkingSetSize;private=[double]$p.PrivatePageCount}
    }
    return $rows
}
function Difference($previous,$current) {
    $delta=0.0;$matched=0;$missing=0;$working=0.0;$private=0.0
    foreach ($key in $current.Keys) {
        $r=$current[$key];$working+=$r.working;$private+=$r.private
        if ($previous.ContainsKey($key)) {
            $old=$previous[$key]
            if ($null -ne $old.cpu -and $null -ne $r.cpu -and $r.cpu -ge $old.cpu) {
                $delta+=$r.cpu-$old.cpu;$matched++
            } else {$missing++}
        }
    }
    [pscustomobject]@{delta=$delta;matched=$matched;missing=$missing;working=$working;private=$private}
}
if ($SelfTest) {
    # Burn at most one thread for ~0.6 CPU seconds, in this script only.
    $before=Snapshot $PID
    $proc=[Diagnostics.Process]::GetCurrentProcess();$proc.Refresh()
    $cpu0=$proc.TotalProcessorTime.TotalSeconds
    $wall=[Diagnostics.Stopwatch]::StartNew()
    do {$proc.Refresh()} while (($proc.TotalProcessorTime.TotalSeconds-$cpu0 -lt 0.6) -and $wall.Elapsed.TotalSeconds -lt 5)
    $after=Snapshot $PID
    $d=Difference $before $after
    $ok=$d.matched -gt 0 -and $d.delta -gt 0.1
    [pscustomobject]@{self_test_passed=$ok;measured_cpu_seconds=[Math]::Round($d.delta,4);matched=$d.matched;missing=$d.missing;source="Win32_Process KernelModeTime + UserModeTime (100ns)"}|ConvertTo-Json
    if (-not $ok) { exit 1 };exit 0
}
if ($TrackerPid -eq 0) {
    $roots=@(Get-Process -Name "etterna-tracker-desktop" -ErrorAction SilentlyContinue)
    if ($roots.Count -ne 1) { throw "Start exactly one Tracker desktop process or pass -TrackerPid explicitly." }
    $TrackerPid=$roots[0].Id
}
$clock=[Diagnostics.Stopwatch]::StartNew()
$prev=Snapshot $TrackerPid
$rootKey=@($prev.Keys|Where-Object {$prev[$_].id -eq $TrackerPid})
if ($rootKey.Count -ne 1) { throw "Tracker root unavailable." }
$prevTime=$clock.Elapsed.TotalSeconds
$samples=@();$totalCpu=0.0;$validSeconds=0.0
for ($i=0;$i -lt $Seconds;$i++) {
    Start-Sleep -Seconds 1
    $current=Snapshot $TrackerPid
    $now=$clock.Elapsed.TotalSeconds
    if (-not $current.ContainsKey($rootKey[0])) { throw "Tracker exited or root PID was reused." }
    $d=Difference $prev $current
    $elapsed=[Math]::Max(0.001,$now-$prevTime)
    $cpu=$null
    if ($d.matched -gt 0 -and $d.missing -eq 0) {
        $cpu=[Math]::Round(100*$d.delta/($elapsed*$logical),4)
        $totalCpu+=$d.delta;$validSeconds+=$elapsed
    }
    $samples+=[pscustomobject]@{seconds=[Math]::Round($now,2);cpu_machine_pct=$cpu;cpu_seconds=[Math]::Round($d.delta,5);matched_cpu_processes=$d.matched;missing_cpu_processes=$d.missing;working_set_mib=[Math]::Round($d.working/1MB,2);private_mib=[Math]::Round($d.private/1MB,2);processes=$current.Count}
    $prev=$current;$prevTime=$now
}
$average=$null
if ($validSeconds -gt 0) {$average=[Math]::Round(100*$totalCpu/($validSeconds*$logical),4)}
[pscustomobject]@{tracker_pid=$TrackerPid;logical_processors=$logical;sample_count=$samples.Count;valid_cpu_seconds=[Math]::Round($validSeconds,3);average_cpu_machine_pct=$average;observed_cpu_seconds=[Math]::Round($totalCpu,5);peak_working_set_mib=($samples|Measure-Object working_set_mib -Maximum).Maximum;peak_private_mib=($samples|Measure-Object private_mib -Maximum).Maximum;notes="Cumulative CIM CPU counters, matched process identity only. New/exited or detached processes may be missed; shared working-set pages may be counted more than once. Null CPU means insufficient counters. Run -SelfTest to verify counter response.";samples=$samples}|ConvertTo-Json -Depth 5
