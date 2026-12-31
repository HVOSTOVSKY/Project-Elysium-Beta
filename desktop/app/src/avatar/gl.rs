use glow::HasContext;
#[cfg(target_os = "linux")]
use khronos_egl as egl;

#[cfg(target_os = "linux")]
type PlatformContext = egl::Instance<egl::Static>;
#[cfg(not(target_os = "linux"))]
#[path = "native_gl.rs"]
mod native;
#[cfg(not(target_os = "linux"))]
use native::{PlatformContext, create_context};

use super::math::M4;
use super::vrm::{Alpha, Model};

pub struct Gpu {
    pub accent: [f32; 4],
    _platform: PlatformContext,
    gl: glow::Context,
    prog: glow::Program,
    msaa_fb: glow::Framebuffer,
    out_fb: glow::Framebuffer,
    pub w: i32,
    pub h: i32,
    prims: Vec<GPrim>,
    textures: Vec<glow::Texture>,
    white: glow::Texture,
}

pub struct GPrim {
    vao: glow::VertexArray,
    dyn_vbo: glow::Buffer,
    count: i32,
    pub mesh: usize,
    pub prim: usize,
    material: usize,
}

const VS: &str = r#"#version 330 core
layout(location=0) in vec3 p; layout(location=1) in vec3 n; layout(location=2) in vec2 uv;
uniform mat4 vp; out vec3 vn; out vec2 vuv;
void main(){ vn = n; vuv = uv; gl_Position = vp * vec4(p, 1.0); }"#;

const FS: &str = r#"#version 330 core
in vec3 vn; in vec2 vuv; out vec4 o;
uniform sampler2D tex; uniform sampler2D shadeTex; uniform sampler2D sphere;
uniform vec4 pulse; uniform vec4 color; uniform float cutoff; uniform int mode;
uniform vec3 light; uniform vec3 view; uniform vec3 camR; uniform vec3 camU;
uniform vec3 shadeColor; uniform float toony; uniform float shift;
uniform vec3 rimColor; uniform float rimPower; uniform float rimLift;
uniform int hasSphere; uniform float indirect;
void main(){
  vec4 c = texture(tex, vuv) * color;
  if (mode == 1 && c.a < cutoff) discard;
  if (mode == 2 && c.a < 0.01) discard;
  vec3 N = normalize(vn); if (!gl_FrontFacing) N = -N;
  vec3 L = normalize(light);
  float d = dot(N, L);
  float li = smoothstep(shift, shift + max(0.001, 1.0 - toony), d);
  vec3 lit = c.rgb;
  vec3 shade = texture(shadeTex, vuv).rgb * shadeColor;
  vec3 col = mix(shade, lit, li);
  float sky = N.y * 0.5 + 0.5;
  col += lit * indirect * mix(vec3(0.55, 0.5, 0.7), vec3(1.0, 0.97, 1.0), sky) * 0.6;
  col *= vec3(1.0, 0.985, 0.97);
  float nv = clamp(dot(N, normalize(view)), 0.0, 1.0);
  if (hasSphere == 1) {
    vec2 muv = vec2(dot(N, normalize(camR)), dot(N, normalize(camU))) * 0.5 + 0.5;
    col += texture(sphere, muv).rgb;
  }
  col += pow(clamp(1.0 - nv + rimLift, 0.0, 1.0), rimPower) * rimColor;
  float back = pow(1.0 - nv, 4.0) * (1.0 - smoothstep(-0.2, 0.4, d));
  col += back * vec3(0.78, 0.66, 1.0) * 0.22;
  col=mix(col, pulse.rgb*1.24, pulse.a);
  float a = (mode == 2) ? c.a : 1.0;
  o = vec4(col * a, a);
}"#;

#[cfg(target_os = "linux")]
fn session_platform(set: impl Fn(&str) -> bool) -> Option<egl::Enum> {
    const WAYLAND: egl::Enum = 0x31D8;
    const X11: egl::Enum = 0x31D5;
    if set("EGL_PLATFORM") || set("LIBGL_ALWAYS_SOFTWARE") || set("GALLIUM_DRIVER") {
        return None;
    }
    if set("WAYLAND_DISPLAY") {
        Some(WAYLAND)
    } else if set("DISPLAY") {
        Some(X11)
    } else {
        None
    }
}

#[cfg(target_os = "linux")]
fn create_context() -> Result<(glow::Context, PlatformContext), String> {
    let egl = egl::Instance::new(egl::Static);
    const PLATFORM_SURFACELESS_MESA: egl::Enum = 0x31DD;
    let attrs = [
        egl::SURFACE_TYPE,
        egl::PBUFFER_BIT,
        egl::RENDERABLE_TYPE,
        egl::OPENGL_BIT,
        egl::RED_SIZE,
        8,
        egl::GREEN_SIZE,
        8,
        egl::BLUE_SIZE,
        8,
        egl::ALPHA_SIZE,
        8,
        egl::NONE,
    ];
    let ctx_attrs = [
        egl::CONTEXT_MAJOR_VERSION,
        3,
        egl::CONTEXT_MINOR_VERSION,
        3,
        egl::CONTEXT_OPENGL_PROFILE_MASK,
        egl::CONTEXT_OPENGL_CORE_PROFILE_BIT,
        egl::NONE,
    ];
    let attach = |display| -> Result<(), String> {
        egl.initialize(display)
            .map_err(|e| format!("EGL init: {e}"))?;
        egl.bind_api(egl::OPENGL_API)
            .map_err(|e| format!("EGL api: {e}"))?;
        let config = egl
            .choose_first_config(display, &attrs)
            .map_err(|e| e.to_string())?
            .ok_or("EGL: нет подходящей конфигурации")?;
        let surface = egl
            .create_pbuffer_surface(display, config, &[egl::WIDTH, 1, egl::HEIGHT, 1, egl::NONE])
            .map_err(|e| format!("EGL pbuffer: {e}"))?;
        let context = egl
            .create_context(display, config, None, &ctx_attrs)
            .map_err(|e| format!("EGL context: {e}"))?;
        egl.make_current(display, Some(surface), Some(surface), Some(context))
            .map_err(|e| format!("EGL current: {e}"))?;
        Ok(())
    };
    // GLVND's default display can silently pick llvmpipe even on an
    // accelerated Wayland/X11 session. Try that session's EGL platform first.
    let platform = session_platform(|name| std::env::var_os(name).is_some_and(|v| !v.is_empty()));
    let attached = platform.is_some_and(|platform| {
        let Ok(display) = (unsafe {
            egl.get_platform_display(platform, egl::DEFAULT_DISPLAY, &[egl::ATTRIB_NONE])
        }) else {
            return false;
        };
        if attach(display).is_ok() {
            return true;
        }
        let _ = egl.terminate(display);
        false
    });
    if !attached {
        let native = unsafe { egl.get_display(egl::DEFAULT_DISPLAY) };
        let result = native
            .ok_or_else(|| "EGL: нет дисплея".to_string())
            .and_then(attach);
        if let Err(first) = result {
            if let Some(d) = native {
                let _ = egl.terminate(d);
            }
            let fallback = unsafe {
                egl.get_platform_display(
                    PLATFORM_SURFACELESS_MESA,
                    egl::DEFAULT_DISPLAY,
                    &[egl::ATTRIB_NONE],
                )
            }
            .map_err(|e| format!("{first}. EGL surfaceless: {e}"))?;
            attach(fallback).map_err(|e| format!("{first}. EGL surfaceless: {e}"))?;
        }
    }
    let gl = unsafe {
        glow::Context::from_loader_function(|s| {
            egl.get_proc_address(s)
                .map(|p| p as *const _)
                .unwrap_or(std::ptr::null())
        })
    };
    Ok((gl, egl))
}

impl Gpu {
    pub fn new(w: i32, h: i32) -> Result<Self, String> {
        let (gl, platform) = create_context()?;
        unsafe {
            let prog = gl.create_program()?;
            for (kind, src) in [(glow::VERTEX_SHADER, VS), (glow::FRAGMENT_SHADER, FS)] {
                let sh = gl.create_shader(kind)?;
                gl.shader_source(sh, src);
                gl.compile_shader(sh);
                if !gl.get_shader_compile_status(sh) {
                    return Err(format!("шейдер: {}", gl.get_shader_info_log(sh)));
                }
                gl.attach_shader(prog, sh);
            }
            gl.link_program(prog);
            if !gl.get_program_link_status(prog) {
                return Err(format!("программа: {}", gl.get_program_info_log(prog)));
            }
            let msaa_fb = gl.create_framebuffer()?;
            gl.bind_framebuffer(glow::FRAMEBUFFER, Some(msaa_fb));
            let crb = gl.create_renderbuffer()?;
            gl.bind_renderbuffer(glow::RENDERBUFFER, Some(crb));
            gl.renderbuffer_storage_multisample(glow::RENDERBUFFER, 4, glow::RGBA8, w, h);
            gl.framebuffer_renderbuffer(
                glow::FRAMEBUFFER,
                glow::COLOR_ATTACHMENT0,
                glow::RENDERBUFFER,
                Some(crb),
            );
            let drb = gl.create_renderbuffer()?;
            gl.bind_renderbuffer(glow::RENDERBUFFER, Some(drb));
            gl.renderbuffer_storage_multisample(
                glow::RENDERBUFFER,
                4,
                glow::DEPTH_COMPONENT24,
                w,
                h,
            );
            gl.framebuffer_renderbuffer(
                glow::FRAMEBUFFER,
                glow::DEPTH_ATTACHMENT,
                glow::RENDERBUFFER,
                Some(drb),
            );
            let out_fb = gl.create_framebuffer()?;
            gl.bind_framebuffer(glow::FRAMEBUFFER, Some(out_fb));
            let orb = gl.create_renderbuffer()?;
            gl.bind_renderbuffer(glow::RENDERBUFFER, Some(orb));
            gl.renderbuffer_storage(glow::RENDERBUFFER, glow::RGBA8, w, h);
            gl.framebuffer_renderbuffer(
                glow::FRAMEBUFFER,
                glow::COLOR_ATTACHMENT0,
                glow::RENDERBUFFER,
                Some(orb),
            );
            let white = gl.create_texture()?;
            gl.bind_texture(glow::TEXTURE_2D, Some(white));
            gl.tex_image_2d(
                glow::TEXTURE_2D,
                0,
                glow::RGBA8 as i32,
                1,
                1,
                0,
                glow::RGBA,
                glow::UNSIGNED_BYTE,
                glow::PixelUnpackData::Slice(Some(&[255, 255, 255, 255])),
            );
            gl.tex_parameter_i32(
                glow::TEXTURE_2D,
                glow::TEXTURE_MIN_FILTER,
                glow::LINEAR as i32,
            );
            Ok(Self {
                accent: [0.; 4],
                _platform: platform,
                gl,
                prog,
                msaa_fb,
                out_fb,
                w,
                h,
                prims: Vec::new(),
                textures: Vec::new(),
                white,
            })
        }
    }

    pub fn upload(&mut self, m: &Model) -> Result<(), String> {
        let gl = &self.gl;
        unsafe {
            for (w, h, px) in &m.images {
                let t = gl.create_texture()?;
                gl.bind_texture(glow::TEXTURE_2D, Some(t));
                gl.tex_image_2d(
                    glow::TEXTURE_2D,
                    0,
                    glow::RGBA8 as i32,
                    *w as i32,
                    *h as i32,
                    0,
                    glow::RGBA,
                    glow::UNSIGNED_BYTE,
                    glow::PixelUnpackData::Slice(Some(px)),
                );
                gl.generate_mipmap(glow::TEXTURE_2D);
                gl.tex_parameter_i32(
                    glow::TEXTURE_2D,
                    glow::TEXTURE_MIN_FILTER,
                    glow::LINEAR_MIPMAP_LINEAR as i32,
                );
                gl.tex_parameter_i32(
                    glow::TEXTURE_2D,
                    glow::TEXTURE_MAG_FILTER,
                    glow::LINEAR as i32,
                );
                self.textures.push(t);
            }
            for (mi, mesh) in m.meshes.iter().enumerate() {
                for (pi, p) in mesh.iter().enumerate() {
                    let vao = gl.create_vertex_array()?;
                    gl.bind_vertex_array(Some(vao));
                    let dyn_vbo = gl.create_buffer()?;
                    gl.bind_buffer(glow::ARRAY_BUFFER, Some(dyn_vbo));
                    gl.buffer_data_size(
                        glow::ARRAY_BUFFER,
                        (p.pos.len() * 24) as i32,
                        glow::STREAM_DRAW,
                    );
                    gl.enable_vertex_attrib_array(0);
                    gl.vertex_attrib_pointer_f32(0, 3, glow::FLOAT, false, 24, 0);
                    gl.enable_vertex_attrib_array(1);
                    gl.vertex_attrib_pointer_f32(1, 3, glow::FLOAT, false, 24, 12);
                    let uvb = gl.create_buffer()?;
                    gl.bind_buffer(glow::ARRAY_BUFFER, Some(uvb));
                    let uvs: Vec<f32> = p.uv.iter().flat_map(|u| [u[0], u[1]]).collect();
                    gl.buffer_data_u8_slice(glow::ARRAY_BUFFER, bytes(&uvs), glow::STATIC_DRAW);
                    gl.enable_vertex_attrib_array(2);
                    gl.vertex_attrib_pointer_f32(2, 2, glow::FLOAT, false, 8, 0);
                    let ebo = gl.create_buffer()?;
                    gl.bind_buffer(glow::ELEMENT_ARRAY_BUFFER, Some(ebo));
                    gl.buffer_data_u8_slice(
                        glow::ELEMENT_ARRAY_BUFFER,
                        bytes(&p.idx),
                        glow::STATIC_DRAW,
                    );
                    self.prims.push(GPrim {
                        vao,
                        dyn_vbo,
                        count: p.idx.len() as i32,
                        mesh: mi,
                        prim: pi,
                        material: p.material,
                    });
                }
            }
            gl.bind_vertex_array(None);
        }
        Ok(())
    }

    pub fn draw(
        &self,
        m: &Model,
        verts: &[Vec<f32>],
        vp: &M4,
        view_dir: [f32; 3],
        light: [f32; 3],
        cam: ([f32; 3], [f32; 3]),
    ) -> Vec<u8> {
        let gl = &self.gl;
        unsafe {
            gl.bind_framebuffer(glow::FRAMEBUFFER, Some(self.msaa_fb));
            gl.viewport(0, 0, self.w, self.h);
            gl.clear_color(0., 0., 0., 0.);
            gl.clear(glow::COLOR_BUFFER_BIT | glow::DEPTH_BUFFER_BIT);
            gl.enable(glow::DEPTH_TEST);
            gl.use_program(Some(self.prog));
            let u = |n: &str| gl.get_uniform_location(self.prog, n);
            gl.uniform_matrix_4_f32_slice(u("vp").as_ref(), false, vp);
            gl.uniform_3_f32(u("light").as_ref(), light[0], light[1], light[2]);
            gl.uniform_3_f32(u("view").as_ref(), view_dir[0], view_dir[1], view_dir[2]);
            gl.uniform_3_f32(u("camR").as_ref(), cam.0[0], cam.0[1], cam.0[2]);
            gl.uniform_3_f32(u("camU").as_ref(), cam.1[0], cam.1[1], cam.1[2]);
            gl.uniform_1_i32(u("tex").as_ref(), 0);
            gl.uniform_1_i32(u("shadeTex").as_ref(), 1);
            gl.uniform_1_i32(u("sphere").as_ref(), 2);
            for pass in [false, true] {
                for (k, gp) in self.prims.iter().enumerate() {
                    let mat = &m.materials[gp.material.min(m.materials.len().saturating_sub(1))];
                    if (mat.alpha == Alpha::Blend) != pass {
                        continue;
                    }
                    if mat.double {
                        gl.disable(glow::CULL_FACE)
                    } else {
                        gl.enable(glow::CULL_FACE);
                        gl.cull_face(glow::BACK)
                    }
                    if pass {
                        gl.enable(glow::BLEND);
                        gl.blend_func(glow::ONE, glow::ONE_MINUS_SRC_ALPHA);
                        gl.depth_mask(false);
                    } else {
                        gl.disable(glow::BLEND);
                        gl.depth_mask(true);
                    }
                    gl.bind_buffer(glow::ARRAY_BUFFER, Some(gp.dyn_vbo));
                    gl.buffer_sub_data_u8_slice(glow::ARRAY_BUFFER, 0, bytes(&verts[k]));
                    let texof = |i: Option<usize>| {
                        i.and_then(|i| self.textures.get(i).copied())
                            .unwrap_or(self.white)
                    };
                    gl.active_texture(glow::TEXTURE1);
                    gl.bind_texture(glow::TEXTURE_2D, Some(texof(mat.shade_image)));
                    gl.active_texture(glow::TEXTURE2);
                    gl.bind_texture(glow::TEXTURE_2D, Some(texof(mat.sphere)));
                    gl.active_texture(glow::TEXTURE0);
                    gl.bind_texture(glow::TEXTURE_2D, Some(texof(mat.image)));
                    gl.uniform_3_f32(
                        u("shadeColor").as_ref(),
                        mat.shade[0],
                        mat.shade[1],
                        mat.shade[2],
                    );
                    let [r, g, b, a] = self.accent;
                    gl.uniform_4_f32(
                        u("pulse").as_ref(),
                        r,
                        g,
                        b,
                        if mat.reactive { a } else { 0. },
                    );
                    gl.uniform_1_f32(u("toony").as_ref(), mat.toony);
                    gl.uniform_1_f32(u("shift").as_ref(), mat.shift);
                    gl.uniform_3_f32(u("rimColor").as_ref(), mat.rim[0], mat.rim[1], mat.rim[2]);
                    gl.uniform_1_f32(u("rimPower").as_ref(), mat.rim_power);
                    gl.uniform_1_f32(u("rimLift").as_ref(), mat.rim_lift);
                    gl.uniform_1_i32(u("hasSphere").as_ref(), mat.sphere.is_some() as i32);
                    gl.uniform_1_f32(u("indirect").as_ref(), mat.indirect);
                    gl.uniform_4_f32(
                        u("color").as_ref(),
                        mat.color[0],
                        mat.color[1],
                        mat.color[2],
                        mat.color[3],
                    );
                    gl.uniform_1_f32(u("cutoff").as_ref(), mat.cutoff);
                    gl.uniform_1_i32(
                        u("mode").as_ref(),
                        match mat.alpha {
                            Alpha::Opaque => 0,
                            Alpha::Mask => 1,
                            Alpha::Blend => 2,
                        },
                    );
                    gl.bind_vertex_array(Some(gp.vao));
                    gl.draw_elements(glow::TRIANGLES, gp.count, glow::UNSIGNED_INT, 0);
                }
            }
            gl.depth_mask(true);
            gl.bind_framebuffer(glow::READ_FRAMEBUFFER, Some(self.msaa_fb));
            gl.bind_framebuffer(glow::DRAW_FRAMEBUFFER, Some(self.out_fb));
            gl.blit_framebuffer(
                0,
                0,
                self.w,
                self.h,
                0,
                0,
                self.w,
                self.h,
                glow::COLOR_BUFFER_BIT,
                glow::NEAREST,
            );
            gl.bind_framebuffer(glow::READ_FRAMEBUFFER, Some(self.out_fb));
            let mut px = vec![0u8; (self.w * self.h * 4) as usize];
            gl.read_pixels(
                0,
                0,
                self.w,
                self.h,
                glow::RGBA,
                glow::UNSIGNED_BYTE,
                glow::PixelPackData::Slice(Some(&mut px)),
            );
            let row = (self.w * 4) as usize;
            let mut flipped = vec![0u8; px.len()];
            for y in 0..self.h as usize {
                flipped[y * row..(y + 1) * row].copy_from_slice(
                    &px[(self.h as usize - 1 - y) * row..(self.h as usize - y) * row],
                );
            }
            flipped
        }
    }

    pub fn prims(&self) -> &[GPrim] {
        &self.prims
    }
}

fn bytes<T>(v: &[T]) -> &[u8] {
    unsafe { std::slice::from_raw_parts(v.as_ptr() as *const u8, std::mem::size_of_val(v)) }
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;

    #[test]
    fn prefer_the_session_but_preserve_driver_overrides_and_headless_mode() {
        let pick = |keys: &[&str]| session_platform(|k| keys.contains(&k));
        assert_eq!(pick(&["DISPLAY", "WAYLAND_DISPLAY"]), Some(0x31D8));
        assert_eq!(pick(&["DISPLAY"]), Some(0x31D5));
        assert_eq!(pick(&[]), None);
        for key in ["EGL_PLATFORM", "LIBGL_ALWAYS_SOFTWARE", "GALLIUM_DRIVER"] {
            assert_eq!(pick(&["WAYLAND_DISPLAY", "DISPLAY", key]), None);
        }
    }

    #[test]
    #[ignore = "Needs a real session and ELYSIUM_TEST_AVATAR_RENDERER from its native EGL platform"]
    fn session_renderer() {
        let expected = std::env::var("ELYSIUM_TEST_AVATAR_RENDERER").unwrap();
        assert!(!expected.is_empty());
        let (gl, _platform) = create_context().unwrap();
        let actual = unsafe { gl.get_parameter_string(glow::RENDERER) };
        assert!(
            actual.contains(&expected),
            "expected {expected}, got {actual}"
        );
    }
}
