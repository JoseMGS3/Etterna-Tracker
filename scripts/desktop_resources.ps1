# Read-only sample of Tracker and currently observed descendant processes.
param([int]$TrackerPid=0,[ValidateRange(1,120)][int]$Seconds=20)
$ErrorActionPreference="Stop"
if ($TrackerPid -eq 0) {
    $roots=@(Get-Process -Name "etterna-tracker-desktop" -ErrorAction SilentlyContinue)
    if ($roots.Count -ne 1) { throw "Start exactly one Tracker desktop process or pass -TrackerPid explicitly." }
    $TrackerPid=$roots[0].Id
}
$logical=[Environment]::ProcessorCount
function Snapshot {
    $all=@(Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId)
    $ids=[System.Collections.Generic.HashSet[int]]::new()
    [void]$ids.Add($TrackerPid)
    do {
        $changed=$false
        foreach ($p in $all) { if ($ids.Contains([int]$p.ParentProcessId) -and $ids.Add([int]$p.ProcessId)) { $changed=$true } }
    } while ($changed)
    $rows=@{}
    foreach ($id in $ids) {
        try {
            $p=Get-Process -Id $id -ErrorAction Stop
            $key="$($p.Id):$($p.StartTime.ToUniversalTime().Ticks)"
            $rows[$key]=[pscustomobject]@{cpu=[double]$p.CPU;working=[double]$p.WorkingSet64;private=[double]$p.PrivateMemorySize64}
        } catch { }
    }
    return $rows
}
$clock=[Diagnostics.Stopwatch]::StartNew()
$prev=Snapshot
$prevTime=$clock.Elapsed.TotalSeconds
$samples=@()
for ($i=0;$i -lt $Seconds;$i++) {
    Start-Sleep -Seconds 1
    $current=Snapshot
    $now=$clock.Elapsed.TotalSeconds
    $delta=0.0;$working=0.0;$private=0.0
    foreach ($key in $current.Keys) {
        $r=$current[$key]
        $working+=$r.working;$private+=$r.private
        if ($prev.ContainsKey($key)) { $delta+=[Math]::Max(0,$r.cpu-$prev[$key].cpu) }
    }
    $cpu=100*$delta/([Math]::Max(0.001,$now-$prevTime)*$logical)
    $samples+=[pscustomobject]@{seconds=[Math]::Round($now,2);cpu_machine_pct=[Math]::Round($cpu,3);working_set_mib=[Math]::Round($working/1MB,2);private_mib=[Math]::Round($private/1MB,2);processes=$current.Count}
    $prev=$current;$prevTime=$now
}
[pscustomobject]@{tracker_pid=$TrackerPid;logical_processors=$logical;sample_count=$samples.Count;average_cpu_machine_pct=[Math]::Round(($samples|Measure-Object cpu_machine_pct -Average).Average,3);peak_working_set_mib=($samples|Measure-Object working_set_mib -Maximum).Maximum;peak_private_mib=($samples|Measure-Object private_mib -Maximum).Maximum;notes="Observed process tree only. Shared working-set pages may be counted more than once; short-lived or detached processes may be missed. CPU is normalized to machine logical processors.";samples=$samples}|ConvertTo-Json -Depth 5
