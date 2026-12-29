use std::collections::HashMap;
use std::ffi::{CStr, c_char, c_void};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};

type Tuid = [u8; 16];
type R = i32;

const OK: R = 0;
const FALSE: R = 1;
const NO_INTERFACE: R = if cfg!(windows) {
    0x80004002u32 as R
} else {
    -1
};

const fn uid(a: u32, b: u32, c: u32, d: u32) -> Tuid {
    let (a, b, c, d) = (
        a.to_be_bytes(),
        b.to_be_bytes(),
        c.to_be_bytes(),
        d.to_be_bytes(),
    );
    if cfg!(windows) {
        return [
            a[3], a[2], a[1], a[0], b[1], b[0], b[3], b[2], c[0], c[1], c[2], c[3], d[0], d[1],
            d[2], d[3],
        ];
    }
    [
        a[0], a[1], a[2], a[3], b[0], b[1], b[2], b[3], c[0], c[1], c[2], c[3], d[0], d[1], d[2],
        d[3],
    ]
}

const FUNKNOWN: Tuid = uid(0x00000000, 0x00000000, 0xC0000000, 0x00000046);
const ICOMPONENT: Tuid = uid(0xE831FF31, 0xF2D54301, 0x928EBBEE, 0x25697802);
const IAUDIO_PROCESSOR: Tuid = uid(0x42043F99, 0xB7DA453C, 0xA569E79D, 0x9AAEC33D);
const IEDIT_CONTROLLER: Tuid = uid(0xDCD7BBE3, 0x7742448D, 0xA874AACC, 0x979C759E);
const IHOST_APPLICATION: Tuid = uid(0x58E595CC, 0xDB2D4969, 0x8B6AAF8C, 0x36A664E5);
const IEVENT_LIST: Tuid = uid(0x3A2C4214, 0x346349FE, 0xB2C4F397, 0xB9695A44);
const IPARAMETER_CHANGES: Tuid = uid(0xA4779663, 0x0BB64A56, 0xB44384A8, 0x466FEB9D);
const IPARAM_VALUE_QUEUE: Tuid = uid(0x01263A18, 0xED074F6F, 0x98C9D356, 0x4686F9BA);
const IBSTREAM: Tuid = uid(0xC3BF6EA2, 0x30994752, 0x9B6BF990, 0x1EE33E9B);
const IMESSAGE: Tuid = uid(0x936F033B, 0xC6C047DB, 0xBB0882F8, 0x13C1E613);
const IATTRIBUTE_LIST: Tuid = uid(0x1E5F0AEB, 0xCC7F4533, 0xA2544011, 0x38AD5EE4);
const ICONNECTION_POINT: Tuid = uid(0x70A4156F, 0x6E6E4026, 0x989148BF, 0xAA60D8D1);

const AUDIO: i32 = 0;
const EVENT: i32 = 1;
const INPUT: i32 = 0;
const OUTPUT: i32 = 1;
const STEREO: u64 = 0b11;

#[repr(C)]
struct Unknown {
    query_interface: unsafe extern "C" fn(*mut c_void, *const Tuid, *mut *mut c_void) -> R,
    add_ref: unsafe extern "C" fn(*mut c_void) -> u32,
    release: unsafe extern "C" fn(*mut c_void) -> u32,
}

#[repr(C)]
struct FactoryVt {
    unk: Unknown,
    get_factory_info: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    count_classes: unsafe extern "C" fn(*mut c_void) -> i32,
    get_class_info: unsafe extern "C" fn(*mut c_void, i32, *mut ClassInfo) -> R,
    create_instance:
        unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char, *mut *mut c_void) -> R,
}

#[repr(C)]
struct ClassInfo {
    cid: Tuid,
    cardinality: i32,
    category: [c_char; 32],
    name: [c_char; 64],
}

#[repr(C)]
struct ComponentVt {
    unk: Unknown,
    initialize: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    terminate: unsafe extern "C" fn(*mut c_void) -> R,
    get_controller_class_id: unsafe extern "C" fn(*mut c_void, *mut Tuid) -> R,
    set_io_mode: unsafe extern "C" fn(*mut c_void, i32) -> R,
    get_bus_count: unsafe extern "C" fn(*mut c_void, i32, i32) -> i32,
    get_bus_info: unsafe extern "C" fn(*mut c_void, i32, i32, i32, *mut BusInfo) -> R,
    get_routing_info: unsafe extern "C" fn(*mut c_void, *mut c_void, *mut c_void) -> R,
    activate_bus: unsafe extern "C" fn(*mut c_void, i32, i32, i32, u8) -> R,
    set_active: unsafe extern "C" fn(*mut c_void, u8) -> R,
    set_state: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    get_state: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
}

#[repr(C)]
struct BusInfo {
    media_type: i32,
    direction: i32,
    channel_count: i32,
    name: [u16; 128],
    bus_type: i32,
    flags: u32,
}

#[repr(C)]
struct ProcessorVt {
    unk: Unknown,
    set_bus_arrangements: unsafe extern "C" fn(*mut c_void, *mut u64, i32, *mut u64, i32) -> R,
    get_bus_arrangement: unsafe extern "C" fn(*mut c_void, i32, i32, *mut u64) -> R,
    can_process_sample_size: unsafe extern "C" fn(*mut c_void, i32) -> R,
    get_latency_samples: unsafe extern "C" fn(*mut c_void) -> u32,
    setup_processing: unsafe extern "C" fn(*mut c_void, *mut ProcessSetup) -> R,
    set_processing: unsafe extern "C" fn(*mut c_void, u8) -> R,
    process: unsafe extern "C" fn(*mut c_void, *mut ProcessData) -> R,
    get_tail_samples: unsafe extern "C" fn(*mut c_void) -> u32,
}

#[repr(C)]
struct ControllerVt {
    unk: Unknown,
    initialize: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    terminate: unsafe extern "C" fn(*mut c_void) -> R,
    set_component_state: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    set_state: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    get_state: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    get_parameter_count: unsafe extern "C" fn(*mut c_void) -> i32,
    get_parameter_info: unsafe extern "C" fn(*mut c_void, i32, *mut ParameterInfo) -> R,
    get_param_string_by_value: unsafe extern "C" fn(*mut c_void, u32, f64, *mut u16) -> R,
    get_param_value_by_string: unsafe extern "C" fn(*mut c_void, u32, *mut u16, *mut f64) -> R,
    normalized_param_to_plain: unsafe extern "C" fn(*mut c_void, u32, f64) -> f64,
    plain_param_to_normalized: unsafe extern "C" fn(*mut c_void, u32, f64) -> f64,
    get_param_normalized: unsafe extern "C" fn(*mut c_void, u32) -> f64,
    set_param_normalized: unsafe extern "C" fn(*mut c_void, u32, f64) -> R,
    set_component_handler: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    create_view: unsafe extern "C" fn(*mut c_void, *const c_char) -> *mut c_void,
}

#[repr(C)]
pub struct ParameterInfo {
    pub id: u32,
    pub title: [u16; 128],
    pub short_title: [u16; 128],
    pub units: [u16; 128],
    pub step_count: i32,
    pub default_normalized: f64,
    pub unit_id: i32,
    pub flags: i32,
}

#[repr(C)]
struct ProcessSetup {
    process_mode: i32,
    sample_size: i32,
    max_block: i32,
    sample_rate: f64,
}

#[repr(C)]
struct AudioBusBuffers {
    num_channels: i32,
    silence_flags: u64,
    buffers: *mut *mut f32,
}

#[repr(C)]
struct ProcessData {
    process_mode: i32,
    sample_size: i32,
    num_samples: i32,
    num_inputs: i32,
    num_outputs: i32,
    inputs: *mut AudioBusBuffers,
    outputs: *mut AudioBusBuffers,
    input_params: *mut c_void,
    output_params: *mut c_void,
    input_events: *mut c_void,
    output_events: *mut c_void,
    context: *mut c_void,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Event {
    bus_index: i32,
    sample_offset: i32,
    ppq: f64,
    flags: u16,
    kind: u16,
    body: [u64; 3],
}

#[repr(C)]
#[derive(Clone, Copy)]
struct NoteOn {
    channel: i16,
    pitch: i16,
    tuning: f32,
    velocity: f32,
    length: i32,
    note_id: i32,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct NoteOff {
    channel: i16,
    pitch: i16,
    velocity: f32,
    note_id: i32,
    tuning: f32,
}

impl Event {
    fn note(offset: i32, on: bool, key: u8, vel: f32) -> Event {
        let mut e = Event {
            bus_index: 0,
            sample_offset: offset,
            ppq: 0.0,
            flags: 1,
            kind: if on { 0 } else { 1 },
            body: [0; 3],
        };
        unsafe {
            let at = e.body.as_mut_ptr().cast::<u8>();
            if on {
                at.cast::<NoteOn>().write_unaligned(NoteOn {
                    channel: 0,
                    pitch: key as i16,
                    tuning: 0.0,
                    velocity: vel,
                    length: 0,
                    note_id: -1,
                });
            } else {
                at.cast::<NoteOff>().write_unaligned(NoteOff {
                    channel: 0,
                    pitch: key as i16,
                    velocity: vel,
                    note_id: -1,
                    tuning: 0.0,
                });
            }
        }
        e
    }
}

unsafe fn vt<'a, T>(obj: *mut c_void) -> &'a T {
    unsafe { &**(obj as *mut *const T) }
}

unsafe fn release(obj: *mut c_void) {
    if !obj.is_null() {
        unsafe { (vt::<Unknown>(obj).release)(obj) };
    }
}

unsafe fn query(obj: *mut c_void, iid: &Tuid) -> *mut c_void {
    let mut out = std::ptr::null_mut();
    if obj.is_null() {
        return out;
    }
    if unsafe { (vt::<Unknown>(obj).query_interface)(obj, iid, &mut out) } != OK {
        return std::ptr::null_mut();
    }
    out
}

unsafe extern "C" fn static_ref(_: *mut c_void) -> u32 {
    1
}

#[repr(C)]
struct HostApp {
    vt: *const HostAppVt,
}

#[repr(C)]
struct HostAppVt {
    unk: Unknown,
    get_name: unsafe extern "C" fn(*mut c_void, *mut u16) -> R,
    create_instance: unsafe extern "C" fn(*mut c_void, *mut Tuid, *mut Tuid, *mut *mut c_void) -> R,
}

unsafe extern "C" fn host_qi(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    let iid = unsafe { &*iid };
    if *iid == FUNKNOWN || *iid == IHOST_APPLICATION {
        unsafe { *obj = this };
        return OK;
    }
    unsafe { *obj = std::ptr::null_mut() };
    NO_INTERFACE
}

unsafe extern "C" fn host_name(_: *mut c_void, name: *mut u16) -> R {
    for (i, c) in "Elysium Euterpe"
        .encode_utf16()
        .chain(std::iter::once(0))
        .enumerate()
    {
        unsafe { *name.add(i) = c };
    }
    OK
}

unsafe extern "C" fn host_create(
    _: *mut c_void,
    cid: *mut Tuid,
    iid: *mut Tuid,
    obj: *mut *mut c_void,
) -> R {
    let want =
        unsafe { (!cid.is_null() && *cid == IMESSAGE) || (!iid.is_null() && *iid == IMESSAGE) };
    if want {
        unsafe { *obj = Message::new().cast() };
        return OK;
    }
    unsafe { *obj = std::ptr::null_mut() };
    FALSE
}

#[derive(Clone)]
enum Attr {
    Int(i64),
    Float(f64),
    Text(Vec<u16>),
    Bin(Vec<u8>),
}

#[repr(C)]
struct Message {
    vt: *const MessageVt,
    attrs: Attrs,
    refs: std::sync::atomic::AtomicU32,
    id: std::ffi::CString,
}

#[repr(C)]
struct Attrs {
    vt: *const AttrsVt,
    map: HashMap<String, Attr>,
}

#[repr(C)]
struct MessageVt {
    unk: Unknown,
    get_message_id: unsafe extern "C" fn(*mut c_void) -> *const c_char,
    set_message_id: unsafe extern "C" fn(*mut c_void, *const c_char),
    get_attributes: unsafe extern "C" fn(*mut c_void) -> *mut c_void,
}

#[repr(C)]
struct AttrsVt {
    unk: Unknown,
    set_int: unsafe extern "C" fn(*mut c_void, *const c_char, i64) -> R,
    get_int: unsafe extern "C" fn(*mut c_void, *const c_char, *mut i64) -> R,
    set_float: unsafe extern "C" fn(*mut c_void, *const c_char, f64) -> R,
    get_float: unsafe extern "C" fn(*mut c_void, *const c_char, *mut f64) -> R,
    set_string: unsafe extern "C" fn(*mut c_void, *const c_char, *const u16) -> R,
    get_string: unsafe extern "C" fn(*mut c_void, *const c_char, *mut u16, u32) -> R,
    set_binary: unsafe extern "C" fn(*mut c_void, *const c_char, *const c_void, u32) -> R,
    get_binary: unsafe extern "C" fn(*mut c_void, *const c_char, *mut *const c_void, *mut u32) -> R,
}

impl Message {
    fn new() -> *mut Message {
        Box::into_raw(Box::new(Message {
            vt: &MESSAGE_VT,
            attrs: Attrs {
                vt: &ATTRS_VT,
                map: HashMap::new(),
            },
            refs: std::sync::atomic::AtomicU32::new(1),
            id: std::ffi::CString::default(),
        }))
    }
}

unsafe extern "C" fn msg_qi(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    let iid = unsafe { &*iid };
    if *iid == FUNKNOWN || *iid == IMESSAGE {
        unsafe {
            msg_ref(this);
            *obj = this;
        }
        return OK;
    }
    unsafe { *obj = std::ptr::null_mut() };
    NO_INTERFACE
}
unsafe extern "C" fn msg_ref(this: *mut c_void) -> u32 {
    unsafe {
        (*(this as *mut Message))
            .refs
            .fetch_add(1, std::sync::atomic::Ordering::AcqRel)
            + 1
    }
}
unsafe extern "C" fn msg_release(this: *mut c_void) -> u32 {
    let left = unsafe {
        (*(this as *mut Message))
            .refs
            .fetch_sub(1, std::sync::atomic::Ordering::AcqRel)
    } - 1;
    if left == 0 {
        drop(unsafe { Box::from_raw(this as *mut Message) });
    }
    left
}
unsafe extern "C" fn msg_get_id(this: *mut c_void) -> *const c_char {
    unsafe { (*(this as *mut Message)).id.as_ptr() }
}
unsafe extern "C" fn msg_set_id(this: *mut c_void, id: *const c_char) {
    if !id.is_null() {
        unsafe { (*(this as *mut Message)).id = CStr::from_ptr(id).to_owned() };
    }
}
unsafe extern "C" fn msg_attrs(this: *mut c_void) -> *mut c_void {
    unsafe { (&mut (*(this as *mut Message)).attrs as *mut Attrs).cast() }
}

static MESSAGE_VT: MessageVt = MessageVt {
    unk: Unknown {
        query_interface: msg_qi,
        add_ref: msg_ref,
        release: msg_release,
    },
    get_message_id: msg_get_id,
    set_message_id: msg_set_id,
    get_attributes: msg_attrs,
};

unsafe fn attrs<'a>(this: *mut c_void) -> &'a mut HashMap<String, Attr> {
    unsafe { &mut (*(this as *mut Attrs)).map }
}
unsafe fn key(id: *const c_char) -> String {
    if id.is_null() {
        String::new()
    } else {
        unsafe { CStr::from_ptr(id) }.to_string_lossy().to_string()
    }
}
unsafe extern "C" fn at_qi(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    let iid = unsafe { &*iid };
    unsafe {
        *obj = if *iid == FUNKNOWN || *iid == IATTRIBUTE_LIST {
            this
        } else {
            std::ptr::null_mut()
        }
    };
    if unsafe { (*obj).is_null() } {
        NO_INTERFACE
    } else {
        OK
    }
}
unsafe extern "C" fn at_set_int(this: *mut c_void, id: *const c_char, v: i64) -> R {
    unsafe { attrs(this).insert(key(id), Attr::Int(v)) };
    OK
}
unsafe extern "C" fn at_get_int(this: *mut c_void, id: *const c_char, v: *mut i64) -> R {
    match unsafe { attrs(this).get(&key(id)) } {
        Some(Attr::Int(x)) => {
            unsafe { *v = *x };
            OK
        }
        _ => FALSE,
    }
}
unsafe extern "C" fn at_set_float(this: *mut c_void, id: *const c_char, v: f64) -> R {
    unsafe { attrs(this).insert(key(id), Attr::Float(v)) };
    OK
}
unsafe extern "C" fn at_get_float(this: *mut c_void, id: *const c_char, v: *mut f64) -> R {
    match unsafe { attrs(this).get(&key(id)) } {
        Some(Attr::Float(x)) => {
            unsafe { *v = *x };
            OK
        }
        _ => FALSE,
    }
}
unsafe extern "C" fn at_set_string(this: *mut c_void, id: *const c_char, v: *const u16) -> R {
    let mut text = Vec::new();
    let mut i = 0;
    while !v.is_null() && unsafe { *v.add(i) } != 0 && i < 1 << 20 {
        text.push(unsafe { *v.add(i) });
        i += 1;
    }
    unsafe { attrs(this).insert(key(id), Attr::Text(text)) };
    OK
}
unsafe extern "C" fn at_get_string(
    this: *mut c_void,
    id: *const c_char,
    out: *mut u16,
    bytes: u32,
) -> R {
    match unsafe { attrs(this).get(&key(id)) } {
        Some(Attr::Text(t)) if bytes >= 2 => {
            let room = (bytes as usize / 2).saturating_sub(1);
            let n = t.len().min(room);
            unsafe {
                std::ptr::copy_nonoverlapping(t.as_ptr(), out, n);
                *out.add(n) = 0;
            }
            OK
        }
        _ => FALSE,
    }
}
unsafe extern "C" fn at_set_binary(
    this: *mut c_void,
    id: *const c_char,
    data: *const c_void,
    bytes: u32,
) -> R {
    let v = if data.is_null() {
        Vec::new()
    } else {
        unsafe { std::slice::from_raw_parts(data.cast::<u8>(), bytes as usize) }.to_vec()
    };
    unsafe { attrs(this).insert(key(id), Attr::Bin(v)) };
    OK
}
unsafe extern "C" fn at_get_binary(
    this: *mut c_void,
    id: *const c_char,
    data: *mut *const c_void,
    bytes: *mut u32,
) -> R {
    match unsafe { attrs(this).get(&key(id)) } {
        Some(Attr::Bin(b)) => {
            unsafe {
                *data = b.as_ptr().cast();
                *bytes = b.len() as u32;
            }
            OK
        }
        _ => FALSE,
    }
}

static ATTRS_VT: AttrsVt = AttrsVt {
    unk: Unknown {
        query_interface: at_qi,
        add_ref: static_ref,
        release: static_ref,
    },
    set_int: at_set_int,
    get_int: at_get_int,
    set_float: at_set_float,
    get_float: at_get_float,
    set_string: at_set_string,
    get_string: at_get_string,
    set_binary: at_set_binary,
    get_binary: at_get_binary,
};

#[repr(C)]
struct ConnVt {
    unk: Unknown,
    connect: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    disconnect: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
    notify: unsafe extern "C" fn(*mut c_void, *mut c_void) -> R,
}

static HOST_VT: HostAppVt = HostAppVt {
    unk: Unknown {
        query_interface: host_qi,
        add_ref: static_ref,
        release: static_ref,
    },
    get_name: host_name,
    create_instance: host_create,
};

struct HostPtr(*mut HostApp);
unsafe impl Send for HostPtr {}
unsafe impl Sync for HostPtr {}

fn host() -> *mut c_void {
    static H: OnceLock<HostPtr> = OnceLock::new();
    H.get_or_init(|| HostPtr(Box::into_raw(Box::new(HostApp { vt: &HOST_VT }))))
        .0
        .cast()
}

#[repr(C)]
struct EventList {
    vt: *const EventListVt,
    events: Vec<Event>,
}

#[repr(C)]
struct EventListVt {
    unk: Unknown,
    get_event_count: unsafe extern "C" fn(*mut c_void) -> i32,
    get_event: unsafe extern "C" fn(*mut c_void, i32, *mut Event) -> R,
    add_event: unsafe extern "C" fn(*mut c_void, *mut Event) -> R,
}

unsafe extern "C" fn ev_qi(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    let iid = unsafe { &*iid };
    unsafe {
        *obj = if *iid == FUNKNOWN || *iid == IEVENT_LIST {
            this
        } else {
            std::ptr::null_mut()
        }
    };
    if unsafe { (*obj).is_null() } {
        NO_INTERFACE
    } else {
        OK
    }
}

unsafe extern "C" fn ev_count(this: *mut c_void) -> i32 {
    unsafe { (*(this as *mut EventList)).events.len() as i32 }
}

unsafe extern "C" fn ev_get(this: *mut c_void, i: i32, e: *mut Event) -> R {
    let list = unsafe { &*(this as *mut EventList) };
    match list.events.get(i as usize) {
        Some(x) => {
            unsafe { *e = *x };
            OK
        }
        None => FALSE,
    }
}

unsafe extern "C" fn ev_add(this: *mut c_void, e: *mut Event) -> R {
    let list = unsafe { &mut *(this as *mut EventList) };
    if list.events.len() < list.events.capacity() {
        list.events.push(unsafe { *e });
        OK
    } else {
        FALSE
    }
}

static EVENTS_VT: EventListVt = EventListVt {
    unk: Unknown {
        query_interface: ev_qi,
        add_ref: static_ref,
        release: static_ref,
    },
    get_event_count: ev_count,
    get_event: ev_get,
    add_event: ev_add,
};

#[repr(C)]
struct Queue {
    vt: *const QueueVt,
    id: u32,
    points: Vec<(i32, f64)>,
}

#[repr(C)]
struct QueueVt {
    unk: Unknown,
    get_parameter_id: unsafe extern "C" fn(*mut c_void) -> u32,
    get_point_count: unsafe extern "C" fn(*mut c_void) -> i32,
    get_point: unsafe extern "C" fn(*mut c_void, i32, *mut i32, *mut f64) -> R,
    add_point: unsafe extern "C" fn(*mut c_void, i32, f64, *mut i32) -> R,
}

unsafe extern "C" fn q_qi(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    let iid = unsafe { &*iid };
    unsafe {
        *obj = if *iid == FUNKNOWN || *iid == IPARAM_VALUE_QUEUE {
            this
        } else {
            std::ptr::null_mut()
        }
    };
    if unsafe { (*obj).is_null() } {
        NO_INTERFACE
    } else {
        OK
    }
}
unsafe extern "C" fn q_id(this: *mut c_void) -> u32 {
    unsafe { (*(this as *mut Queue)).id }
}
unsafe extern "C" fn q_count(this: *mut c_void) -> i32 {
    unsafe { (*(this as *mut Queue)).points.len() as i32 }
}
unsafe extern "C" fn q_get(this: *mut c_void, i: i32, at: *mut i32, v: *mut f64) -> R {
    let queue = unsafe { &*this.cast::<Queue>() };
    match queue.points.get(i as usize) {
        Some(&(o, x)) => {
            unsafe {
                *at = o;
                *v = x;
            }
            OK
        }
        None => FALSE,
    }
}
unsafe extern "C" fn q_add(_: *mut c_void, _: i32, _: f64, _: *mut i32) -> R {
    FALSE
}

static QUEUE_VT: QueueVt = QueueVt {
    unk: Unknown {
        query_interface: q_qi,
        add_ref: static_ref,
        release: static_ref,
    },
    get_parameter_id: q_id,
    get_point_count: q_count,
    get_point: q_get,
    add_point: q_add,
};

#[repr(C)]
struct Changes {
    vt: *const ChangesVt,
    queues: Vec<std::pin::Pin<Box<Queue>>>,
    used: usize,
}

#[repr(C)]
struct ChangesVt {
    unk: Unknown,
    get_parameter_count: unsafe extern "C" fn(*mut c_void) -> i32,
    get_parameter_data: unsafe extern "C" fn(*mut c_void, i32) -> *mut c_void,
    add_parameter_data: unsafe extern "C" fn(*mut c_void, *const u32, *mut i32) -> *mut c_void,
}

unsafe extern "C" fn ch_qi(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    let iid = unsafe { &*iid };
    unsafe {
        *obj = if *iid == FUNKNOWN || *iid == IPARAMETER_CHANGES {
            this
        } else {
            std::ptr::null_mut()
        }
    };
    if unsafe { (*obj).is_null() } {
        NO_INTERFACE
    } else {
        OK
    }
}
unsafe extern "C" fn ch_count(this: *mut c_void) -> i32 {
    unsafe { (*(this as *mut Changes)).used as i32 }
}
unsafe extern "C" fn ch_get(this: *mut c_void, i: i32) -> *mut c_void {
    let c = unsafe { &mut *(this as *mut Changes) };
    if (i as usize) < c.used {
        (&mut *c.queues[i as usize] as *mut Queue).cast()
    } else {
        std::ptr::null_mut()
    }
}
unsafe extern "C" fn ch_add(_: *mut c_void, _: *const u32, _: *mut i32) -> *mut c_void {
    std::ptr::null_mut()
}

static CHANGES_VT: ChangesVt = ChangesVt {
    unk: Unknown {
        query_interface: ch_qi,
        add_ref: static_ref,
        release: static_ref,
    },
    get_parameter_count: ch_count,
    get_parameter_data: ch_get,
    add_parameter_data: ch_add,
};

#[repr(C)]
struct Stream {
    vt: *const StreamVt,
    data: Vec<u8>,
    pos: usize,
}

#[repr(C)]
struct StreamVt {
    unk: Unknown,
    read: unsafe extern "C" fn(*mut c_void, *mut c_void, i32, *mut i32) -> R,
    write: unsafe extern "C" fn(*mut c_void, *mut c_void, i32, *mut i32) -> R,
    seek: unsafe extern "C" fn(*mut c_void, i64, i32, *mut i64) -> R,
    tell: unsafe extern "C" fn(*mut c_void, *mut i64) -> R,
}

unsafe extern "C" fn st_qi(this: *mut c_void, iid: *const Tuid, obj: *mut *mut c_void) -> R {
    let iid = unsafe { &*iid };
    unsafe {
        *obj = if *iid == FUNKNOWN || *iid == IBSTREAM {
            this
        } else {
            std::ptr::null_mut()
        }
    };
    if unsafe { (*obj).is_null() } {
        NO_INTERFACE
    } else {
        OK
    }
}
unsafe extern "C" fn st_read(this: *mut c_void, buf: *mut c_void, n: i32, got: *mut i32) -> R {
    let s = unsafe { &mut *(this as *mut Stream) };
    let k = (n.max(0) as usize).min(s.data.len().saturating_sub(s.pos));
    unsafe { std::ptr::copy_nonoverlapping(s.data.as_ptr().add(s.pos), buf.cast::<u8>(), k) };
    s.pos += k;
    if !got.is_null() {
        unsafe { *got = k as i32 };
    }
    OK
}
unsafe extern "C" fn st_write(this: *mut c_void, buf: *mut c_void, n: i32, put: *mut i32) -> R {
    let s = unsafe { &mut *(this as *mut Stream) };
    let n = n.max(0) as usize;
    let src = unsafe { std::slice::from_raw_parts(buf.cast::<u8>(), n) };
    let end = s.pos + n;
    if s.data.len() < end {
        s.data.resize(end, 0);
    }
    s.data[s.pos..end].copy_from_slice(src);
    s.pos = end;
    if !put.is_null() {
        unsafe { *put = n as i32 };
    }
    OK
}
unsafe extern "C" fn st_seek(this: *mut c_void, pos: i64, mode: i32, out: *mut i64) -> R {
    let s = unsafe { &mut *(this as *mut Stream) };
    let base = match mode {
        1 => s.pos as i64,
        2 => s.data.len() as i64,
        _ => 0,
    };
    s.pos = (base + pos).clamp(0, s.data.len() as i64) as usize;
    if !out.is_null() {
        unsafe { *out = s.pos as i64 };
    }
    OK
}
unsafe extern "C" fn st_tell(this: *mut c_void, out: *mut i64) -> R {
    unsafe { *out = (*(this as *mut Stream)).pos as i64 };
    OK
}

static STREAM_VT: StreamVt = StreamVt {
    unk: Unknown {
        query_interface: st_qi,
        add_ref: static_ref,
        release: static_ref,
    },
    read: st_read,
    write: st_write,
    seek: st_seek,
    tell: st_tell,
};

struct Module {
    _library: libloading::Library,
    #[cfg(target_os = "macos")]
    _bundle: core_foundation::bundle::CFBundle,
    factory: *mut c_void,
}
unsafe impl Send for Module {}

pub fn binary_of(bundle: &Path) -> Option<PathBuf> {
    if bundle.is_file() {
        return Some(bundle.to_path_buf());
    }
    bundle_binary(bundle, std::env::consts::OS, std::env::consts::ARCH)
}

fn bundle_binary(bundle: &Path, os: &str, arch: &str) -> Option<PathBuf> {
    let contents = bundle.join("Contents");
    let stem = bundle.file_stem()?.to_str()?;
    let (dir, ext) = match os {
        "macos" => {
            let binary = contents.join("MacOS").join(stem);
            return binary.is_file().then_some(binary);
        }
        "windows" => {
            let arch = match arch {
                "aarch64" => "arm64",
                "x86" => "x86",
                other => other,
            };
            (contents.join(format!("{arch}-win")), "vst3")
        }
        "linux" => (contents.join(format!("{arch}-linux")), "so"),
        _ => return None,
    };
    let want = dir.join(format!("{stem}.{ext}"));
    if want.is_file() {
        return Some(want);
    }
    let mut candidates = std::fs::read_dir(&dir)
        .ok()?
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.is_file() && p.extension().is_some_and(|x| x.eq_ignore_ascii_case(ext)));
    let only = candidates.next()?;
    candidates.next().is_none().then_some(only)
}

fn factory(bundle: &Path) -> Result<*mut c_void, String> {
    static MODULES: OnceLock<Mutex<HashMap<PathBuf, Module>>> = OnceLock::new();
    let so = binary_of(bundle)
        .ok_or_else(|| format!("в {} нет модуля VST3 для этой платформы", bundle.display()))?;
    let mut map = MODULES
        .get_or_init(Default::default)
        .lock()
        .map_err(|_| "реестр модулей занят".to_string())?;
    if let Some(m) = map.get(&so) {
        return Ok(m.factory);
    }
    unsafe {
        #[cfg(target_os = "linux")]
        let lib = libloading::os::unix::Library::open(
            Some(&so),
            libloading::os::unix::RTLD_NOW | libloading::os::unix::RTLD_LOCAL,
        )
        .map_err(|e| format!("не загрузился: {e}"))?;
        #[cfg(not(target_os = "linux"))]
        let lib = libloading::Library::new(so.canonicalize().map_err(|e| e.to_string())?)
            .map_err(|e| format!("не загрузился: {e}"))?;
        let get = *lib
            .get::<unsafe extern "C" fn() -> *mut c_void>(b"GetPluginFactory\0")
            .map_err(|e| e.to_string())?;
        #[cfg(target_os = "linux")]
        let lib: libloading::Library = {
            let raw = lib.into_raw();
            let lib = libloading::os::unix::Library::from_raw(raw);
            if let Ok(entry) =
                lib.get::<unsafe extern "C" fn(*mut c_void) -> bool>(b"ModuleEntry\0")
                && !entry(raw)
            {
                return Err("ModuleEntry отказал".into());
            }
            lib.into()
        };
        #[cfg(windows)]
        if let Ok(entry) = lib.get::<unsafe extern "system" fn() -> bool>(b"InitDll\0")
            && !entry()
        {
            return Err("InitDll отказал".into());
        }
        #[cfg(target_os = "macos")]
        let cf_bundle = {
            use core_foundation::{base::TCFType, bundle::CFBundle, url::CFURL};
            let url = CFURL::from_path(bundle.canonicalize().map_err(|e| e.to_string())?, true)
                .ok_or("VST3 bundle URL")?;
            let cf = CFBundle::new(url).ok_or("CFBundle")?;
            if let Ok(entry) =
                lib.get::<unsafe extern "C" fn(*const c_void) -> bool>(b"bundleEntry\0")
                && !entry(cf.as_concrete_TypeRef().cast())
            {
                return Err("bundleEntry отказал".into());
            }
            cf
        };
        let f = get();
        if f.is_null() {
            return Err("GetPluginFactory вернул пусто".into());
        }
        map.insert(
            so,
            Module {
                factory: f,
                _library: lib,
                #[cfg(target_os = "macos")]
                _bundle: cf_bundle,
            },
        );
        Ok(f)
    }
}

fn cstr(b: &[c_char]) -> String {
    let bytes: Vec<u8> = b
        .iter()
        .take_while(|&&c| c != 0)
        .map(|&c| c as u8)
        .collect();
    String::from_utf8_lossy(&bytes).to_string()
}

fn wstr(b: &[u16]) -> String {
    String::from_utf16_lossy(
        &b.iter()
            .copied()
            .take_while(|&c| c != 0)
            .collect::<Vec<_>>(),
    )
}

#[cfg(test)]
pub fn classes(bundle: &Path) -> Result<Vec<(String, String)>, String> {
    let f = factory(bundle)?;
    let v = unsafe { vt::<FactoryVt>(f) };
    let n = unsafe { (v.count_classes)(f) };
    let mut out = Vec::new();
    for i in 0..n.max(0) {
        let mut ci: ClassInfo = unsafe { std::mem::zeroed() };
        if unsafe { (v.get_class_info)(f, i, &mut ci) } == OK {
            out.push((cstr(&ci.name), cstr(&ci.category)));
        }
    }
    Ok(out)
}

#[derive(Clone, Debug)]
pub struct Param {
    pub id: u32,
    pub title: String,
    pub units: String,
    pub steps: i32,
    pub default: f64,
    pub value: f64,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub(super) struct Transport {
    flags: u32,
    rate: f64,
    samples: i64,
    system: i64,
    continuous: i64,
    beat: f64,
    bar: f64,
    cycle_start: f64,
    cycle_end: f64,
    bpm: f64,
    num: i32,
    den: i32,
    chord: u32,
    smpte: i32,
    frame_rate: [u32; 2],
    to_clock: i32,
}

impl Transport {
    pub(super) fn at(
        project: &super::model::Project,
        rate: u32,
        samples: i64,
        beat: f64,
        bpm: f64,
        playing: bool,
    ) -> Self {
        let i = project.meters.partition_point(|m| m.0 <= beat);
        let (origin, (num, den)) = if i == 0 {
            (0., project.meter)
        } else {
            project.meters[i - 1]
        };
        let size = super::model::meter_beats(num as f64, den as f64);
        Self {
            flags: (1 << 9) | (1 << 10) | (1 << 11) | (1 << 13) | if playing { 2 } else { 0 },
            rate: rate as f64,
            samples,
            beat,
            bpm,
            num: num as i32,
            den: den as i32,
            bar: origin + ((beat - origin) / size).floor() * size,
            ..Default::default()
        }
    }

    fn advance(&mut self, frames: usize) {
        if self.flags & 2 == 0 {
            return;
        }
        self.samples += frames as i64;
        self.beat += frames as f64 * self.bpm / (60. * self.rate);
        let length = self.num as f64 * 4. / self.den as f64;
        if self.beat >= self.bar + length {
            self.bar += length;
        }
    }
}

#[test]
fn studio_transport_follows_meter_and_blocks() {
    assert_eq!(std::mem::size_of::<Transport>(), 112);
    let p = super::model::build(
        &serde_json::json!({"tempo":120,"meter":[4,4],
        "playlist":{"markers":[{"beat":4,"meter":[7,8]}]}}),
        &super::model::Mode::Song,
        &[],
        &[],
    );
    let mut t = Transport::at(&p, 48000, 180000, 7.5, 120., true);
    assert_eq!((t.bar, t.num, t.den), (7.5, 7, 8));
    t.advance(240);
    assert!((t.beat - 7.51).abs() < 1e-8 && t.samples == 180240);
    t.flags &= !2;
    t.advance(256);
    assert_eq!(t.samples, 180240);
}

pub struct Plugin {
    pub(super) transport: Option<Transport>,
    pub name: String,
    component: *mut c_void,
    processor: *mut c_void,
    controller: *mut c_void,
    single: bool,
    ins: Vec<i32>,
    outs: Vec<i32>,
    block: usize,
    scratch: Vec<Vec<f32>>,
    events: Box<EventList>,
    changes: Box<Changes>,
    pending: Vec<(u32, f64)>,
    last: HashMap<u32, f64>,
    pub latency: u32,
    active: bool,
    links: (*mut c_void, *mut c_void),
    work: RunWork,
}

#[derive(Default)]
struct RunWork {
    ptrs: Vec<*mut f32>,
    in_bufs: Vec<(usize, i32)>,
    out_bufs: Vec<(usize, i32)>,
    ins: Vec<AudioBusBuffers>,
    outs: Vec<AudioBusBuffers>,
    in_copy: [Vec<f32>; 2],
    late: Vec<Event>,
}

unsafe impl Send for Plugin {}

impl Plugin {
    pub fn load(bundle: &Path, sr: u32, block: usize) -> Result<Plugin, String> {
        let f = factory(bundle)?;
        let fv = unsafe { vt::<FactoryVt>(f) };
        let n = unsafe { (fv.count_classes)(f) };
        let mut pick = None;
        for i in 0..n.max(0) {
            let mut ci: ClassInfo = unsafe { std::mem::zeroed() };
            if unsafe { (fv.get_class_info)(f, i, &mut ci) } == OK
                && cstr(&ci.category) == "Audio Module Class"
            {
                pick = Some(ci);
                break;
            }
        }
        let ci = pick.ok_or("в пакете нет звукового класса")?;
        let mut component = std::ptr::null_mut();
        let r = unsafe {
            (fv.create_instance)(
                f,
                ci.cid.as_ptr().cast(),
                ICOMPONENT.as_ptr().cast(),
                &mut component,
            )
        };
        if r != OK || component.is_null() {
            return Err(format!("плагин не создался ({r})"));
        }
        let cv = unsafe { vt::<ComponentVt>(component) };
        if unsafe { (cv.initialize)(component, host()) } != OK {
            unsafe { release(component) };
            return Err("плагин не инициализировался".into());
        }
        let processor = unsafe { query(component, &IAUDIO_PROCESSOR) };
        if processor.is_null() {
            unsafe {
                (cv.terminate)(component);
                release(component);
            }
            return Err("у плагина нет звукового процессора".into());
        }
        let mut controller = unsafe { query(component, &IEDIT_CONTROLLER) };
        let single = !controller.is_null();
        if controller.is_null() {
            let mut cid: Tuid = [0; 16];
            if unsafe { (cv.get_controller_class_id)(component, &mut cid) } == OK && cid != [0; 16]
            {
                let mut c = std::ptr::null_mut();
                if unsafe {
                    (fv.create_instance)(
                        f,
                        cid.as_ptr().cast(),
                        IEDIT_CONTROLLER.as_ptr().cast(),
                        &mut c,
                    )
                } == OK
                    && !c.is_null()
                {
                    if unsafe { (vt::<ControllerVt>(c).initialize)(c, host()) } == OK {
                        controller = c;
                    } else {
                        unsafe { release(c) };
                    }
                }
            }
        }
        let mut links = (std::ptr::null_mut(), std::ptr::null_mut());
        if !controller.is_null() && !single {
            let (a, b) = unsafe {
                (
                    query(component, &ICONNECTION_POINT),
                    query(controller, &ICONNECTION_POINT),
                )
            };
            if !a.is_null() && !b.is_null() {
                unsafe {
                    (vt::<ConnVt>(a).connect)(a, b);
                    (vt::<ConnVt>(b).connect)(b, a);
                }
                links = (a, b);
            } else {
                unsafe {
                    release(a);
                    release(b);
                }
            }
        }
        let count = |media, dir| unsafe { (cv.get_bus_count)(component, media, dir) }.max(0);
        let chans = |dir, n: i32| -> Vec<i32> {
            (0..n)
                .map(|i| {
                    let mut bi: BusInfo = unsafe { std::mem::zeroed() };
                    if unsafe { (cv.get_bus_info)(component, AUDIO, dir, i, &mut bi) } == OK {
                        bi.channel_count.max(0)
                    } else {
                        2
                    }
                })
                .collect()
        };
        let (ni, no) = (count(AUDIO, INPUT), count(AUDIO, OUTPUT));
        let mut ai = vec![STEREO; ni as usize];
        let mut ao = vec![STEREO; no as usize];
        let pv = unsafe { vt::<ProcessorVt>(processor) };
        unsafe { (pv.set_bus_arrangements)(processor, ai.as_mut_ptr(), ni, ao.as_mut_ptr(), no) };
        let ins = chans(INPUT, ni);
        let outs = chans(OUTPUT, no);
        unsafe {
            if ni > 0 {
                (cv.activate_bus)(component, AUDIO, INPUT, 0, 1);
            }
            if no > 0 {
                (cv.activate_bus)(component, AUDIO, OUTPUT, 0, 1);
            }
            if count(EVENT, INPUT) > 0 {
                (cv.activate_bus)(component, EVENT, INPUT, 0, 1);
            }
        }
        let mut setup = ProcessSetup {
            process_mode: 0,
            sample_size: 0,
            max_block: block as i32,
            sample_rate: sr as f64,
        };
        if unsafe { (pv.setup_processing)(processor, &mut setup) } != OK {
            unsafe {
                (cv.terminate)(component);
                release(processor);
                release(component);
            }
            return Err("плагин не принял частоту или блок".into());
        }
        let width = ins.iter().chain(&outs).sum::<i32>().max(2) as usize;
        let mut p = Plugin {
            transport: None,
            name: cstr(&ci.name),
            component,
            processor,
            controller,
            single,
            ins,
            outs,
            block,
            scratch: vec![vec![0.0; block]; width],
            work: RunWork::default(),
            events: Box::new(EventList {
                vt: &EVENTS_VT,
                events: Vec::with_capacity(512),
            }),
            changes: Box::new(Changes {
                vt: &CHANGES_VT,
                queues: Vec::new(),
                used: 0,
            }),
            pending: Vec::with_capacity(256),
            last: HashMap::new(),
            latency: unsafe { (pv.get_latency_samples)(processor) },
            active: false,
            links,
        };
        let (c, _) = p.state();
        if !p.controller.is_null() && !p.single && !c.is_empty() {
            let mut a = Stream {
                vt: &STREAM_VT,
                data: c,
                pos: 0,
            };
            unsafe {
                (vt::<ControllerVt>(p.controller).set_component_state)(
                    p.controller,
                    (&mut a as *mut Stream).cast(),
                )
            };
        }
        p.start();
        Ok(p)
    }

    fn start(&mut self) {
        if self.active {
            return;
        }
        unsafe {
            (vt::<ComponentVt>(self.component).set_active)(self.component, 1);
            (vt::<ProcessorVt>(self.processor).set_processing)(self.processor, 1);
        }
        self.active = true;
    }

    fn stop(&mut self) {
        if !self.active {
            return;
        }
        unsafe {
            (vt::<ProcessorVt>(self.processor).set_processing)(self.processor, 0);
            (vt::<ComponentVt>(self.component).set_active)(self.component, 0);
        }
        self.active = false;
    }

    #[cfg(test)]
    pub fn is_instrument(&self) -> bool {
        self.ins.is_empty()
            || unsafe {
                (vt::<ComponentVt>(self.component).get_bus_count)(self.component, EVENT, INPUT)
            } > 0
    }

    pub fn note(&mut self, offset: usize, on: bool, key: u8, vel: u8) {
        if self.events.events.len() < self.events.events.capacity() {
            self.events
                .events
                .push(Event::note(offset as i32, on, key, vel as f32 / 127.0));
        }
    }

    pub fn all_off(&mut self) {
        for k in 0..128u8 {
            self.note(0, false, k, 0);
        }
    }

    pub fn set_params(&mut self, ps: &[(u32, f64)]) {
        for &(id, v) in ps {
            if self.last.get(&id) != Some(&v) {
                self.last.insert(id, v);
                self.set_param(id, v);
            }
        }
    }

    pub fn set_param(&mut self, id: u32, v: f64) {
        if let Some(x) = self.pending.iter_mut().find(|(i, _)| *i == id) {
            x.1 = v;
        } else if self.pending.len() < self.pending.capacity() {
            self.pending.push((id, v));
        }
    }

    pub fn process(&mut self, input: Option<(&[f32], &[f32])>, l: &mut [f32], r: &mut [f32]) {
        let n = l.len().min(r.len());
        let mut done = 0;
        while done < n {
            let k = (n - done).min(self.block);
            let (a, b) = (&mut l[done..done + k], &mut r[done..done + k]);
            let inp = input.map(|(x, y)| (&x[done..done + k], &y[done..done + k]));
            self.run(inp, a, b);
            done += k;
        }
    }

    fn run(&mut self, input: Option<(&[f32], &[f32])>, l: &mut [f32], r: &mut [f32]) {
        let n = l.len();
        self.changes.used = 0;
        for (id, v) in self.pending.drain(..) {
            let c = &mut *self.changes;
            if c.used == c.queues.len() {
                c.queues.push(Box::pin(Queue {
                    vt: &QUEUE_VT,
                    id,
                    points: Vec::with_capacity(4),
                }));
            }
            let q = &mut c.queues[c.used];
            q.id = id;
            q.points.clear();
            q.points.push((0, v));
            c.used += 1;
        }
        self.events.events.sort_by_key(|e| e.sample_offset);
        let w = &mut self.work;
        w.late.clear();
        w.late.extend(
            self.events
                .events
                .iter()
                .filter(|e| e.sample_offset as usize >= n)
                .map(|e| {
                    let mut x = *e;
                    x.sample_offset -= n as i32;
                    x
                }),
        );
        self.events
            .events
            .retain(|e| (e.sample_offset as usize) < n);
        for s in self.scratch.iter_mut() {
            s[..n].fill(0.0);
        }
        let total: usize = self
            .ins
            .iter()
            .chain(self.outs.iter())
            .map(|&c| c.max(0) as usize)
            .sum();
        w.ptrs.clear();
        w.ptrs.reserve(total);
        w.in_bufs.clear();
        w.out_bufs.clear();
        let (ptrs, in_bufs, out_bufs) = (&mut w.ptrs, &mut w.in_bufs, &mut w.out_bufs);
        let mut used = 0;
        let scratch_len = self.scratch.len();
        let scratch = &mut self.scratch;
        let mut scratch_ptr = |used: &mut usize| {
            let p = scratch[*used % scratch_len].as_mut_ptr();
            *used += 1;
            p
        };
        let in_copy = &mut w.in_copy;
        in_copy[0].clear();
        in_copy[1].clear();
        if let Some((x, y)) = input {
            in_copy[0].extend_from_slice(x);
            in_copy[1].extend_from_slice(y);
        }
        for (b, &c) in self.ins.iter().enumerate() {
            let start = ptrs.len();
            for ch in 0..c as usize {
                let p = match in_copy.get_mut(ch) {
                    Some(samples) if b == 0 && !samples.is_empty() => samples.as_mut_ptr(),
                    _ => scratch_ptr(&mut used),
                };
                ptrs.push(p);
            }
            in_bufs.push((start, c));
        }
        for (b, &c) in self.outs.iter().enumerate() {
            let start = ptrs.len();
            for ch in 0..c as usize {
                let p = if b == 0 && ch == 0 {
                    l.as_mut_ptr()
                } else if b == 0 && ch == 1 {
                    r.as_mut_ptr()
                } else {
                    scratch_ptr(&mut used)
                };
                ptrs.push(p);
            }
            out_bufs.push((start, c));
        }
        l.fill(0.0);
        r.fill(0.0);
        let base_ptr = ptrs.as_mut_ptr();
        let (ins, outs) = (&mut w.ins, &mut w.outs);
        ins.clear();
        outs.clear();
        ins.extend(in_bufs.iter().map(|&(s, c)| AudioBusBuffers {
            num_channels: c,
            silence_flags: 0,
            buffers: unsafe { base_ptr.add(s) },
        }));
        outs.extend(out_bufs.iter().map(|&(s, c)| AudioBusBuffers {
            num_channels: c,
            silence_flags: 0,
            buffers: unsafe { base_ptr.add(s) },
        }));
        let mut data = ProcessData {
            process_mode: 0,
            sample_size: 0,
            num_samples: n as i32,
            num_inputs: ins.len() as i32,
            num_outputs: outs.len() as i32,
            inputs: if ins.is_empty() {
                std::ptr::null_mut()
            } else {
                ins.as_mut_ptr()
            },
            outputs: if outs.is_empty() {
                std::ptr::null_mut()
            } else {
                outs.as_mut_ptr()
            },
            input_params: (&mut *self.changes as *mut Changes).cast(),
            output_params: std::ptr::null_mut(),
            input_events: (&mut *self.events as *mut EventList).cast(),
            output_events: std::ptr::null_mut(),
            context: self
                .transport
                .as_mut()
                .map_or(std::ptr::null_mut(), |t| std::ptr::from_mut(t).cast()),
        };
        unsafe { (vt::<ProcessorVt>(self.processor).process)(self.processor, &mut data) };
        if let Some(t) = &mut self.transport {
            t.advance(n);
        }
        if self.outs.first() == Some(&1) {
            r.copy_from_slice(l);
        }
        for v in l.iter_mut().chain(r.iter_mut()) {
            if !v.is_finite() {
                *v = 0.0;
            }
        }
        self.events.events.clear();
        self.events.events.append(&mut self.work.late);
    }

    pub fn state(&mut self) -> (Vec<u8>, Vec<u8>) {
        let mut a = Stream {
            vt: &STREAM_VT,
            data: Vec::new(),
            pos: 0,
        };
        unsafe {
            (vt::<ComponentVt>(self.component).get_state)(
                self.component,
                (&mut a as *mut Stream).cast(),
            )
        };
        let mut b = Stream {
            vt: &STREAM_VT,
            data: Vec::new(),
            pos: 0,
        };
        if !self.controller.is_null() && !self.single {
            unsafe {
                (vt::<ControllerVt>(self.controller).get_state)(
                    self.controller,
                    (&mut b as *mut Stream).cast(),
                )
            };
        }
        (a.data, b.data)
    }

    pub fn set_state(&mut self, component: &[u8], controller: &[u8]) {
        let was = self.active;
        self.stop();
        if !component.is_empty() {
            let mut a = Stream {
                vt: &STREAM_VT,
                data: component.to_vec(),
                pos: 0,
            };
            unsafe {
                (vt::<ComponentVt>(self.component).set_state)(
                    self.component,
                    (&mut a as *mut Stream).cast(),
                )
            };
            if !self.controller.is_null() {
                let mut a = Stream {
                    vt: &STREAM_VT,
                    data: component.to_vec(),
                    pos: 0,
                };
                unsafe {
                    (vt::<ControllerVt>(self.controller).set_component_state)(
                        self.controller,
                        (&mut a as *mut Stream).cast(),
                    )
                };
            }
        }
        if !controller.is_empty() && !self.controller.is_null() && !self.single {
            let mut b = Stream {
                vt: &STREAM_VT,
                data: controller.to_vec(),
                pos: 0,
            };
            unsafe {
                (vt::<ControllerVt>(self.controller).set_state)(
                    self.controller,
                    (&mut b as *mut Stream).cast(),
                )
            };
        }
        if was {
            self.start();
        }
    }

    pub fn params(&self) -> Vec<Param> {
        if self.controller.is_null() {
            return Vec::new();
        }
        let c = self.controller;
        let v = unsafe { vt::<ControllerVt>(c) };
        let n = unsafe { (v.get_parameter_count)(c) };
        (0..n.max(0))
            .filter_map(|i| {
                let mut pi: ParameterInfo = unsafe { std::mem::zeroed() };
                if unsafe { (v.get_parameter_info)(c, i, &mut pi) } != OK
                    || pi.flags & (1 << 1 | 1 << 4) != 0
                {
                    return None;
                }
                if wstr(&pi.title).starts_with("MIDI CC ") {
                    return None;
                }
                Some(Param {
                    id: pi.id,
                    title: wstr(&pi.title),
                    units: wstr(&pi.units),
                    steps: pi.step_count,
                    default: pi.default_normalized,
                    value: unsafe { (v.get_param_normalized)(c, pi.id) },
                })
            })
            .collect()
    }

    pub fn param_text(&self, id: u32, v: f64) -> String {
        if self.controller.is_null() {
            return String::new();
        }
        let mut buf = [0u16; 128];
        if unsafe {
            (vt::<ControllerVt>(self.controller).get_param_string_by_value)(
                self.controller,
                id,
                v,
                buf.as_mut_ptr(),
            )
        } == OK
        {
            wstr(&buf)
        } else {
            String::new()
        }
    }
}

impl Drop for Plugin {
    fn drop(&mut self) {
        self.stop();
        unsafe {
            let (a, b) = self.links;
            if !a.is_null() {
                (vt::<ConnVt>(a).disconnect)(a, b);
                (vt::<ConnVt>(b).disconnect)(b, a);
                release(a);
                release(b);
            }
            if !self.controller.is_null() && !self.single {
                (vt::<ControllerVt>(self.controller).terminate)(self.controller);
                release(self.controller);
            } else if self.single {
                release(self.controller);
            }
            release(self.processor);
            (vt::<ComponentVt>(self.component).terminate)(self.component);
            release(self.component);
        }
    }
}

#[cfg(not(target_os="linux"))]
mod view {
    pub enum Edit {
        Param(u32,f64),
        Closed(Vec<u8>,Vec<u8>),
        Failed(String),
    }
    pub fn open_editor(_:std::path::PathBuf,_:(Vec<u8>,Vec<u8>),_:Vec<(u32,f64)>,_:String,edits:std::sync::mpsc::Sender<Edit>) {
        let _=edits.send(Edit::Failed("Внешнее окно VST3 требует X11. Параметры доступны в стойке.".into()));
    }
}
#[cfg(target_os="linux")]
#[path = "vst3_view.rs"]
mod view;
pub use view::{Edit, open_editor};

#[allow(dead_code)]
fn c(s: &CStr) -> String {
    s.to_string_lossy().to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn abi_layout_matches_the_sdk() {
        assert_eq!(std::mem::size_of::<Event>(), 48);
        assert_eq!(std::mem::size_of::<NoteOn>(), 20);
        assert_eq!(std::mem::size_of::<BusInfo>(), 276);
        assert_eq!(std::mem::size_of::<ParameterInfo>(), 792);
        assert_eq!(std::mem::size_of::<ProcessSetup>(), 24);
        assert_eq!(std::mem::size_of::<AudioBusBuffers>(), 24);
        assert_eq!(std::mem::size_of::<ProcessData>(), 80);
        assert_eq!(std::mem::size_of::<ClassInfo>(), 116);
        if cfg!(windows) {
            assert_eq!(
                &ICOMPONENT[..8],
                &[0x31, 0xff, 0x31, 0xe8, 0xd5, 0xf2, 0x01, 0x43]
            );
        } else {
            assert_eq!(&ICOMPONENT[..4], &[0xE8, 0x31, 0xFF, 0x31]);
        }
        assert_eq!(FUNKNOWN[8], 0xC0);
    }

    #[test]
    fn bundle_layouts_are_architecture_specific() {
        let bundle = std::env::temp_dir().join(format!("ely-vst-test-{}.vst3", std::process::id()));
        let stem = bundle.file_stem().unwrap().to_str().unwrap();
        for (os, arch, folder, suffix) in [
            ("macos", "aarch64", "MacOS", ""),
            ("windows", "x86_64", "x86_64-win", ".vst3"),
            ("windows", "aarch64", "arm64-win", ".vst3"),
            ("linux", "x86_64", "x86_64-linux", ".so"),
        ] {
            let dir = bundle.join("Contents").join(folder);
            std::fs::create_dir_all(&dir).unwrap();
            let path = dir.join(format!("{stem}{suffix}"));
            std::fs::write(&path, []).unwrap();
            assert_eq!(bundle_binary(&bundle, os, arch).as_ref(), Some(&path));
            std::fs::remove_file(path).unwrap();
            std::fs::remove_dir(dir).unwrap();
        }
        std::fs::remove_dir(bundle.join("Contents")).unwrap();
        std::fs::remove_dir(bundle).unwrap();
    }

    #[test]
    fn host_stream_round_trips() {
        let mut s = Stream {
            vt: &STREAM_VT,
            data: Vec::new(),
            pos: 0,
        };
        let this = (&mut s as *mut Stream).cast::<c_void>();
        let mut buf = *b"hello";
        unsafe {
            st_write(this, buf.as_mut_ptr().cast(), 5, std::ptr::null_mut());
            st_seek(this, 0, 0, std::ptr::null_mut());
            let mut got = [0u8; 5];
            let mut n = 0;
            st_read(this, got.as_mut_ptr().cast(), 5, &mut n);
            assert_eq!((&got, n), (b"hello", 5));
        }
    }

    #[test]
    #[ignore = "Load Dexed and Surge XT VST3 plugins from disk"]
    fn vst3_live() {
        let root = super::super::model::music_root().join("vst");
        for name in ["Dexed/Dexed.vst3", "Surge XT/Surge XT.vst3"] {
            let path = root.join(name);
            if !path.exists() {
                eprintln!("нет {}", path.display());
                continue;
            }
            eprintln!("классы {name}: {:?}", classes(&path));
            let mut p = Plugin::load(&path, 48_000, 512).unwrap_or_else(|e| panic!("{name}: {e}"));
            let params = p.params();
            eprintln!(
                "{}: инструмент {}, задержка {}, параметров {}",
                p.name,
                p.is_instrument(),
                p.latency,
                params.len()
            );
            let (mut l, mut r) = (vec![0.0f32; 48_000], vec![0.0f32; 48_000]);
            p.note(100, true, 60, 110);
            p.process(None, &mut l[..24_000], &mut r[..24_000]);
            p.note(0, false, 60, 0);
            p.process(None, &mut l[24_000..], &mut r[24_000..]);
            let rms = (l.iter().map(|x| x * x).sum::<f32>() / l.len() as f32).sqrt();
            eprintln!("{name}: rms {rms}");
            let (a, b) = p.state();
            eprintln!("{name}: состояние {} + {} байт", a.len(), b.len());
            p.set_state(&a, &b);
            assert!(rms > 1e-4, "{name}: тишина");
            assert!(!params.is_empty(), "{name}: контроллер без параметров");
            eprintln!(
                "{name}: первые параметры {:?}",
                params
                    .iter()
                    .take(6)
                    .map(|x| (x.id, x.title.clone(), p.param_text(x.id, x.value)))
                    .collect::<Vec<_>>()
            );
        }
    }
}
