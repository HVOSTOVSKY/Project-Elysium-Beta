
#[cfg(target_os = "linux")]
use std::io::Read;
use std::path::PathBuf;
#[cfg(target_os = "linux")]
use std::sync::Once;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::time::Instant;

const EV_KEY: u16 = 0x01;
const EV_ABS: u16 = 0x03;
const ABS_PRESSURE: u16 = 0x18;
const BTN_TOOL_PEN: u16 = 0x140;
const BTN_TOUCH: u16 = 0x14a;

static PRESSURE: AtomicU32 = AtomicU32::new(0);
static TOUCH: AtomicBool = AtomicBool::new(false);
static SEEN: AtomicU64 = AtomicU64::new(0);
static FOUND: AtomicBool = AtomicBool::new(false);
#[cfg(target_os = "linux")]
static START: Once = Once::new();

fn epoch() -> Instant {
    static T: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();
    *T.get_or_init(Instant::now)
}

pub fn pressure() -> Option<f32> {
    if !TOUCH.load(Ordering::Relaxed) {
        return None;
    }
    let age = epoch().elapsed().as_millis() as u64;
    let age = age.saturating_sub(SEEN.load(Ordering::Relaxed));
    (age < 3000).then(|| f32::from_bits(PRESSURE.load(Ordering::Relaxed)).clamp(0.0, 1.0))
}

pub fn present() -> bool {
    FOUND.load(Ordering::Relaxed)
}

fn has_bit(mask: &str, bit: u16) -> bool {
    let words: Vec<u64> = mask
        .split_whitespace()
        .rev()
        .filter_map(|w| u64::from_str_radix(w, 16).ok())
        .collect();
    words
        .get(bit as usize / 64)
        .is_some_and(|w| w >> (bit % 64) & 1 == 1)
}

pub fn tablets(devices: &str) -> Vec<(PathBuf, String)> {
    let mut out = Vec::new();
    for block in devices.split("\n\n") {
        let field = |p: &str| {
            block
                .lines()
                .find_map(|l| l.strip_prefix(p))
                .unwrap_or("")
                .trim()
                .to_string()
        };
        let abs = field("B: ABS=");
        let key = field("B: KEY=");
        if !(has_bit(&abs, ABS_PRESSURE) && has_bit(&key, BTN_TOOL_PEN)) {
            continue;
        }
        let name = field("N: Name=").trim_matches('"').to_string();
        if let Some(ev) = field("H: Handlers=")
            .split_whitespace()
            .find(|h| h.starts_with("event"))
        {
            out.push((PathBuf::from("/dev/input").join(ev), name));
        }
    }
    out
}

#[cfg(target_os = "linux")]
fn max_pressure(f: &std::fs::File) -> i32 {
    use std::os::fd::AsRawFd;
    let mut info = [0i32; 6]; // value, minimum, maximum, fuzz, flat, resolution
    let req = (2u64 << 30)
        | ((std::mem::size_of_val(&info) as u64) << 16)
        | ((b'E' as u64) << 8)
        | (0x40 + ABS_PRESSURE as u64);
    let rc = unsafe { libc::ioctl(f.as_raw_fd(), req as _, info.as_mut_ptr()) };
    if rc < 0 { 0 } else { info[2] }
}

pub fn parse(buf: &[u8; 24]) -> (u16, u16, i32) {
    let t = u16::from_ne_bytes([buf[16], buf[17]]);
    let c = u16::from_ne_bytes([buf[18], buf[19]]);
    let v = i32::from_ne_bytes([buf[20], buf[21], buf[22], buf[23]]);
    (t, c, v)
}

pub fn feed(kind: u16, code: u16, value: i32, max: &mut i32) {
    match (kind, code) {
        (EV_ABS, ABS_PRESSURE) => {
            *max = (*max).max(value).max(1);
            PRESSURE.store((value as f32 / *max as f32).to_bits(), Ordering::Relaxed);
            TOUCH.store(value > 0, Ordering::Relaxed);
        }
        (EV_KEY, BTN_TOUCH) => TOUCH.store(value != 0, Ordering::Relaxed),
        _ => return,
    }
    SEEN.store(epoch().elapsed().as_millis() as u64, Ordering::Relaxed);
}

#[cfg(target_os = "linux")]
pub fn start() {
    START.call_once(|| {
        let _ = std::thread::Builder::new().name("pen".into()).spawn(|| {
            loop {
                let devs = std::fs::read_to_string("/proc/bus/input/devices")
                    .map(|t| tablets(&t))
                    .unwrap_or_default();
                let Some(file) = devs.iter().find_map(|(p, _)| std::fs::File::open(p).ok()) else {
                    FOUND.store(false, Ordering::Relaxed);
                    std::thread::sleep(std::time::Duration::from_secs(3));
                    continue;
                };
                FOUND.store(true, Ordering::Relaxed);
                let mut max = max_pressure(&file).max(1);
                let mut file = file;
                let mut buf = [0u8; 24];
                while file.read_exact(&mut buf).is_ok() {
                    let (t, c, v) = parse(&buf);
                    feed(t, c, v, &mut max);
                }
                TOUCH.store(false, Ordering::Relaxed);
            }
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    const DEVICES: &str = "I: Bus=0003 Vendor=056a Product=0374 Version=0110
N: Name=\"Wacom Intuos S Pen\"
H: Handlers=mouse2 event17
B: EV=1b
B: KEY=1c03 0 0 0 0 0
B: ABS=3000003

I: Bus=0003 Vendor=24ae Product=4056 Version=0110
N: Name=\"Compx 2.4G Dual Mode Mouse\"
H: Handlers=sysrq kbd mouse0 event5
B: KEY=1f0000 0 0 0 0
B: ABS=0

I: Bus=0018 Vendor=06cb Product=7e7e Version=0100
N: Name=\"SYNA7DB5:01 Touchpad\"
H: Handlers=mouse1 event9
B: KEY=e520 10000 0 0 0 0
B: ABS=2e0800000000003
";

    #[test]
    fn finds_pen_tablets_only() {
        let t = tablets(DEVICES);
        assert_eq!(t.len(), 1, "{t:?}");
        assert_eq!(t[0].0, PathBuf::from("/dev/input/event17"));
        assert_eq!(t[0].1, "Wacom Intuos S Pen");
    }

    #[test]
    fn pressure_follows_events() {
        let ev = |t: u16, c: u16, v: i32| {
            let mut b = [0u8; 24];
            b[16..18].copy_from_slice(&t.to_ne_bytes());
            b[18..20].copy_from_slice(&c.to_ne_bytes());
            b[20..24].copy_from_slice(&v.to_ne_bytes());
            parse(&b)
        };
        let mut max = 4095;
        assert_eq!(pressure(), None, "без пера — нет нажима");
        for (t, c, v) in [ev(EV_KEY, BTN_TOUCH, 1), ev(EV_ABS, ABS_PRESSURE, 2048)] {
            feed(t, c, v, &mut max);
        }
        let p = pressure().unwrap();
        assert!((p - 0.5).abs() < 0.01, "{p}");
        let (t, c, v) = ev(EV_KEY, BTN_TOUCH, 0);
        feed(t, c, v, &mut max);
        assert_eq!(pressure(), None, "перо подняли");
    }
}

#[cfg(not(target_os = "linux"))]
pub fn update_touch(force: Option<f64>) {
    if let Some(f) = force.filter(|v| v.is_finite()) {
        FOUND.store(true, Ordering::Relaxed);
        PRESSURE.store((f.clamp(0., 1.) as f32).to_bits(), Ordering::Relaxed);
        SEEN.store(epoch().elapsed().as_millis() as u64, Ordering::Relaxed);
        TOUCH.store(true, Ordering::Relaxed);
    } else {
        TOUCH.store(false, Ordering::Relaxed);
    }
}
