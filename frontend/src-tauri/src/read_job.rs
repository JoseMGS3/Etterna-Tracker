//! Windows read-only worker containment. Runtime/update processes deliberately excluded.
use std::{ffi::c_void,io,mem::{size_of,zeroed},os::windows::io::AsRawHandle,process::Child};
type Handle=*mut c_void;
#[repr(C)]
struct BasicLimits {
    process_time:i64,job_time:i64,flags:u32,min_working:usize,max_working:usize,
    active:u32,affinity:usize,priority:u32,scheduling:u32,
}
#[repr(C)]
struct IoCounters {read_ops:u64,write_ops:u64,other_ops:u64,read_bytes:u64,write_bytes:u64,other_bytes:u64}
#[repr(C)]
struct ExtendedLimits {
    basic:BasicLimits,io:IoCounters,process_memory:usize,job_memory:usize,peak_process:usize,peak_job:usize,
}
#[link(name="kernel32")]
extern "system" {
    fn CreateJobObjectW(attributes:*mut c_void,name:*const u16)->Handle;
    fn SetInformationJobObject(job:Handle,class:i32,info:*const c_void,size:u32)->i32;
    fn AssignProcessToJobObject(job:Handle,process:Handle)->i32;
    fn CloseHandle(handle:Handle)->i32;
}
pub struct Job(Handle);
// Unique owned Windows kernel handle; it may be closed on a different thread.
unsafe impl Send for Job {}
impl Job {
    pub fn attach(child:&Child)->io::Result<Self>{
        unsafe{
            let handle=CreateJobObjectW(std::ptr::null_mut(),std::ptr::null());
            if handle.is_null(){return Err(io::Error::last_os_error())}
            let job=Self(handle);
            let mut info:ExtendedLimits=zeroed();
            info.basic.flags=0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if SetInformationJobObject(handle,9,&info as *const _ as *const c_void,size_of::<ExtendedLimits>() as u32)==0{
                return Err(io::Error::last_os_error())
            }
            if AssignProcessToJobObject(handle,child.as_raw_handle())==0{return Err(io::Error::last_os_error())}
            Ok(job)
        }
    }
}
impl Drop for Job{fn drop(&mut self){unsafe{CloseHandle(self.0);}}}
