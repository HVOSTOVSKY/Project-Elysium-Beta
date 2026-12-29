use std::{
    ffi::{CString, c_char, c_int, c_void},
    ptr,
    sync::mpsc::Receiver,
    time::Duration,
};

type Handle = *mut c_void;
#[repr(C)]
struct Param(c_int, Handle);
struct Mpv {
    _library: libloading::Library,
    mpv_create: unsafe extern "C" fn() -> Handle,
    mpv_initialize: unsafe extern "C" fn(h: Handle) -> c_int,
    mpv_set_option_string:
        unsafe extern "C" fn(h: Handle, n: *const c_char, v: *const c_char) -> c_int,
    mpv_command: unsafe extern "C" fn(h: Handle, args: *const *const c_char) -> c_int,
    mpv_get_property:
        unsafe extern "C" fn(h: Handle, n: *const c_char, f: c_int, v: Handle) -> c_int,
    mpv_render_context_create:
        unsafe extern "C" fn(r: *mut Handle, h: Handle, p: *mut Param) -> c_int,
    mpv_render_context_render: unsafe extern "C" fn(r: Handle, p: *mut Param) -> c_int,
    mpv_render_context_free: unsafe extern "C" fn(r: Handle),
    mpv_terminate_destroy: unsafe extern "C" fn(h: Handle),
}

impl Mpv {
    fn load() -> Result<Self, String> {
        use std::path::PathBuf;
        let mut candidates: Vec<PathBuf> = Vec::new();
        if let Some(path) = std::env::var_os("ELY_LIBMPV") {
            let path = PathBuf::from(path);
            if !path.is_absolute() {
                return Err("ELY_LIBMPV requires an absolute path".into());
            }
            candidates.push(path);
        } else if cfg!(windows) {
            let exe = std::env::current_exe().map_err(|e| e.to_string())?;
            let parent = exe.parent().ok_or("Missing application directory")?;
            candidates.extend(["libmpv-2.dll", "mpv-2.dll"].map(|name| parent.join(name)));
        } else if cfg!(target_os = "macos") {
            for prefix in ["/opt/homebrew/lib", "/usr/local/lib"] {
                candidates.push(PathBuf::from(prefix).join("libmpv.2.dylib"));
            }
        } else {
            candidates.push("libmpv.so.2".into());
        }
        let mut reason = String::new();
        for path in candidates {
            unsafe {
                let lib = match libloading::Library::new(&path) {
                    Ok(lib) => lib,
                    Err(e) => {
                        reason = e.to_string();
                        continue;
                    }
                };
                return Ok(Self {
                    mpv_create: *lib.get(b"mpv_create\0").map_err(|e| e.to_string())?,
                    mpv_initialize: *lib.get(b"mpv_initialize\0").map_err(|e| e.to_string())?,
                    mpv_set_option_string: *lib
                        .get(b"mpv_set_option_string\0")
                        .map_err(|e| e.to_string())?,
                    mpv_command: *lib.get(b"mpv_command\0").map_err(|e| e.to_string())?,
                    mpv_get_property: *lib.get(b"mpv_get_property\0").map_err(|e| e.to_string())?,
                    mpv_render_context_create: *lib
                        .get(b"mpv_render_context_create\0")
                        .map_err(|e| e.to_string())?,
                    mpv_render_context_render: *lib
                        .get(b"mpv_render_context_render\0")
                        .map_err(|e| e.to_string())?,
                    mpv_render_context_free: *lib
                        .get(b"mpv_render_context_free\0")
                        .map_err(|e| e.to_string())?,
                    mpv_terminate_destroy: *lib
                        .get(b"mpv_terminate_destroy\0")
                        .map_err(|e| e.to_string())?,
                    _library: lib,
                });
            }
        }
        Err(format!("libmpv 2 (ELY_LIBMPV) — {reason}"))
    }
}

struct Player(Handle, Handle, Mpv);
impl Drop for Player {
    fn drop(&mut self) {
        unsafe {
            if !self.1.is_null() {
                (self.2.mpv_render_context_free)(self.1);
            }
            (self.2.mpv_terminate_destroy)(self.0);
        }
    }
}
pub enum Control {
    Pause,
    Stop,
    Seek(f64),
}
fn check(status: i32) -> Result<(), String> {
    if status < 0 {
        Err(format!("Ошибка монитора mpv ({status})"))
    } else {
        Ok(())
    }
}
impl Player {
    fn command(&self, args: &[&str]) -> Result<(), String> {
        let strings = args
            .iter()
            .map(|s| CString::new(*s))
            .collect::<Result<Vec<_>, _>>()
            .map_err(|e| e.to_string())?;
        let mut raw = strings.iter().map(|s| s.as_ptr()).collect::<Vec<_>>();
        raw.push(ptr::null());
        unsafe { check((self.2.mpv_command)(self.0, raw.as_ptr())) }
    }
}
pub fn play(
    file: &str,
    start: f64,
    format: i32,
    rx: Receiver<Control>,
    mut frame: impl FnMut(f64, usize, usize, &[u8]) -> bool,
) -> Result<(), String> {
    let (w, h): (usize, usize) = match format {
        1 => (360, 640),
        2 => (360, 360),
        _ => (640, 360),
    };
    let mut pixels = vec![0u32; w * h];
    let mut size = [w as i32, h as i32];
    let mut stride = w * 4;
    unsafe {
        let api = Mpv::load()?;
        let handle = (api.mpv_create)();
        if handle.is_null() {
            return Err("Не удалось создать плеер".into());
        }
        let mut p = Player(handle, ptr::null_mut(), api);
        for (n, v) in [
            (c"vo", c"libmpv"),
            (c"config", c"no"),
            (c"keep-open", c"yes"),
            (c"audio-display", c"no"),
            (c"load-scripts", c"no"),
        ] {
            check((p.2.mpv_set_option_string)(handle, n.as_ptr(), v.as_ptr()))?;
        }
        check((p.2.mpv_initialize)(handle))?;
        let mut config = [
            Param(1, c"sw".as_ptr().cast_mut().cast()),
            Param(0, ptr::null_mut()),
        ];
        check((p.2.mpv_render_context_create)(
            &mut p.1,
            handle,
            config.as_mut_ptr(),
        ))?;
        let mut params = [
            Param(17, size.as_mut_ptr().cast()),
            Param(18, c"rgb0".as_ptr().cast_mut().cast()),
            Param(19, (&raw mut stride).cast()),
            Param(20, pixels.as_mut_ptr().cast()),
            Param(0, ptr::null_mut()),
        ];
        p.command(&[
            "loadfile",
            file,
            "replace",
            "-1",
            &format!("start={start:.6}"),
        ])?;
        let mut last = -1.;
        let mut misses = 0;
        loop {
            match rx.recv_timeout(Duration::from_millis(15)) {
                Ok(Control::Stop) | Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => {
                    return Ok(());
                }
                Ok(Control::Pause) => p.command(&["cycle", "pause"])?,
                Ok(Control::Seek(t)) => p.command(&["seek", &t.to_string(), "absolute+exact"])?,
                Err(_) => {}
            }
            let mut t = 0f64;
            if (p.2.mpv_get_property)(handle, c"time-pos".as_ptr(), 5, (&raw mut t).cast()) < 0 {
                misses += 1;
                if misses > 300 {
                    return Err("Не удалось прочитать предпросмотр".into());
                }
                continue;
            }
            misses = 0;
            let mut eof = 0i32;
            (p.2.mpv_get_property)(handle, c"eof-reached".as_ptr(), 3, (&raw mut eof).cast());
            if t != last || eof != 0 {
                check((p.2.mpv_render_context_render)(p.1, params.as_mut_ptr()))?;
                let bytes = std::slice::from_raw_parts(pixels.as_ptr().cast::<u8>(), w * h * 4);
                if !frame(t, w, h, bytes) || eof != 0 {
                    return Ok(());
                }
                last = t;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    #[test]
    #[ignore = "needs FFmpeg and libmpv 2"]
    fn decode_local_clip() {
        let output =
            std::env::temp_dir().join(format!("ely-video-test-{}.mp4", std::process::id()));
        let status = std::process::Command::new("ffmpeg")
            .args([
                "-nostdin",
                "-loglevel",
                "error",
                "-n",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=24:duration=2",
                "-c:v",
                "mpeg4",
            ])
            .arg(&output)
            .status()
            .expect("ffmpeg");
        assert!(status.success());
        let (_hold, rx) = std::sync::mpsc::channel();
        let mut decoded = false;
        let result = super::play(
            output.to_str().unwrap(),
            0.0,
            0,
            rx,
            |time, w, h, pixels| {
                assert_eq!((w, h, pixels.len()), (640, 360, 640 * 360 * 4));
                decoded =
                    time.is_finite() && pixels.chunks_exact(4).any(|c| c[0].abs_diff(c[2]) > 40);
                !decoded
            },
        );
        std::fs::remove_file(output).unwrap();
        result.unwrap();
        assert!(decoded, "expected a coloured test frame");
    }
}
