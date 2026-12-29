
use std::io::Read;
use std::os::fd::AsFd;
use std::path::PathBuf;
use std::sync::mpsc::{Receiver, Sender, channel};

use wayland_backend::client::{Backend, ObjectId};
use wayland_client::protocol::{
    wl_data_device, wl_data_device_manager, wl_data_offer, wl_registry, wl_seat, wl_surface,
};
use wayland_client::{Connection, Dispatch, EventQueue, Proxy, QueueHandle, event_created_child};

const URIS: &str = "text/uri-list";

pub type Drop = (Vec<PathBuf>, f64, f64);

struct State {
    surface: ObjectId,
    seat: Option<wl_seat::WlSeat>,
    manager: Option<wl_data_device_manager::WlDataDeviceManager>,
    device: Option<wl_data_device::WlDataDevice>,
    offer: Option<wl_data_offer::WlDataOffer>,
    uris: Vec<ObjectId>,
    pos: (f64, f64),
    over: bool,
    tx: Sender<Drop>,
}

pub struct Dnd {
    conn: Connection,
    queue: EventQueue<State>,
    state: State,
    rx: Receiver<Drop>,
}

impl Dnd {
    pub unsafe fn attach(
        display: *mut std::ffi::c_void,
        surface: *mut std::ffi::c_void,
    ) -> Option<Dnd> {
        let backend = unsafe { Backend::from_foreign_display(display.cast()) };
        let conn = Connection::from_backend(backend);
        let surface =
            unsafe { ObjectId::from_ptr(wl_surface::WlSurface::interface(), surface.cast()) }
                .ok()?;
        let queue = conn.new_event_queue::<State>();
        let qh = queue.handle();
        let (tx, rx) = channel();
        let state = State {
            surface,
            seat: None,
            manager: None,
            device: None,
            offer: None,
            uris: Vec::new(),
            pos: (0.0, 0.0),
            over: false,
            tx,
        };
        conn.display().get_registry(&qh, ());
        let mut d = Dnd {
            conn,
            queue,
            state,
            rx,
        };
        d.queue.roundtrip(&mut d.state).ok()?;
        d.queue.roundtrip(&mut d.state).ok()?;
        d.state.device.as_ref()?;
        Some(d)
    }

    pub fn poll(&mut self) -> Vec<Drop> {
        let _ = self.queue.dispatch_pending(&mut self.state);
        let _ = self.conn.flush();
        self.rx.try_iter().collect()
    }
}

impl Dispatch<wl_registry::WlRegistry, ()> for State {
    fn event(
        st: &mut Self,
        reg: &wl_registry::WlRegistry,
        ev: wl_registry::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::Global {
            name,
            interface,
            version,
        } = ev
        {
            match interface.as_str() {
                "wl_seat" if st.seat.is_none() => {
                    st.seat = Some(reg.bind(name, version.min(5), qh, ()))
                }
                "wl_data_device_manager" if st.manager.is_none() => {
                    st.manager = Some(reg.bind(name, version.min(3), qh, ()))
                }
                _ => {}
            }
            if let (Some(m), Some(s), None) = (&st.manager, &st.seat, &st.device) {
                st.device = Some(m.get_data_device(s, qh, ()));
            }
        }
    }
}

impl Dispatch<wl_seat::WlSeat, ()> for State {
    fn event(
        _: &mut Self,
        _: &wl_seat::WlSeat,
        _: wl_seat::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
    }
}

impl Dispatch<wl_data_device_manager::WlDataDeviceManager, ()> for State {
    fn event(
        _: &mut Self,
        _: &wl_data_device_manager::WlDataDeviceManager,
        _: wl_data_device_manager::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
    }
}

impl Dispatch<wl_data_offer::WlDataOffer, ()> for State {
    fn event(
        st: &mut Self,
        offer: &wl_data_offer::WlDataOffer,
        ev: wl_data_offer::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wl_data_offer::Event::Offer { mime_type } = ev
            && mime_type == URIS
        {
            st.uris.push(offer.id());
        }
    }
}

impl Dispatch<wl_data_device::WlDataDevice, ()> for State {
    fn event(
        st: &mut Self,
        _: &wl_data_device::WlDataDevice,
        ev: wl_data_device::Event,
        _: &(),
        conn: &Connection,
        _: &QueueHandle<Self>,
    ) {
        use wl_data_device::Event as E;
        match ev {
            E::Enter {
                serial,
                surface,
                x,
                y,
                id,
            } => {
                st.over = surface.id() == st.surface;
                st.pos = (x, y);
                st.offer = id;
                if let Some(o) = &st.offer {
                    let files = st.over && st.uris.contains(&o.id());
                    o.accept(serial, files.then(|| URIS.to_string()));
                    if o.version() >= 3 && files {
                        use wl_data_device_manager::DndAction;
                        o.set_actions(DndAction::Copy, DndAction::Copy);
                    }
                }
            }
            E::Motion { x, y, .. } => st.pos = (x, y),
            E::Leave => {
                st.over = false;
                st.offer = None;
            }
            E::Drop => {
                let Some(offer) = st.offer.take() else { return };
                if !st.over || !st.uris.contains(&offer.id()) {
                    return;
                }
                let Ok((mut reader, writer)) = std::io::pipe() else {
                    return;
                };
                offer.receive(URIS.to_string(), writer.as_fd());
                let _ = conn.flush();
                drop(writer);
                let (x, y) = st.pos;
                let tx = st.tx.clone();
                std::thread::spawn(move || {
                    let mut text = String::new();
                    let _ = reader.read_to_string(&mut text);
                    let files = parse_uris(&text);
                    if !files.is_empty() {
                        let _ = tx.send((files, x, y));
                    }
                });
                if offer.version() >= 3 {
                    offer.finish();
                }
                offer.destroy();
                st.uris.retain(|id| *id != offer.id());
            }
            _ => {}
        }
    }

    event_created_child!(State, wl_data_device::WlDataDevice, [
        wl_data_device::EVT_DATA_OFFER_OPCODE => (wl_data_offer::WlDataOffer, ()),
    ]);
}

pub fn parse_uris(text: &str) -> Vec<PathBuf> {
    text.lines()
        .map(str::trim)
        .filter(|l| !l.is_empty() && !l.starts_with('#'))
        .filter_map(|l| l.strip_prefix("file://"))
        .map(|p| {
            let p = if p.starts_with('/') {
                p
            } else {
                p.find('/').map(|i| &p[i..]).unwrap_or(p)
            };
            let mut bytes = Vec::new();
            let raw = p.as_bytes();
            let mut i = 0;
            while i < raw.len() {
                if raw[i] == b'%'
                    && i + 2 < raw.len()
                    && let Ok(b) = u8::from_str_radix(&p[i + 1..i + 3], 16)
                {
                    bytes.push(b);
                    i += 3;
                    continue;
                }
                bytes.push(raw[i]);
                i += 1;
            }
            PathBuf::from(String::from_utf8_lossy(&bytes).to_string())
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn uri_list_decodes_paths() {
        let got = parse_uris(
            "# comment\r\nfile:///example/u/%D0%9C%D1%83%D0%B7%D1%8B%D0%BA%D0%B0/a%20b.wav\r\nfile://host/tmp/x.mid\r\nhttp://no\r\n",
        );
        assert_eq!(
            got,
            vec![
                PathBuf::from("/example/u/Музыка/a b.wav"),
                PathBuf::from("/tmp/x.mid")
            ]
        );
    }
}
