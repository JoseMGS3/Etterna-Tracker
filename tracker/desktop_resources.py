"""Windows resource control for the dedicated update process, never the UI.

An unnamed Job Object groups the updater and its descendants. No kill-on-close
flag: normal cleanup is owned by the existing process/session lifecycle.
Do not attach the interactive controller or an existing game process.
"""
import ctypes as C
from ctypes import wintypes as W
import os
import time

PRIORITIES={"idle":0x40,"below_normal":0x4000,"normal":0x20}

class CpuRate(C.Structure):
    _fields_=[("ControlFlags",W.DWORD),("CpuRate",W.DWORD)]

class Accounting(C.Structure):
    _fields_=[(k,C.c_longlong) for k in ("TotalUserTime","TotalKernelTime","ThisPeriodTotalUserTime","ThisPeriodTotalKernelTime")]+[(k,W.DWORD) for k in ("TotalPageFaultCount","TotalProcesses","ActiveProcesses","TotalTerminatedProcesses")]

class BasicLimits(C.Structure):
    _fields_=[("PerProcessUserTimeLimit",C.c_longlong),("PerJobUserTimeLimit",C.c_longlong),
              ("LimitFlags",W.DWORD),("MinimumWorkingSetSize",C.c_size_t),("MaximumWorkingSetSize",C.c_size_t),
              ("ActiveProcessLimit",W.DWORD),("Affinity",C.c_size_t),("PriorityClass",W.DWORD),("SchedulingClass",W.DWORD)]

class IoCounters(C.Structure):
    _fields_=[(k,C.c_ulonglong) for k in ("ReadOperationCount","WriteOperationCount","OtherOperationCount","ReadTransferCount","WriteTransferCount","OtherTransferCount")]

class ExtendedLimits(C.Structure):
    _fields_=[("BasicLimitInformation",BasicLimits),("IoInfo",IoCounters),
              ("ProcessMemoryLimit",C.c_size_t),("JobMemoryLimit",C.c_size_t),
              ("PeakProcessMemoryUsed",C.c_size_t),("PeakJobMemoryUsed",C.c_size_t)]

def _kernel():
    k=C.WinDLL("kernel32",use_last_error=True)
    signatures={
        "CreateJobObjectW":([C.c_void_p,W.LPCWSTR],W.HANDLE),
        "SetInformationJobObject":([W.HANDLE,C.c_int,C.c_void_p,W.DWORD],W.BOOL),
        "QueryInformationJobObject":([W.HANDLE,C.c_int,C.c_void_p,W.DWORD,C.POINTER(W.DWORD)],W.BOOL),
        "AssignProcessToJobObject":([W.HANDLE,W.HANDLE],W.BOOL),
        "GetCurrentProcess":([],W.HANDLE),
        "SetPriorityClass":([W.HANDLE,W.DWORD],W.BOOL),
        "CloseHandle":([W.HANDLE],W.BOOL),
        "GetActiveProcessorCount":([W.WORD],W.DWORD),
    }
    for name,(args,result) in signatures.items():
        fn=getattr(k,name);fn.argtypes=args;fn.restype=result
    return k

def _check(ok):
    if not ok:raise C.WinError(C.get_last_error())

def validate(cpu_limit,priority):
    if type(cpu_limit) is not int or not (cpu_limit==0 or 5<=cpu_limit<=100):
        raise ValueError("CPU limit must be 0 (unlimited) or 5–100")
    if priority not in PRIORITIES:raise ValueError("Invalid process priority")

class UpdateResources:
    def __init__(self,cpu_limit,priority):
        validate(cpu_limit,priority)
        self.cpu_limit=cpu_limit;self.priority=priority;self.handle=None
        self.warning=None;self.k=None;self.started=time.perf_counter()
        if os.name!="nt":
            if cpu_limit:raise ValueError("CPU hard cap is only supported on Windows")
            self.warning="Windows job accounting unavailable on this platform"
            return
        k=self.k=_kernel()
        process=k.GetCurrentProcess()
        try:
            # Below-normal or idle is inherited by Windows descendants that
            # do not explicitly override their priority class.
            _check(k.SetPriorityClass(process,PRIORITIES[priority]))
            self.handle=k.CreateJobObjectW(None,None)
            _check(self.handle)
            if cpu_limit:
                config=CpuRate(0x1|0x4,cpu_limit*100)
                _check(k.SetInformationJobObject(self.handle,15,C.byref(config),C.sizeof(config)))
            _check(k.AssignProcessToJobObject(self.handle,process))
            self.started=time.perf_counter()
        except OSError as exc:
            self.close()
            if cpu_limit:raise RuntimeError("Requested Windows CPU cap could not be applied: "+str(exc)) from exc
            self.warning="Windows resource control/accounting unavailable: "+str(exc)

    def metrics(self):
        if not self.handle:return {}
        a=Accounting();m=ExtendedLimits()
        try:
            _check(self.k.QueryInformationJobObject(self.handle,1,C.byref(a),C.sizeof(a),None))
            _check(self.k.QueryInformationJobObject(self.handle,9,C.byref(m),C.sizeof(m),None))
        except OSError as exc:
            self.warning="Windows job measurements unavailable: "+str(exc)
            return {}
        cpu=(a.TotalUserTime+a.TotalKernelTime)/1e7
        elapsed=max(.001,time.perf_counter()-self.started)
        processors=self.k.GetActiveProcessorCount(0xffff) or os.cpu_count() or 1
        return {"resource_cpu_seconds":round(cpu,3),"resource_cpu_avg_percent":round(100*cpu/(elapsed*processors),3),
                "resource_peak_commit_mib":round(m.PeakJobMemoryUsed/1048576,3),
                "resource_processes_total":int(a.TotalProcesses),"resource_cpu_limit_percent":self.cpu_limit}

    def close(self):
        if self.handle:
            self.k.CloseHandle(self.handle);self.handle=None
