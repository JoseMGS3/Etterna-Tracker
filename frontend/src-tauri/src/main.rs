#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde_json::{json, Value};
use std::{
    env,
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{Child, ChildStdin, ChildStdout, Command, Stdio},
    sync::{mpsc, Arc, Mutex},
    thread,
    time::Duration,
};
use tauri::{Manager, State};

struct Worker {
    child: Child,
    requests: mpsc::SyncSender<(String,mpsc::Sender<Result<Value,String>>)>,
}
impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn receive_response(receiver:&mpsc::Receiver<Result<Value,String>>,timeout:Duration)->Result<Value,String>{
    match receiver.recv_timeout(timeout){
        Ok(result)=>result,
        Err(mpsc::RecvTimeoutError::Timeout)=>Err("Worker response timed out".into()),
        Err(mpsc::RecvTimeoutError::Disconnected)=>Err("Worker response disconnected".into()),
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
            .args(["-u", "-m", if runtime { "tracker.desktop_runtime" } else { "tracker.desktop_api" }, "serve", "--db"])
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
        let mut child = cmd.spawn().map_err(|e| format!("Starting Python: {e}"))?;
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
        Ok(Worker { child, requests })
    }

    fn query(&mut self, command: String, args: Value, runtime: bool) -> Result<Value, String> {
        let allowed=if runtime { matches!(command.as_str(), "status" | "settings" | "discover" | "save" | "update") } else { matches!(command.as_str(), "profile" | "plays" | "score" | "judgments" | "dan_judgments" | "charts" | "history" | "artwork" | "progression" | "clears" | "contributions" | "regular_rating") };
        if !allowed || !args.is_object() {
            return Err("Unsupported desktop query".into());
        }
        let request = json!({"command": &command, "args": args}).to_string();
        if request.len() > 32768 {
            return Err("Request too large".into());
        }
        // A disconnected worker can be restarted once for read-only requests.
        // Never replay save/update: their result may have been lost after a side effect.
        let retry_safe = !runtime || matches!(command.as_str(), "status" | "settings" | "discover");
        for attempt in 0..=1 {
        if runtime { if self.runtime.is_none() { self.runtime=Some(self.start(true)?); } }
        else if self.worker.is_none() { self.worker=Some(self.start(false)?); }
        let slot=if runtime { &mut self.runtime } else { &mut self.worker };
        // Dan reconstruction already has a 45-second subprocess deadline.
        // Other requests have shorter, conservative transport deadlines.
        let timeout=if command=="dan_judgments"{Duration::from_secs(75)}
            else if command=="artwork"||command=="judgments"||command=="save"{Duration::from_secs(30)}
            else{Duration::from_secs(15)};
        let exchange = (|| -> Result<Value, String> {
            let worker = slot.as_mut().ok_or("Worker unavailable")?;
            let (reply,receiver)=mpsc::channel();
            worker.requests.try_send((request.clone(),reply)).map_err(|e|format!("Worker transport: {e}"))?;
            receive_response(&receiver,timeout)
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
    input: ChildStdin,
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
    Ok(DebugWorker { child, input })
}
#[cfg(not(windows))]
fn start_debug_console() -> Result<DebugWorker, String> {
    Err("The native debug console is currently supported on Windows only".into())
}

#[tauri::command]
async fn desktop_debug(state: State<'_, NativeDebugState>, enabled: bool, entries: Vec<String>) -> Result<(), String> {
    if entries.len() > 200 || entries.iter().any(|x| x.len() > 49152) {
        return Err("Diagnostic batch too large".into());
    }
    let shared = state.inner().0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut slot = shared.lock().map_err(|_| "Debug console lock poisoned".to_string())?;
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
                writeln!(worker.input, "{entry}").map_err(|e| format!("Debug console disconnected: {e}"))?;
            }
            worker.input.flush().map_err(|e| e.to_string())?;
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
fn main() {
    let app = tauri::Builder::default()
        .manage(DesktopState(Arc::new(Mutex::new(Backend::from_env()))))
        .manage(RuntimeState(Arc::new(Mutex::new(Backend::from_env()))))
        .manage(NativeDebugState::default())
        .invoke_handler(tauri::generate_handler![desktop_query,desktop_runtime,desktop_debug])
        .setup(|app|{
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
