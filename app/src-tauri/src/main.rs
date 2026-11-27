// Tidewell desktop shell: starts the Python engine and relays JSON lines between it and the UI.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;
use std::thread;

use tauri::{Emitter, Manager, RunEvent, State};
use tauri_plugin_notification::NotificationExt;

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

struct EngineProcess {
    child: Mutex<Option<Child>>,
    input: Mutex<Option<ChildStdin>>,
}

/// Where the engine folder is: TIDEWELL_ENGINE_DIR, else the repository's `engine` folder next to `app`.
fn engine_folder() -> PathBuf {
    if let Ok(configured) = std::env::var("TIDEWELL_ENGINE_DIR") {
        return PathBuf::from(configured);
    }
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("engine")
}

/// The engine command: TIDEWELL_ENGINE_CMD runs as a shell line if set, otherwise `<python> -m tidewell serve`.
fn engine_command() -> Command {
    let mut command = if let Ok(line) = std::env::var("TIDEWELL_ENGINE_CMD") {
        if cfg!(target_os = "windows") {
            let mut shell = Command::new("cmd");
            shell.args(["/C", &line]);
            shell
        } else {
            let mut shell = Command::new("sh");
            shell.args(["-c", &line]);
            shell
        }
    } else {
        let default_python = if cfg!(target_os = "windows") { "python" } else { "python3" };
        let python = std::env::var("TIDEWELL_PYTHON").unwrap_or_else(|_| default_python.to_string());
        let mut direct = Command::new(python);
        direct.args(["-X", "utf8", "-m", "tidewell", "serve"]);
        direct
    };
    command
        .current_dir(engine_folder())
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(target_os = "windows")]
    command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no console window behind the app
    command
}

fn start_engine(app: &tauri::AppHandle) -> Result<(), String> {
    let mut child = engine_command()
        .spawn()
        .map_err(|error| format!("Could not start the Tidewell engine: {error}"))?;
    let stdout = child.stdout.take().ok_or("engine has no stdout")?;
    let stderr = child.stderr.take().ok_or("engine has no stderr")?;
    let input = child.stdin.take().ok_or("engine has no stdin")?;

    let events = app.clone();
    thread::spawn(move || {
        read_lines(stdout, |line| {
            let message = serde_json::from_str::<serde_json::Value>(&line)
                .unwrap_or_else(|_| serde_json::json!({"event": "log", "text": line}));
            let _ = events.emit("engine", message);
        });
        let _ = events.emit("engine", serde_json::json!({"event": "engine_stopped"}));
    });
    let errors = app.clone();
    thread::spawn(move || {
        read_lines(stderr, |line| {
            let _ = errors.emit("engine-log", line);
        });
    });

    let state: State<EngineProcess> = app.state();
    *state.input.lock().map_err(|error| error.to_string())? = Some(input);
    *state.child.lock().map_err(|error| error.to_string())? = Some(child);
    Ok(())
}

/// Reads a pipe line by line until it closes. A line that isn't valid UTF-8 (FluidSynth writes its warnings in
/// the Windows code page) is decoded with replacement characters instead of ending the loop: if a reader stopped,
/// the engine would freeze the moment that pipe's small buffer filled up.
fn read_lines(pipe: impl std::io::Read, mut handle: impl FnMut(String)) {
    let mut reader = BufReader::new(pipe);
    let mut buffer = Vec::new();
    loop {
        buffer.clear();
        match reader.read_until(b'\n', &mut buffer) {
            Ok(0) => break,
            Ok(_) => {
                let line = String::from_utf8_lossy(&buffer);
                handle(line.trim_end_matches(['\r', '\n']).to_string());
            }
            Err(error) if error.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(_) => break,
        }
    }
}

#[tauri::command]
fn engine_send(line: String, state: State<EngineProcess>) -> Result<(), String> {
    let mut guard = state.input.lock().map_err(|error| error.to_string())?;
    let input = guard.as_mut().ok_or("The engine is not running")?;
    input
        .write_all(format!("{line}\n").as_bytes())
        .and_then(|_| input.flush())
        .map_err(|error| format!("Could not reach the engine: {error}"))
}

#[tauri::command]
fn engine_restart(app: tauri::AppHandle, state: State<EngineProcess>) -> Result<(), String> {
    if let Some(mut child) = state.child.lock().map_err(|error| error.to_string())?.take() {
        let _ = child.kill();
    }
    start_engine(&app)
}

/// Shows a file or folder in the system file manager: the file highlighted in its folder, or the folder itself when
/// the file is gone (moved or deleted outside Tidewell). Errors instead of opening some other folder.
#[tauri::command]
fn reveal(path: String) -> Result<(), String> {
    let target = PathBuf::from(&path);
    let folder = if target.is_dir() { Some(target.clone()) } else { target.parent().map(PathBuf::from) };
    if !target.exists() && !folder.as_ref().is_some_and(|folder| folder.is_dir()) {
        return Err(format!("{path} isn't there any more, and neither is its folder."));
    }
    let result = if cfg!(target_os = "windows") {
        reveal_on_windows(&target, folder.as_deref())
    } else if cfg!(target_os = "macos") {
        if target.exists() { Command::new("open").arg("-R").arg(&target).spawn() } else { Command::new("open").arg(folder.unwrap_or(target.clone())).spawn() }
    } else {
        Command::new("xdg-open").arg(folder.unwrap_or(target.clone())).spawn()
    };
    result.map(|_| ()).map_err(|error| format!("Could not open {path}: {error}"))
}

/// Explorer reads `/select,"<path>"` itself: Rust's own quoting of an argument with spaces ("/select,C:\a b.wav" in
/// quotes as one piece) isn't understood, and Explorer then opens Documents instead.
#[cfg(target_os = "windows")]
fn reveal_on_windows(target: &std::path::Path, folder: Option<&std::path::Path>) -> std::io::Result<std::process::Child> {
    let windows_path = |path: &std::path::Path| path.display().to_string().replace('/', "\\");
    if target.is_file() {
        Command::new("explorer").raw_arg(format!("/select,\"{}\"", windows_path(target))).spawn()
    } else {
        Command::new("explorer").raw_arg(format!("\"{}\"", windows_path(folder.unwrap_or(target)))).spawn()
    }
}

#[cfg(not(target_os = "windows"))]
fn reveal_on_windows(_target: &std::path::Path, _folder: Option<&std::path::Path>) -> std::io::Result<std::process::Child> {
    unreachable!("only called on Windows")
}

/// A system notification (Windows, macOS, Linux), used when a track is ready while Tidewell is in the background.
#[tauri::command]
fn notify(app: tauri::AppHandle, title: String, body: String) -> Result<(), String> {
    app.notification()
        .builder()
        .title(title)
        .body(body)
        .show()
        .map_err(|error| format!("Could not show the notification: {error}"))
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_dialog::init())
        .manage(EngineProcess { child: Mutex::new(None), input: Mutex::new(None) })
        .invoke_handler(tauri::generate_handler![engine_send, engine_restart, reveal, notify])
        .setup(|app| {
            if let Err(error) = start_engine(app.handle()) {
                let _ = app.handle().emit("engine", serde_json::json!({"event": "engine_failed", "error": error}));
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Tidewell");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            let state: State<EngineProcess> = handle.state();
            if let Ok(mut guard) = state.child.lock() {
                if let Some(mut child) = guard.take() {
                    let _ = child.kill();
                }
            };
        }
    });
}
