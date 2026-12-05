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
            database: path("ETTERNA_TRACKER_DB")?,
            worker: None,
        })
    }

    fn start(&self) -> Result<Worker, String> {
        // Executable and paths are fixed by the trusted local launcher.
        // The webview can only request three read-only operations.
        let mut cmd = Command::new(&self.python);
        cmd.current_dir(&self.repo)
            .args(["-u", "-m", "tracker.desktop_api", "serve", "--db"])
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

    fn query(&mut self, command: String, args: Value) -> Result<Value, String> {
        if !matches!(command.as_str(), "profile" | "plays" | "score" | "charts" | "history" | "artwork" | "progression" | "clears" | "contributions") || !args.is_object() {
            return Err("Unsupported desktop query".into());
        }
        let request = json!({"command": command, "args": args}).to_string();
        if request.len() > 32768 {
            return Err("Request too large".into());
        }
        if self.worker.is_none() {
            self.worker = Some(self.start()?);
        }
        let exchange = (|| -> Result<Value, String> {
            let worker = self.worker.as_mut().ok_or("Worker unavailable")?;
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
                self.worker = None;
                Err(e)
            }
        }
    }
}

struct DesktopState(Arc<Mutex<Result<Backend, String>>>);

#[tauri::command]
async fn desktop_query(state: State<'_, DesktopState>, command: String, args: Value) -> Result<Value, String> {
    let backend = state.inner().0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut guard = backend.lock().map_err(|_| "Backend lock poisoned".to_string())?;
        guard.as_mut().map_err(|e| e.clone())?.query(command, args)
    }).await.map_err(|e| e.to_string())?
}

fn main() {
    let app = tauri::Builder::default()
        .manage(DesktopState(Arc::new(Mutex::new(Backend::from_env()))))
        .invoke_handler(tauri::generate_handler![desktop_query])
        .build(tauri::generate_context!())
        .expect("error building Etterna-Tracker");
    app.run(|handle, event| {
        if let tauri::RunEvent::Exit = event {
            let managed = handle.state::<DesktopState>();
            if let Ok(mut state) = managed.inner().0.lock() {
                if let Ok(backend) = state.as_mut() {
                    backend.worker = None;
                }
            };
        }
    });
}
