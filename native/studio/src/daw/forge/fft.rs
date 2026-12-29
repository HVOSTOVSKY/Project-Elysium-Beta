//! Fft — DAW.
use std::f64::consts::PI;

pub fn fft(re: &mut [f64], im: &mut [f64], inverse: bool) {
    let n = re.len();
    debug_assert!(n.is_power_of_two() && im.len() == n);

    let mut j = 0usize;
    for i in 1..n {
        let mut bit = n >> 1;
        while j & bit != 0 {
            j ^= bit;
            bit >>= 1;
        }
        j |= bit;
        if i < j {
            re.swap(i, j);
            im.swap(i, j);
        }
    }
    let sign = if inverse { 1.0 } else { -1.0 };
    let mut len = 2;
    while len <= n {
        let ang = sign * 2.0 * PI / len as f64;
        let (wr, wi) = (ang.cos(), ang.sin());
        for start in (0..n).step_by(len) {
            let (mut cr, mut ci) = (1.0f64, 0.0f64);
            for k in 0..len / 2 {
                let a = start + k;
                let b = a + len / 2;
                let tr = re[b] * cr - im[b] * ci;
                let ti = re[b] * ci + im[b] * cr;
                re[b] = re[a] - tr;
                im[b] = im[a] - ti;
                re[a] += tr;
                im[a] += ti;
                let nr = cr * wr - ci * wi;
                ci = cr * wi + ci * wr;
                cr = nr;
            }
        }
        len <<= 1;
    }
    if inverse {
        let k = 1.0 / n as f64;
        for i in 0..n {
            re[i] *= k;
            im[i] *= k;
        }
    }
}

#[cfg(test)]
pub fn spectrum(wave: &[f64]) -> (Vec<f64>, Vec<f64>) {
    let n = wave.len();
    let mut re = wave.to_vec();
    let mut im = vec![0.0; n];
    fft(&mut re, &mut im, false);
    (re, im)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_and_sine_bin() {
        let n = 64;
        let wave: Vec<f64> = (0..n)
            .map(|i| (2.0 * PI * 3.0 * i as f64 / n as f64).sin())
            .collect();
        let (mut re, mut im) = spectrum(&wave);

        let mag = |k: usize| (re[k] * re[k] + im[k] * im[k]).sqrt();
        assert!(mag(3) > 30.0 && mag(2) < 1e-9 && mag(4) < 1e-9);
        fft(&mut re, &mut im, true);
        for i in 0..n {
            assert!((re[i] - wave[i]).abs() < 1e-9);
        }
    }
}
