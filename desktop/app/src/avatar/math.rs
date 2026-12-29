
pub type V3 = [f32; 3];
pub type Q = [f32; 4]; // x, y, z, w
pub type M4 = [f32; 16]; // Column order

pub const ID: M4 = [
    1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.,
];

pub fn mul(a: &M4, b: &M4) -> M4 {
    let mut r = [0.0; 16];
    for c in 0..4 {
        for row in 0..4 {
            r[c * 4 + row] = (0..4).map(|k| a[k * 4 + row] * b[c * 4 + k]).sum();
        }
    }
    r
}

pub fn trs(t: V3, q: Q, s: V3) -> M4 {
    let [x, y, z, w] = q;
    let (xx, yy, zz) = (x * x, y * y, z * z);
    let (xy, xz, yz, wx, wy, wz) = (x * y, x * z, y * z, w * x, w * y, w * z);
    [
        (1. - 2. * (yy + zz)) * s[0],
        2. * (xy + wz) * s[0],
        2. * (xz - wy) * s[0],
        0.,
        2. * (xy - wz) * s[1],
        (1. - 2. * (xx + zz)) * s[1],
        2. * (yz + wx) * s[1],
        0.,
        2. * (xz + wy) * s[2],
        2. * (yz - wx) * s[2],
        (1. - 2. * (xx + yy)) * s[2],
        0.,
        t[0],
        t[1],
        t[2],
        1.,
    ]
}

pub fn qmul(a: Q, b: Q) -> Q {
    [
        a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
        a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
        a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
        a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2],
    ]
}

pub fn euler(x: f32, y: f32, z: f32) -> Q {
    let (c1, s1) = ((x / 2.).cos(), (x / 2.).sin());
    let (c2, s2) = ((y / 2.).cos(), (y / 2.).sin());
    let (c3, s3) = ((z / 2.).cos(), (z / 2.).sin());
    [
        s1 * c2 * c3 + c1 * s2 * s3,
        c1 * s2 * c3 - s1 * c2 * s3,
        c1 * c2 * s3 + s1 * s2 * c3,
        c1 * c2 * c3 - s1 * s2 * s3,
    ]
}

pub fn point(m: &M4, p: V3) -> V3 {
    [
        m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12],
        m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13],
        m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14],
    ]
}

pub fn dir(m: &M4, p: V3) -> V3 {
    [
        m[0] * p[0] + m[4] * p[1] + m[8] * p[2],
        m[1] * p[0] + m[5] * p[1] + m[9] * p[2],
        m[2] * p[0] + m[6] * p[1] + m[10] * p[2],
    ]
}

pub fn perspective(fovy: f32, aspect: f32, near: f32, far: f32) -> M4 {
    let f = 1.0 / (fovy / 2.0).tan();
    [
        f / aspect,
        0.,
        0.,
        0.,
        0.,
        f,
        0.,
        0.,
        0.,
        0.,
        (far + near) / (near - far),
        -1.,
        0.,
        0.,
        2. * far * near / (near - far),
        0.,
    ]
}

fn sub(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

fn cross(a: V3, b: V3) -> V3 {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

fn norm(a: V3) -> V3 {
    let l = (a[0] * a[0] + a[1] * a[1] + a[2] * a[2]).sqrt().max(1e-8);
    [a[0] / l, a[1] / l, a[2] / l]
}

fn dot(a: V3, b: V3) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

pub fn look_at(eye: V3, target: V3, up: V3) -> M4 {
    let f = norm(sub(target, eye));
    let s = norm(cross(f, up));
    let u = cross(s, f);
    [
        s[0],
        u[0],
        -f[0],
        0.,
        s[1],
        u[1],
        -f[1],
        0.,
        s[2],
        u[2],
        -f[2],
        0.,
        -dot(s, eye),
        -dot(u, eye),
        dot(f, eye),
        1.,
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn trs_identity_and_mul() {
        let m = trs([1., 2., 3.], [0., 0., 0., 1.], [1., 1., 1.]);
        assert_eq!(point(&m, [0., 0., 0.]), [1., 2., 3.]);
        let r = mul(&ID, &m);
        assert_eq!(r, m);
    }

    #[test]
    fn euler_z_quarter() {
        let q = euler(0., 0., std::f32::consts::FRAC_PI_2);
        let m = trs([0.; 3], q, [1.; 3]);
        let p = point(&m, [1., 0., 0.]);
        assert!((p[0]).abs() < 1e-5 && (p[1] - 1.).abs() < 1e-5);
    }
}
