// Keep the hidden renderer window alive for the lifetime of the worker.
use glutin::config::ConfigTemplateBuilder;
use glutin::context::{
    ContextApi, ContextAttributesBuilder, GlProfile, PossiblyCurrentContext, Version,
};
use glutin::display::GetGlDisplay;
use glutin::prelude::*;
use glutin::surface::{Surface, WindowSurface};
use glutin_winit::{DisplayBuilder, GlWindow};
use raw_window_handle::HasWindowHandle;
use slint::winit_030::winit::{dpi::PhysicalSize, event_loop::EventLoop, window::Window};

pub(super) struct PlatformContext {
    _context: PossiblyCurrentContext,
    _surface: Surface<WindowSurface>,
    _window: Window,
    _events: EventLoop<()>,
}

pub(super) fn create_context() -> Result<(glow::Context, PlatformContext), String> {
    let events = EventLoop::new().map_err(|e| e.to_string())?;
    let window = Window::default_attributes()
        .with_visible(false)
        .with_inner_size(PhysicalSize::new(8, 8));
    let (window, config) = DisplayBuilder::new()
        .with_window_attributes(Some(window))
        .build(&events, ConfigTemplateBuilder::new(), |mut configs| {
            configs.next().expect("OpenGL configuration unavailable")
        })
        .map_err(|e| e.to_string())?;
    let window = window.ok_or("OpenGL window unavailable")?;
    let display = config.display();
    let handle = window.window_handle().map_err(|e| e.to_string())?;
    let attrs = ContextAttributesBuilder::new()
        .with_context_api(ContextApi::OpenGl(Some(Version::new(3, 3))))
        .with_profile(GlProfile::Core)
        .build(Some(handle.as_raw()));
    let surface_attrs = window
        .build_surface_attributes(Default::default())
        .map_err(|e| e.to_string())?;
    let context = unsafe { display.create_context(&config, &attrs) }.map_err(|e| e.to_string())?;
    let surface = unsafe { display.create_window_surface(&config, &surface_attrs) }
        .map_err(|e| e.to_string())?;
    let context = context.make_current(&surface).map_err(|e| e.to_string())?;
    let gl =
        unsafe { glow::Context::from_loader_function_cstr(|name| display.get_proc_address(name)) };
    Ok((
        gl,
        PlatformContext {
            _context: context,
            _surface: surface,
            _window: window,
            _events: events,
        },
    ))
}
