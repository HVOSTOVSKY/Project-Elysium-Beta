
use std::ffi::{c_char, c_int, c_long, c_ulong, c_void};
use std::path::PathBuf;
use std::sync::mpsc::Sender;
use std::time::{Duration, Instant};

use super::{
    ControllerVt, FUNKNOWN, NO_INTERFACE, OK, Plugin, R, Tuid, Unknown, query, release, uid, vt,
};

const IPLUG_FRAME: Tuid = uid(0x367FAF01, 0xAFA94693, 0x8D4DA2A0, 0xED0882A3);
const IRUN_LOOP: Tuid = uid(0x18C35366, 0x97764F1A, 0x9C5B8385, 0x7A871389);
const ICOMPONENT_HANDLER: Tuid = uid(0x93A0BEA3, 0x0BD045DB, 0x8E890B0C, 0xC1E46AC6);

pub enum Edit {
    Param(u32, f64),
    Closed(Vec<u8>, Vec<u8>),
    Failed(String),
}

#[repr(C)]
struct ViewRect {
    left: i32,
    top: i32,
    right: i32,
    bottom: i32,
}

#[repr(C)]
struct ViewVt {
    unk: Unknown,
    is_platform_type_supported: unsafe extern "C" fn(*mut c_void, *const c_char) -> R,
    attached: unsafe extern "C" fn(*mut c_void, *mut c_void, *const c_char) -> R,
    removed: unsafe extern "C" fn(*mut c_void) -> R,
    on_wheel: unsafe extern "C" fn(*mut c_void, f32) -> R,
    on_key_down: unsafe extern "C" fn(*mut c_void, u16, i16, i16) -> R,
    on_key_up: unsafe extern "C" fn(*mut c_void, u16, i16, i16) -> R,
    get_size: unsafe extern "C" fn(*mut c_void, *mut ViewRect) -> R,
    on_size: unsafe extern "C" fn(*mut c_void, *mut ViewRect) -> R,
    on_focus: unsafe extern "C" fn(*mut c_void, u8) -> R,
    set_frame: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    can_resize: unsafe extern "C" fn(*mut c_void) -> R,
    check_size_constraint: unsafe extern "C" fn(*mut c_void, *mut ViewRect) -> R,
}

#[repr(C)]
struct HandlerVt {
    unk: Unknown,
    on: unsafe extern "C" fn(*mut c_void, c_int),
}

#[repr(C)]
struct TimerVt {
    unk: Unknown,
    on_timer: unsafe extern "C" fn(*mut c_void),
}


type Display = c_void;
type Window = c_ulong;

struct X {
    _lib: libloading::Library,
    open: unsafe extern "C" fn(*const c_char) -> *mut Display,
    close: unsafe extern "C" fn(*mut Display) -> c_int,
    default_screen: unsafe extern "C" fn(*mut Display) -> c_int,
    root: unsafe extern "C" fn(*mut Display, c_int) -> Window,
    create: unsafe extern "C" fn(
        *mut Display,
        Window,
        c_int,
        c_int,
        u32,
        u32,
        u32,
        c_ulong,
        c_ulong,
    ) -> Window,
    destroy: unsafe extern "C" fn(*mut Display, Window) -> c_int,
    store_name: unsafe extern "C" fn(*mut Display, Window, *const c_char) -> c_int,
    select_input: unsafe extern "C" fn(*mut Display, Window, c_long) -> c_int,
    map: unsafe extern "C" fn(*mut Display, Window) -> c_int,
    flush: unsafe extern "C" fn(*mut Display) -> c_int,
    pending: unsafe extern "C" fn(*mut Display) -> c_int,
    next: unsafe extern "C" fn(*mut Display, *mut [u8; 192]) -> c_int,
    resize: unsafe extern "C" fn(*mut Display, Window, u32, u32) -> c_int,
    intern: unsafe extern "C" fn(*mut Display, *const c_char, c_int) -> c_ulong,
    protocols: unsafe extern "C" fn(*mut Display, Window, *mut c_ulong, c_int) -> c_int,
    fd: unsafe extern "C" fn(*mut Display) -> c_int,
}

impl X {
    fn load() -> Result<X, String> {
        unsafe {
            let lib = libloading::Library::new("libX11.so.6")
                .map_err(|e| format!("нет libX11 (XWayland): {e}"))?;
            macro_rules! f {
                ($n:literal) => {
                    *lib.get($n).map_err(|e| e.to_string())?
                };
            }
            Ok(X {
                open: f!(b"XOpenDisplay\0"),
                close: f!(b"XCloseDisplay\0"),
                default_screen: f!(b"XDefaultScreen\0"),
                root: f!(b"XRootWindow\0"),
                create: f!(b"XCreateSimpleWindow\0"),
                destroy: f!(b"XDestroyWindow\0"),
                store_name: f!(b"XStoreName\0"),
                select_input: f!(b"XSelectInput\0"),
                map: f!(b"XMapWindow\0"),
                flush: f!(b"XFlush\0"),
                pending: f!(b"XPending\0"),
                next: f!(b"XNextEvent\0"),
                resize: f!(b"XResizeWindow\0"),
                intern: f!(b"XInternAtom\0"),
                protocols: f!(b"XSetWMProtocols\0"),
                fd: f!(b"XConnectionNumber\0"),
                _lib: lib,
            })
        }
    }
}


#[repr(C)]
struct Frame {
    vt: *const FrameVt,
    run_vt: *const RunVt,
    handler_vt: *const ComponentHandlerVt,
    fds: Vec<(*mut c_void, c_int)>,
    timers: Vec<(*mut c_void, Duration, Instant)>,
    resize_to: Option<(u32, u32)>,
    edits: Sender<Edit>,
}

#[repr(C)]
struct FrameVt {
    unk: Unknown,
    resize_view: unsafe extern "C" fn(*mut c_void, *mut c_void, *mut ViewRect) -> R,
}

#[repr(C)]
struct RunVt {
    unk: Unknown,
    register_event_handler: unsafe extern "C" fn(*mut c_void, *mut c_void, c_int) -> R,
    unregister_event_handler: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    register_timer: unsafe extern "C" fn(*mut c_void, *mut c_void, u64) -> R,
    unregister_timer: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
}

#[repr(C)]
struct ComponentHandlerVt {
    unk: Unknown,
    begin_edit: unsafe extern "C" fn(*mut c_void, u32) -> R,
    perform_edit: unsafe extern "C" fn(*mut c_void, u32, f64) -> R,
    end_edit: unsafe extern "C" fn(*mut c_void, u32) -> R,
    restart_component: unsafe extern "C" fn(*mut c_void, i32) -> R,
}

unsafe fn frame_of(this: *mut c_void, field: usize) -> *mut Frame {
    unsafe { (this as *mut u8).sub(field * std::mem::size_of::<*const c_void>()) as *mut Frame }
}

unsafe fn frame_qi(f: *mut Frame, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    let iid = unsafe { &*iid };
    let out: *mut c_void = if *iid == FUNKNOWN || *iid == IPLUG_FRAME {
        f.cast()
    } else if *iid == IRUN_LOOP {
        unsafe { (&mut (*f).run_vt as *mut *const RunVt).cast() }
    } else if *iid == ICOMPONENT_HANDLER {
        unsafe { (&mut (*f).handler_vt as *mut *const ComponentHandlerVt).cast() }
    } else {
        std::ptr::null_mut()
    };
    unsafe { *obj = out };
    if out.is_null() { NO_INTERFACE } else { OK }
}

unsafe extern "C" fn one(_: *mut c_void) -> u32 {
    1
}
unsafe extern "C" fn qi0(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    unsafe { frame_qi(frame_of(this, 0), iid, obj) }
}
unsafe extern "C" fn qi1(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    unsafe { frame_qi(frame_of(this, 1), iid, obj) }
}
unsafe extern "C" fn qi2(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    unsafe { frame_qi(frame_of(this, 2), iid, obj) }
}

unsafe extern "C" fn resize_view(this: *mut c_void, _: *mut c_void, r: *mut ViewRect) -> R {
    let f = unsafe { &mut *frame_of(this, 0) };
    let r = unsafe { &*r };
    f.resize_to = Some((
        (r.right - r.left).max(1) as u32,
        (r.bottom - r.top).max(1) as u32,
    ));
    OK
}
unsafe extern "C" fn reg_fd(this: *mut c_void, h: *mut c_void, fd: c_int) -> R {
    let f = unsafe { &mut *frame_of(this, 1) };
    unsafe { (vt::<Unknown>(h).add_ref)(h) };
    f.fds.push((h, fd));
    OK
}
unsafe extern "C" fn unreg_fd(this: *mut c_void, h: *mut c_void) -> R {
    let f = unsafe { &mut *frame_of(this, 1) };
    f.fds.retain(|(x, _)| {
        if *x == h {
            unsafe { release(h) };
        }
        *x != h
    });
    OK
}
unsafe extern "C" fn reg_timer(this: *mut c_void, h: *mut c_void, ms: u64) -> R {
    let f = unsafe { &mut *frame_of(this, 1) };
    unsafe { (vt::<Unknown>(h).add_ref)(h) };
    let every = Duration::from_millis(ms.max(1));
    f.timers.push((h, every, Instant::now() + every));
    OK
}
unsafe extern "C" fn unreg_timer(this: *mut c_void, h: *mut c_void) -> R {
    let f = unsafe { &mut *frame_of(this, 1) };
    f.timers.retain(|(x, _, _)| {
        if *x == h {
            unsafe { release(h) };
        }
        *x != h
    });
    OK
}
unsafe extern "C" fn h_begin(_: *mut c_void, _: u32) -> R {
    OK
}
unsafe extern "C" fn h_perform(this: *mut c_void, id: u32, v: f64) -> R {
    let f = unsafe { &*frame_of(this, 2) };
    let _ = f.edits.send(Edit::Param(id, v));
    OK
}
unsafe extern "C" fn h_end(_: *mut c_void, _: u32) -> R {
    OK
}
unsafe extern "C" fn h_restart(_: *mut c_void, _: i32) -> R {
    OK
}

static FRAME_VT: FrameVt = FrameVt {
    unk: Unknown {
        query_interface: qi0,
        add_ref: one,
        release: one,
    },
    resize_view,
};
static RUN_VT: RunVt = RunVt {
    unk: Unknown {
        query_interface: qi1,
        add_ref: one,
        release: one,
    },
    register_event_handler: reg_fd,
    unregister_event_handler: unreg_fd,
    register_timer: reg_timer,
    unregister_timer: unreg_timer,
};
static HANDLER_VT: ComponentHandlerVt = ComponentHandlerVt {
    unk: Unknown {
        query_interface: qi2,
        add_ref: one,
        release: one,
    },
    begin_edit: h_begin,
    perform_edit: h_perform,
    end_edit: h_end,
    restart_component: h_restart,
};

pub fn open_editor(
    bundle: PathBuf,
    state: (Vec<u8>, Vec<u8>),
    params: Vec<(u32, f64)>,
    title: String,
    edits: Sender<Edit>,
) {
    std::thread::Builder::new()
        .name("ely-vst3-view".into())
        .spawn(move || {
            if let Err(e) = run(bundle, state, params, &title, edits.clone()) {
                let _ = edits.send(Edit::Failed(e));
            }
        })
        .ok();
}

fn run(
    bundle: PathBuf,
    state: (Vec<u8>, Vec<u8>),
    params: Vec<(u32, f64)>,
    title: &str,
    edits: Sender<Edit>,
) -> Result<(), String> {
    let x = X::load()?;
    let mut plugin = Plugin::load(&bundle, 48_000, 512)?;
    plugin.set_state(&state.0, &state.1);
    let title = if title.trim().is_empty() {
        plugin.name.as_str()
    } else {
        title
    };
    let c = plugin.controller;
    if c.is_null() {
        return Err("у плагина нет контроллера — окна нет".into());
    }
    let cv = unsafe { vt::<ControllerVt>(c) };
    for (id, v) in &params {
        unsafe { (cv.set_param_normalized)(c, *id, *v) };
    }
    let mut frame = Box::new(Frame {
        vt: &FRAME_VT,
        run_vt: &RUN_VT,
        handler_vt: &HANDLER_VT,
        fds: Vec::new(),
        timers: Vec::new(),
        resize_to: None,
        edits: edits.clone(),
    });
    let fp: *mut Frame = &mut *frame;
    let handler =
        unsafe { (&mut (*fp).handler_vt as *mut *const ComponentHandlerVt).cast::<c_void>() };
    unsafe { (cv.set_component_handler)(c, handler) };
    let view = unsafe { (cv.create_view)(c, c"editor".as_ptr()) };
    if view.is_null() {
        return Err("плагин не дал окна".into());
    }
    let vv = unsafe { vt::<ViewVt>(view) };
    if unsafe { (vv.is_platform_type_supported)(view, c"X11EmbedWindowID".as_ptr()) } != OK {
        unsafe { release(view) };
        return Err("окно плагина не умеет X11".into());
    }
    let mut rect = ViewRect {
        left: 0,
        top: 0,
        right: 640,
        bottom: 400,
    };
    unsafe { (vv.get_size)(view, &mut rect) };
    let (w, h) = (
        (rect.right - rect.left).max(64) as u32,
        (rect.bottom - rect.top).max(48) as u32,
    );
    let dpy = unsafe { (x.open)(std::ptr::null()) };
    if dpy.is_null() {
        unsafe { release(view) };
        return Err("нет X-дисплея (XWayland)".into());
    }
    let win = unsafe {
        let screen = (x.default_screen)(dpy);
        let root = (x.root)(dpy, screen);
        let win = (x.create)(dpy, root, 80, 80, w, h, 0, 0, 0x181b2a);
        let name = std::ffi::CString::new(title).unwrap_or_default();
        (x.store_name)(dpy, win, name.as_ptr());
        (x.select_input)(dpy, win, 1 << 17); // StructureNotifyMask
        let mut del = (x.intern)(dpy, c"WM_DELETE_WINDOW".as_ptr(), 0);
        (x.protocols)(dpy, win, &mut del, 1);
        (x.map)(dpy, win);
        (x.flush)(dpy);
        win
    };
    let del = unsafe { (x.intern)(dpy, c"WM_DELETE_WINDOW".as_ptr(), 0) };
    unsafe {
        (vv.set_frame)(view, fp.cast());
        if (vv.attached)(view, win as *mut c_void, c"X11EmbedWindowID".as_ptr()) != OK {
            (vv.set_frame)(view, std::ptr::null_mut());
            release(view);
            (x.destroy)(dpy, win);
            (x.close)(dpy);
            return Err("плагин не встал в окно".into());
        }
    }
    let xfd = unsafe { (x.fd)(dpy) };
    let mut ev = [0u8; 192];
    let mut open = true;
    let deadline = std::env::var("ELY_VST_VIEW_SECS")
        .ok()
        .and_then(|v| v.parse::<f64>().ok())
        .map(|s| Instant::now() + Duration::from_secs_f64(s));
    if let Ok(shot) = std::env::var("ELY_VST_VIEW_ID") {
        let _ = std::fs::write(shot, format!("{win}"));
    }
    while open {
        if deadline.is_some_and(|d| Instant::now() > d) {
            open = false;
        }
        while unsafe { (x.pending)(dpy) } > 0 {
            unsafe { (x.next)(dpy, &mut ev) };
            let kind = i32::from_ne_bytes([ev[0], ev[1], ev[2], ev[3]]);
            match kind {
                33 => {
                    let atom = u64::from_ne_bytes(ev[56..64].try_into().unwrap_or([0; 8]));
                    if atom == del {
                        open = false;
                    }
                }
                22 => {
                    let w = i32::from_ne_bytes(ev[56..60].try_into().unwrap_or([0; 4]));
                    let h = i32::from_ne_bytes(ev[60..64].try_into().unwrap_or([0; 4]));
                    let mut r = ViewRect {
                        left: 0,
                        top: 0,
                        right: w,
                        bottom: h,
                    };
                    if unsafe { (vv.can_resize)(view) } == OK {
                        unsafe { (vv.on_size)(view, &mut r) };
                    }
                }
                _ => {}
            }
        }
        if let Some((w, h)) = unsafe { (*fp).resize_to.take() } {
            unsafe {
                (x.resize)(dpy, win, w, h);
                let mut r = ViewRect {
                    left: 0,
                    top: 0,
                    right: w as i32,
                    bottom: h as i32,
                };
                (vv.on_size)(view, &mut r);
                (x.flush)(dpy);
            }
        }
        let now = Instant::now();
        let wait = unsafe {
            (*fp)
                .timers
                .iter()
                .map(|t| t.2.saturating_duration_since(now))
                .min()
        }
        .unwrap_or(Duration::from_millis(16))
        .min(Duration::from_millis(16));
        let mut pfd: Vec<libc_pollfd> = std::iter::once(libc_pollfd {
            fd: xfd,
            events: 1,
            revents: 0,
        })
        .chain(unsafe { (*fp).fds.iter() }.map(|(_, fd)| libc_pollfd {
            fd: *fd,
            events: 1,
            revents: 0,
        }))
        .collect();
        unsafe {
            poll(
                pfd.as_mut_ptr(),
                pfd.len() as u64,
                wait.as_millis() as c_int,
            )
        };
        let ready: Vec<(*mut c_void, c_int)> = unsafe { (*fp).fds.clone() }
            .into_iter()
            .filter(|(_, fd)| pfd.iter().any(|p| p.fd == *fd && p.revents != 0))
            .collect();
        for (h, fd) in ready {
            unsafe { (vt::<HandlerVt>(h).on)(h, fd) };
        }
        let now = Instant::now();
        let due: Vec<*mut c_void> = unsafe { (*fp).timers.iter_mut() }
            .filter(|t| t.2 <= now)
            .map(|t| {
                t.2 = now + t.1;
                t.0
            })
            .collect();
        for h in due {
            unsafe { (vt::<TimerVt>(h).on_timer)(h) };
        }
        unsafe { (x.flush)(dpy) };
    }
    unsafe {
        (vv.removed)(view);
        (vv.set_frame)(view, std::ptr::null_mut());
        release(view);
        (cv.set_component_handler)(c, std::ptr::null_mut());
    }
    let (a, b) = plugin.state();
    let _ = edits.send(Edit::Closed(a, b));
    drop(plugin);
    unsafe {
        for (h, _) in (*fp).fds.drain(..) {
            release(h);
        }
        for (h, _, _) in (*fp).timers.drain(..) {
            release(h);
        }
        (x.destroy)(dpy, win);
        (x.close)(dpy);
    }
    let _ = query; // Shared module helper is unused here.
    Ok(())
}

#[cfg(test)]
mod tests {
    #[test]
    #[ignore = "VST3 GUI via X11 with a window timeout set by ELY_VST_VIEW_SECS"]
    fn vst3_view_live() {
        let rel =
            std::env::var("ELY_VST_VIEW_PLUGIN").unwrap_or_else(|_| "Dexed/Dexed.vst3".into());
        let path = crate::daw::model::music_root().join("vst").join(rel);
        let (tx, rx) = std::sync::mpsc::channel();
        super::open_editor(
            path,
            (Vec::new(), Vec::new()),
            Vec::new(),
            "Dexed · проверка".into(),
            tx,
        );
        loop {
            match rx
                .recv_timeout(std::time::Duration::from_secs(30))
                .expect("окно молчит")
            {
                super::Edit::Closed(a, _) => {
                    eprintln!("окно закрыто, состояние {} байт", a.len());
                    assert!(!a.is_empty());
                    break;
                }
                super::Edit::Failed(e) => panic!("{e}"),
                super::Edit::Param(id, v) => eprintln!("ручка {id} = {v}"),
            }
        }
    }
}

#[repr(C)]
struct libc_pollfd {
    fd: c_int,
    events: i16,
    revents: i16,
}

unsafe extern "C" {
    fn poll(fds: *mut libc_pollfd, n: u64, timeout: c_int) -> c_int;
}
