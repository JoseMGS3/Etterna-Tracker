#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde_json::{json, Value};
use std::{
    env,
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{Child, ChildStdin, ChildStdout, Command, Stdio},
    sync::{mpsc, Arc, Mutex, atomic::{AtomicBool,Ordering}},
    thread,
    time::{Duration,Instant},
};
use tauri::{Manager, State};
#[cfg(windows)]
mod read_job;

static SHUTTING_DOWN: AtomicBool = AtomicBool::new(false);

struct Worker {
    child: Child,
    requests: mpsc::SyncSender<(String,mpsc::Sender<Result<Value,String>>)>,
    #[cfg(windows)]
    _job: Option<read_job::Job>,
}
impl Drop for Worker {
    fn drop(&mut self) {
        // Close the read-only job before waiting: descendants cannot keep
        // inherited pipe handles alive after their worker has been removed.
        #[cfg(windows)]
        drop(self._job.take());
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn receive_response(receiver:&mpsc::Receiver<Result<Value,String>>,timeout:Duration)->Result<Value,String>{
    let started=Instant::now();
    loop {
        if SHUTTING_DOWN.load(Ordering::Acquire){return Err("Tracker is closing".into());}
        let remaining=timeout.saturating_sub(started.elapsed());
        if remaining.is_zero(){return Err("Worker response timed out".into());}
        match receiver.recv_timeout(remaining.min(Duration::from_millis(100))){
            Ok(result)=>return result,
            Err(mpsc::RecvTimeoutError::Timeout)=>continue,
            Err(mpsc::RecvTimeoutError::Disconnected)=>return Err("Worker response disconnected".into()),
        }
    }
}

struct Backend {
    python: PathBuf,
    repo: PathBuf,
    database: PathBuf,
    worker: Option<Worker>,
    runtime: Option<Worker>,
}
impl Backend {
    fn from_env() -> Result<Self, String> {
        let path = |key: &str| -> Result<PathBuf, String> {
            let value = env::var_os(key).ok_or_else(|| format!("Missing {key}; use the desktop development launcher"))?;
            std::fs::canonicalize(value).map_err(|e| format!("{key}: {e}"))
        };
        Ok(Self {
            python: path("ETTERNA_TRACKER_PYTHON")?,
            repo: path("ETTERNA_TRACKER_REPO")?,
            database: PathBuf::from(env::var_os("ETTERNA_TRACKER_DB").ok_or("Missing desktop DB path")?),
            worker: None,
            runtime: None,
        })
    }

    fn start(&self, runtime: bool) -> Result<Worker, String> {
        // Executable and paths are fixed by the trusted local launcher.
        // The webview can only request three read-only operations.
        let mut cmd = Command::new(&self.python);
        cmd.current_dir(&self.repo)
            .args(["-B", "-u", "-m", if runtime { "tracker.desktop_runtime" } else { "tracker.desktop_api" }, "serve", "--db"])
            .arg(&self.database)
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x08000000);
        }
        Worker::spawn(cmd,!runtime)
    }
}

impl Worker {
    fn spawn(mut cmd:Command,contain_descendants:bool)->Result<Self,String>{
        let mut child=cmd.spawn().map_err(|e|format!("Starting Python: {e}"))?;
        #[cfg(windows)]
        let job=if contain_descendants {
            match read_job::Job::attach(&child){
                Ok(job)=>Some(job),
                Err(e)=>{let _=child.kill();let _=child.wait();return Err(format!("Read worker containment: {e}"));}
            }
        }else{None};
        #[cfg(not(windows))]
        let _=contain_descendants;
        let input = child.stdin.take().ok_or("Missing Python stdin")?;
        let output = BufReader::new(child.stdout.take().ok_or("Missing Python stdout")?);
        let (requests,receiver)=mpsc::sync_channel::<(String,mpsc::Sender<Result<Value,String>>)>(1);
        thread::spawn(move || {
            let mut input=input;
            let mut output:BufReader<ChildStdout>=output;
            while let Ok((request,reply))=receiver.recv(){
                let result=(|| -> Result<Value,String> {
                    input.write_all(request.as_bytes()).map_err(|e|e.to_string())?;
                    input.write_all(b"\n").map_err(|e|e.to_string())?;
                    input.flush().map_err(|e|e.to_string())?;
                    let mut response=String::new();
                    if output.read_line(&mut response).map_err(|e|e.to_string())?==0 {
                        return Err("Python worker disconnected".into());
                    }
                    serde_json::from_str(&response).map_err(|e|format!("Invalid worker response: {e}"))
                })();
                let failed=result.is_err();
                if reply.send(result).is_err()||failed{break;}
            }
        });
        Ok(Worker { child, requests, #[cfg(windows)] _job:job })
    }
    fn exchange(&self,request:String,timeout:Duration)->Result<Value,String>{
        let (reply,receiver)=mpsc::channel();
        self.requests.try_send((request,reply)).map_err(|e|format!("Worker transport: {e}"))?;
        receive_response(&receiver,timeout)
    }
}

impl Backend {
    fn query(&mut self, command: String, args: Value, runtime: bool) -> Result<Value, String> {
        let timeout=if matches!(command.as_str(),"dan_judgments"|"score_chart_difficulty"|"library_preview"|"library_charts"){Duration::from_secs(75)}
            else if command=="artwork"||command=="judgments"||command=="save"{Duration::from_secs(30)}
            else{Duration::from_secs(15)};
        self.query_with_timeout(command,args,runtime,timeout)
    }

    fn query_with_timeout(&mut self, command: String, args: Value, runtime: bool,timeout:Duration) -> Result<Value, String> {
        let allowed=if runtime { matches!(command.as_str(), "status" | "settings" | "discover" | "save" | "update" | "library_status" | "library_start" | "library_resume" | "library_pause" | "library_cancel") } else { matches!(command.as_str(), "profile" | "plays" | "score" | "score_chart_difficulty" | "judgments" | "dan_judgments" | "charts" | "history" | "artwork" | "progression" | "clears" | "contributions" | "regular_rating" | "health" | "export_health" | "library_preview" | "library_charts") };
        let experimental = cfg!(debug_assertions) && env::var("ETTERNA_TRACKER_EXPERIMENTAL").ok().as_deref() == Some("1") && env::var_os("ETTERNA_TRACKER_BUNDLE").is_none();
        let allowed = allowed || (experimental && if runtime {
            matches!(command.as_str(), "native_mina_status" | "native_mina_probe" | "native_mina_clear" | "native_rating_shadow" | "native_rating_verified" | "r33_session")
        } else {
            matches!(command.as_str(), "recommended" | "personal_model" | "library_parity")
        });
        if !allowed || !args.is_object() {
            return Err("Unsupported desktop query".into());
        }
        let request = json!({"command": &command, "args": args}).to_string();
        if request.len() > 32768 {
            return Err("Request too large".into());
        }
        // A disconnected worker can be restarted once for read-only requests.
        // Never replay save/update: their result may have been lost after a side effect.
        let retry_safe = (!runtime && command != "export_health") || matches!(command.as_str(), "status" | "settings" | "discover" | "library_status");
        for attempt in 0..=1 {
        if SHUTTING_DOWN.load(Ordering::Acquire){return Err("Tracker is closing".into());}
        if runtime { if self.runtime.is_none() { self.runtime=Some(self.start(true)?); } }
        else if self.worker.is_none() { self.worker=Some(self.start(false)?); }
        let slot=if runtime { &mut self.runtime } else { &mut self.worker };
        let exchange = (|| -> Result<Value, String> {
            let worker = slot.as_mut().ok_or("Worker unavailable")?;
            worker.exchange(request.clone(),timeout)
        })();
        match exchange {
            Ok(response) if response["ok"] == true => return Ok(response["data"].clone()),
            Ok(response) if response["ok"] == false => return Err(response["error"].as_str().unwrap_or("Unknown backend error").into()),
            Ok(_) => { *slot = None; if !retry_safe || attempt==1 { return Err("Invalid worker response envelope".into()); } },
            Err(e) => {
                *slot = None;
                if !retry_safe || attempt==1 { return Err(e); }
            }
        }
        }
        Err("Worker recovery exhausted".into())
    }
}

struct DesktopState(Arc<Mutex<Result<Backend, String>>>);
struct RuntimeState(Arc<Mutex<Result<Backend, String>>>);

#[tauri::command]
async fn desktop_query(state: State<'_, DesktopState>, command: String, args: Value) -> Result<Value, String> {
    let backend = state.inner().0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut guard = backend.lock().map_err(|_| "Backend lock poisoned".to_string())?;
        guard.as_mut().map_err(|e| e.clone())?.query(command, args, false)
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn desktop_runtime(state: State<'_, RuntimeState>, command: String, args: Value) -> Result<Value, String> {
    let backend=state.inner().0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut guard=backend.lock().map_err(|_| "Runtime lock poisoned".to_string())?;
        guard.as_mut().map_err(|e|e.clone())?.query(command,args,true)
    }).await.map_err(|e|e.to_string())?
}

// This is a dedicated diagnostics process, never a shell or a backend worker.
#[cfg(windows)]
const DEBUG_CONSOLE_SCRIPT: &str = r#"
import sys, ctypes, queue, threading
ctypes.windll.kernel32.SetConsoleTitleW('Etterna-Tracker - Developer Console')
messages = queue.Queue(maxsize=200)
closed = threading.Event()
def receive():
    try:
        for line in sys.stdin.buffer:
            try:
                messages.put_nowait(line.decode('utf-8', errors='replace').rstrip('\r\n'))
            except queue.Full:
                pass
    finally:
        closed.set()
threading.Thread(target=receive, daemon=True).start()
with open('CONOUT$', 'w', encoding='utf-8', errors='replace', buffering=1) as out:
    print('Etterna-Tracker | Developer Console', file=out, flush=True)
    print('Read-only diagnostics. Close this window or disable Debug mode in Tracker.', file=out, flush=True)
    while not closed.is_set() or not messages.empty():
        try:
            print(messages.get(timeout=0.25), file=out, flush=True)
        except queue.Empty:
            pass
"#;

struct DebugWorker {
    child: Child,
    entries:mpsc::SyncSender<String>,
}
impl Drop for DebugWorker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
#[derive(Default)]
struct NativeDebugState(Arc<Mutex<Option<DebugWorker>>>);

#[cfg(windows)]
fn start_debug_console() -> Result<DebugWorker, String> {
    use std::os::windows::process::CommandExt;
    let python = env::var_os("ETTERNA_TRACKER_PYTHON").ok_or("Missing local Python launcher")?;
    let mut child = Command::new(python)
        .args(["-u", "-c", DEBUG_CONSOLE_SCRIPT])
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .creation_flags(0x00000010) // CREATE_NEW_CONSOLE
        .spawn().map_err(|e| format!("Opening Windows debug console: {e}"))?;
    let input = child.stdin.take().ok_or("Missing diagnostic stdin")?;
    let (entries,receiver)=mpsc::sync_channel::<String>(200);
    thread::spawn(move || {
        let mut input:ChildStdin=input;
        while let Ok(entry)=receiver.recv(){
            if writeln!(input,"{entry}").and_then(|_|input.flush()).is_err(){break;}
        }
    });
    Ok(DebugWorker { child, entries })
}
#[cfg(not(windows))]
fn start_debug_console() -> Result<DebugWorker, String> {
    Err("The native debug console is currently supported on Windows only".into())
}

#[tauri::command]
async fn desktop_debug(state: State<'_, NativeDebugState>, enabled: bool, entries: Vec<String>) -> Result<(), String> {
    if enabled && !(cfg!(debug_assertions) && env::var("ETTERNA_TRACKER_EXPERIMENTAL").ok().as_deref()==Some("1") && env::var_os("ETTERNA_TRACKER_BUNDLE").is_none()) {
        return Err("Debug console is available only in experimental development mode".into());
    }
    if entries.len() > 200 || entries.iter().any(|x| x.len() > 49152) {
        return Err("Diagnostic batch too large".into());
    }
    let shared = state.inner().0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut slot = shared.lock().map_err(|_| "Debug console lock poisoned".to_string())?;
        if SHUTTING_DOWN.load(Ordering::Acquire){*slot=None;return Err("Tracker is closing".into());}
        if !enabled {
            *slot = None;
            return Ok(());
        }
        if slot.is_none() {
            *slot = Some(start_debug_console()?);
        }
        let result = (|| -> Result<(), String> {
            let worker = slot.as_mut().ok_or("Debug console unavailable")?;
            if worker.child.try_wait().map_err(|e| e.to_string())?.is_some() {
                return Err("Debug console closed".into());
            }
            for entry in entries {
                let entry = entry.replace('\r', "\\r").replace('\n', "\\n");
                match worker.entries.try_send(entry){
                    Ok(())|Err(mpsc::TrySendError::Full(_))=>{},
                    Err(mpsc::TrySendError::Disconnected(_))=>return Err("Debug console disconnected".into()),
                }
            }
            Ok(())
        })();
        if result.is_err() { *slot = None; }
        result
    }).await.map_err(|e| e.to_string())?
}

fn minimize_preference() -> bool {
    env::var_os("ETTERNA_TRACKER_DB").and_then(|p| PathBuf::from(p).parent().map(|x|x.join("desktop-settings.json")))
        .and_then(|p|std::fs::read_to_string(p).ok()).and_then(|s|serde_json::from_str::<Value>(&s).ok())
        .and_then(|v|v["minimize_to_tray"].as_bool()).unwrap_or(false)
}
fn show_main(app: &tauri::AppHandle) {
    if let Some(w)=app.get_webview_window("main") { let _=w.show();let _=w.unminimize();let _=w.set_focus(); }
}
fn configure_launch()->Result<(),String>{
    // Debug builds keep the existing launcher contract. Release builds never
    // inherit development Python/Node/database paths from the shell.
    if cfg!(debug_assertions){return Ok(());}
    let exe=env::current_exe().map_err(|e|e.to_string())?;
    let runtime=exe.parent().ok_or("Missing executable directory")?.join("runtime");
    let runtime=std::fs::canonicalize(runtime).map_err(|e|format!("Missing packaged runtime: {e}"))?;
    let python=runtime.join("python/python.exe");
    if !python.is_file()||!runtime.join("bundle-manifest.json").is_file(){return Err("Incomplete packaged runtime".into());}
    let data=PathBuf::from(env::var_os("LOCALAPPDATA").ok_or("LOCALAPPDATA not available")?).join("Etterna-Tracker").join("data");
    std::fs::create_dir_all(&data).map_err(|e|e.to_string())?;
    env::set_var("ETTERNA_TRACKER_BUNDLE",&runtime);
    env::set_var("ETTERNA_TRACKER_PYTHON",&python);
    env::set_var("ETTERNA_TRACKER_REPO",runtime.join("app"));
    env::set_var("ETTERNA_TRACKER_DB",data.join("desktop-ui.db"));
    // Avoid arbitrary Node startup hooks inherited from a developer shell.
    for name in ["NODE_OPTIONS","NODE_PATH","PYTHONPATH","PYTHONHOME","ETTERNA_TRACKER_NATIVE_ROOT","MANIAHUB_THEORETICAL_RATE_ENGINE"]{env::remove_var(name);}
    let mut check=Command::new(&python);
    check.args(["-B","-c","from tracker.bundled_runtime import verify_bundle; verify_bundle()"]).current_dir(runtime.join("app"));
    #[cfg(windows)] {use std::os::windows::process::CommandExt;check.creation_flags(0x08000000);}
    let status=check.status().map_err(|e|format!("Packaged runtime check: {e}"))?;
    if !status.success(){return Err("Packaged runtime verification failed".into());}
    Ok(())
}
fn main() {
    configure_launch().expect("Etterna-Tracker startup failed");
    if !cfg!(debug_assertions)&&env::args().any(|a|a=="--runtime-check"){return;}
    let app = tauri::Builder::default()
        .manage(DesktopState(Arc::new(Mutex::new(Backend::from_env()))))
        .manage(RuntimeState(Arc::new(Mutex::new(Backend::from_env()))))
        .manage(NativeDebugState::default())
        .invoke_handler(tauri::generate_handler![desktop_query,desktop_runtime,desktop_debug])
        .setup(|app|{
            if cfg!(debug_assertions) && env::var_os("ETTERNA_TRACKER_BUNDLE").is_none() {
                if let Some(window)=app.get_webview_window("main") {
                    window.set_title("Etterna-Tracker Dev — My Stats")?;
                }
            }
            use tauri::menu::{Menu,MenuItem};
            use tauri::tray::{TrayIconBuilder,TrayIconEvent,MouseButton,MouseButtonState};
            let open=MenuItem::with_id(app,"open","Open Etterna-Tracker",true,None::<&str>)?;
            let quit=MenuItem::with_id(app,"quit","Quit",true,None::<&str>)?;
            let menu=Menu::with_items(app,&[&open,&quit])?;
            let mut tray=TrayIconBuilder::with_id("tracker").menu(&menu).tooltip("Etterna-Tracker")
                .on_menu_event(|app,event|match event.id.as_ref(){
                    "open"=>show_main(app),"quit"=>app.exit(0),_=>{}
                })
                .on_tray_icon_event(|tray,event|{
                    if let TrayIconEvent::Click{button:MouseButton::Left,button_state:MouseButtonState::Up,..}=event{show_main(tray.app_handle())}
                });
            if let Some(icon)=app.default_window_icon(){tray=tray.icon(icon.clone());}
            tray.build(app)?;
            // Start watcher even before the first frontend poll.
            let runtime=app.state::<RuntimeState>().inner().0.clone();
            tauri::async_runtime::spawn_blocking(move || {
                if let Ok(mut state)=runtime.lock(){if let Ok(backend)=state.as_mut(){let _=backend.query("status".into(),json!({}),true);}}
            });
            Ok(())
        })
        .on_window_event(|window,event|{
            if let tauri::WindowEvent::CloseRequested{api,..}=event {
                if window.label()=="main"&&minimize_preference(){api.prevent_close();let _=window.hide();}
            }
        })
        .build(tauri::generate_context!())
        .expect("error building Etterna-Tracker");
    app.run(|handle, event| {
        if let tauri::RunEvent::Exit = event {
            SHUTTING_DOWN.store(true,Ordering::Release);
            let debug = handle.state::<NativeDebugState>();
            if let Ok(mut slot) = debug.inner().0.lock() { *slot = None; };
            let managed = handle.state::<DesktopState>();
            if let Ok(mut state) = managed.inner().0.lock() {
                if let Ok(backend) = state.as_mut() {backend.worker = None;}
            };
            let managed = handle.state::<RuntimeState>();
            if let Ok(mut state)=managed.inner().0.lock(){if let Ok(backend)=state.as_mut(){backend.runtime=None;}};
        }
    });
}

#[cfg(test)]
mod tests {
 use super::*;
 #[test]
 fn deadline_and_disconnection_are_reported(){
  let (tx,rx)=mpsc::channel();
  assert_eq!(receive_response(&rx,Duration::from_millis(5)).unwrap_err(),"Worker response timed out");
  tx.send(Ok(json!({"ok":true}))).unwrap();
  assert_eq!(receive_response(&rx,Duration::from_secs(1)).unwrap()["ok"],true);
  drop(tx);
  assert_eq!(receive_response(&rx,Duration::from_secs(1)).unwrap_err(),"Worker response disconnected");
 }
}

#[cfg(test)]
mod process_tests {
    use super::*;
    fn fake(script:&str)->Worker{
        let mut cmd=Command::new(env::var_os("TRACKER_TEST_PYTHON").unwrap_or_else(||"python".into()));
        cmd.args(["-u","-c",script]).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit());
        Worker::spawn(cmd,true).expect("isolated test worker")
    }
    #[test]
    fn real_hung_child_is_terminated_and_replacement_answers(){
        let worker=fake("import sys,time,json\nsys.stdin.readline()\nprint(json.dumps({'ok':True}),flush=True)\nsys.stdin.readline()\ntime.sleep(60)");
        assert_eq!(worker.exchange("{}".into(),Duration::from_secs(10)).unwrap()["ok"],true);
        let start=Instant::now();
        let err=worker.exchange("{}".into(),Duration::from_millis(150)).unwrap_err();
        assert_eq!(err,"Worker response timed out");
        drop(worker);
        assert!(start.elapsed()<Duration::from_secs(10));
        let worker=fake("import sys,json\nfor line in sys.stdin: print(json.dumps({'ok':True,'data':42}),flush=True)");
        assert_eq!(worker.exchange("{}".into(),Duration::from_secs(10)).unwrap()["data"],42);
    }
    #[test]
    fn real_child_exit_and_malformed_response_are_detected(){
        let worker=fake("import sys\nsys.stdin.readline()");
        assert!(worker.exchange("{}".into(),Duration::from_secs(10)).is_err());
        drop(worker);
        let worker=fake("import sys\nsys.stdin.readline()\nprint('not JSON',flush=True)");
        assert!(worker.exchange("{}".into(),Duration::from_secs(10)).unwrap_err().contains("Invalid worker response"));
    }
    struct Fixture(PathBuf);
    impl Fixture{
        fn new()->Self{
            let n=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
            let path=env::temp_dir().join(format!("tracker-worker-test-{}-{n}",std::process::id()));
            std::fs::create_dir_all(path.join("tracker")).unwrap();
            std::fs::write(path.join("tracker/__init__.py"),"").unwrap();
            std::fs::write(path.join("tracker/desktop_api.py"),"import sys,json\nfor line in sys.stdin: print(json.dumps({'ok':True,'data':42}),flush=True)\n").unwrap();
            std::fs::write(path.join("tracker/desktop_runtime.py"),"import sys,json\nfor line in sys.stdin: print(json.dumps({'ok':True,'data':99}),flush=True)\n").unwrap();
            Self(path)
        }
        fn backend(&self)->Backend{
            Backend{python:PathBuf::from(env::var_os("TRACKER_TEST_PYTHON").unwrap_or_else(||"python".into())),
                repo:self.0.clone(),database:self.0.join("unused.db"),worker:None,runtime:None}
        }
    }
    impl Drop for Fixture{fn drop(&mut self){let _=std::fs::remove_dir_all(&self.0);}}
    #[test]
    fn backend_retries_hung_read_but_not_ambiguous_save(){
        let fixture=Fixture::new();
        let mut backend=fixture.backend();
        let worker=fake("import sys,time,json\nsys.stdin.readline()\nprint(json.dumps({'ok':True}),flush=True)\nsys.stdin.readline()\ntime.sleep(60)");
        assert_eq!(worker.exchange("{}".into(),Duration::from_secs(10)).unwrap()["ok"],true);
        backend.worker=Some(worker);
        assert_eq!(backend.query_with_timeout("plays".into(),json!({}),false,Duration::from_secs(3)).unwrap(),42);
        backend.runtime=Some(fake("import sys\nsys.stdin.readline()\nprint('bad',flush=True)"));
        assert!(backend.query_with_timeout("save".into(),json!({}),true,Duration::from_secs(10)).is_err());
        assert!(backend.runtime.is_none());
        // A subsequent explicit request may start a clean runtime.
        assert_eq!(backend.query_with_timeout("status".into(),json!({}),true,Duration::from_secs(10)).unwrap(),99);
    }

}
