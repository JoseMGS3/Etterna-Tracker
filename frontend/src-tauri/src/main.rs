#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde_json::{json, Value};
use std::{
    env,
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{Child, ChildStdin, ChildStdout, Command, Stdio},
    sync::{Arc, Mutex},
};
use tauri::{Manager, State};

struct Worker {
    child: Child,
    input: ChildStdin,
    output: BufReader<ChildStdout>,
}
impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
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
        Ok(Worker { child, input, output })
    }

    fn query(&mut self, command: String, args: Value, runtime: bool) -> Result<Value, String> {
        let allowed=if runtime { matches!(command.as_str(), "status" | "settings" | "discover" | "save" | "update") } else { matches!(command.as_str(), "profile" | "plays" | "score" | "judgments" | "dan_judgments" | "charts" | "history" | "artwork" | "progression" | "clears" | "contributions" | "regular_rating") };
        if !allowed || !args.is_object() {
            return Err("Unsupported desktop query".into());
        }
        let request = json!({"command": command, "args": args}).to_string();
        if request.len() > 32768 {
            return Err("Request too large".into());
        }
        if runtime { if self.runtime.is_none() { self.runtime=Some(self.start(true)?); } }
        else if self.worker.is_none() { self.worker=Some(self.start(false)?); }
        let slot=if runtime { &mut self.runtime } else { &mut self.worker };
        let exchange = (|| -> Result<Value, String> {
            let worker = slot.as_mut().ok_or("Worker unavailable")?;
            worker.input.write_all(request.as_bytes()).map_err(|e| e.to_string())?;
            worker.input.write_all(b"\n").map_err(|e| e.to_string())?;
            worker.input.flush().map_err(|e| e.to_string())?;
            let mut response = String::new();
            if worker.output.read_line(&mut response).map_err(|e| e.to_string())? == 0 {
                return Err("Python worker terminated; reload to retry".into());
            }
            serde_json::from_str(&response).map_err(|e| format!("Invalid worker response: {e}"))
        })();
        match exchange {
            Ok(response) if response["ok"] == true => Ok(response["data"].clone()),
            Ok(response) => Err(response["error"].as_str().unwrap_or("Unknown backend error").into()),
            Err(e) => {
                // Drop the failed process. Next query starts a fresh worker.
                *slot = None;
                Err(e)
            }
        }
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
        .invoke_handler(tauri::generate_handler![desktop_query,desktop_runtime])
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
            let managed = handle.state::<DesktopState>();
            if let Ok(mut state) = managed.inner().0.lock() {
                if let Ok(backend) = state.as_mut() {backend.worker = None;}
            };
            let managed = handle.state::<RuntimeState>();
            if let Ok(mut state)=managed.inner().0.lock(){if let Ok(backend)=state.as_mut(){backend.runtime=None;}};
        }
    });
}
