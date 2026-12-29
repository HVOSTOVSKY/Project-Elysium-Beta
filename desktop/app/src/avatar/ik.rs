use super::math::{Q, V3, qmul};

fn unit(v: V3) -> V3 {
    let length = v.iter().map(|x| x * x).sum::<f32>().sqrt().max(1e-8);
    v.map(|x| x / length)
}
fn dot(a: V3, b: V3) -> f32 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}
fn cross(a: V3, b: V3) -> V3 {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}
fn scale(v: V3, k: f32) -> V3 {
    v.map(|x| x * k)
}
fn add(a: V3, b: V3) -> V3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}
fn sub(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
fn distance(a: V3, b: V3) -> f32 {
    sub(a, b).iter().map(|x| x * x).sum::<f32>().sqrt()
}
fn inverse(q: Q) -> Q {
    [-q[0], -q[1], -q[2], q[3]]
}

fn between(a: V3, b: V3) -> Q {
    let (a, b) = (unit(a), unit(b));
    let c = cross(a, b);
    let d = dot(a, b).clamp(-1.0, 1.0);
    if d < -0.9999 {
        let axis = if a[0].abs() < 0.8 {
            unit([1.0, 0.0, 0.0])
        } else {
            unit([0.0, 1.0, 0.0])
        };
        return [axis[0], axis[1], axis[2], 0.0];
    }
    let q = [c[0], c[1], c[2], 1.0 + d];
    let length = q.iter().map(|x| x * x).sum::<f32>().sqrt().max(1e-8);
    q.map(|x| x / length)
}
fn rotate(q: Q, v: V3) -> V3 {
    let u = [q[0], q[1], q[2]];
    add(
        add(scale(u, 2.0 * dot(u, v)), scale(v, q[3] * q[3] - dot(u, u))),
        scale(cross(u, v), 2.0 * q[3]),
    )
}
fn local_delta(rest: Q, world: Q) -> Q {
    qmul(qmul(inverse(rest), world), rest)
}

pub struct Arm {
    rest_upper: Q,
    rest_lower: Q,
    upper_dir: V3,
    lower_dir: V3,
    target: V3,
    pole: V3,
    lengths: (f32, f32),
}

impl Arm {
    pub fn new(rest_upper: Q, rest_lower: Q, upper: V3, lower: V3, hand: V3, outward: f32) -> Self {
        let upper_dir = sub(lower, upper);
        let lower_dir = sub(hand, lower);
        let lengths = (distance(upper, lower), distance(lower, hand));
        let reach = lengths.0 + lengths.1;
        Self {
            rest_upper,
            rest_lower,
            upper_dir,
            lower_dir,
            lengths,
            target: [outward * 0.018 - upper[0], -reach * 0.64, reach * 0.40],
            pole: [outward * 0.60, -0.85, -0.28],
        }
    }

    pub fn solve(&self) -> (Q, Q) {
        arm(
            self.rest_upper,
            self.rest_lower,
            unit(self.upper_dir),
            unit(self.lower_dir),
            self.target,
            self.pole,
            self.lengths,
        )
    }
}

fn arm(
    rest_upper: Q,
    rest_lower: Q,
    upper_dir: V3,
    lower_dir: V3,
    target: V3,
    pole: V3,
    lengths: (f32, f32),
) -> (Q, Q) {
    let (l1, l2) = lengths;
    let direction = unit(target);
    let distance = target
        .iter()
        .map(|x| x * x)
        .sum::<f32>()
        .sqrt()
        .clamp(0.04, l1 + l2 - 0.001);
    let along = (l1 * l1 - l2 * l2 + distance * distance) / (2.0 * distance);
    let bent_pole = unit(sub(pole, scale(direction, dot(pole, direction))));
    let elbow = add(
        scale(direction, along),
        scale(bent_pole, (l1 * l1 - along * along).max(0.0).sqrt()),
    );
    let upper_world = between(upper_dir, elbow);
    let lower_world = qmul(
        between(rotate(upper_world, lower_dir), sub(target, elbow)),
        upper_world,
    );
    (
        local_delta(rest_upper, upper_world),
        local_delta(rest_lower, lower_world),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clasp_reaches_the_wrist_goal_without_stretching() {
        let rest = [0.0, 0.0, 0.0, 1.0];
        let arm = Arm::new(
            rest,
            rest,
            [0.15, 1.3, 0.0],
            [0.405, 1.3, 0.0],
            [0.635, 1.3, 0.0],
            1.0,
        );
        let (upper, lower) = arm.solve();
        let upper_world = qmul(qmul(rest, upper), inverse(rest));
        let lower_world = qmul(qmul(rest, lower), inverse(rest));
        let elbow = scale(rotate(upper_world, unit(arm.upper_dir)), arm.lengths.0);
        let wrist = add(
            elbow,
            scale(rotate(lower_world, unit(arm.lower_dir)), arm.lengths.1),
        );
        for (got, want) in wrist.into_iter().zip(arm.target) {
            assert!(
                (got - want).abs() < 0.001,
                "wrist={wrist:?}, target={:?}",
                arm.target
            );
        }
        assert!(arm.target[0] < 0.0, "левая ладонь должна идти к центру");
    }

    #[test]
    fn rotated_rest_pose_keeps_the_same_world_solution() {
        let rest = [0.0, 0.0, 0.38268343, 0.9238795];
        let arm = Arm::new(
            rest,
            rest,
            [0.15, 1.3, 0.0],
            [0.405, 1.3, 0.0],
            [0.635, 1.3, 0.0],
            1.0,
        );
        let (upper, lower) = arm.solve();
        let upper_world = qmul(qmul(rest, upper), inverse(rest));
        let lower_world = qmul(qmul(rest, lower), inverse(rest));
        let wrist = add(
            scale(rotate(upper_world, unit(arm.upper_dir)), arm.lengths.0),
            scale(rotate(lower_world, unit(arm.lower_dir)), arm.lengths.1),
        );
        for (got, want) in wrist.into_iter().zip(arm.target) {
            assert!(
                (got - want).abs() < 0.001,
                "wrist={wrist:?}, target={:?}",
                arm.target
            );
        }
    }

    #[test]
    fn opposite_direction_does_not_produce_nan() {
        let q = between([1.0, 0.0, 0.0], [-1.0, 0.0, 0.0]);
        assert!(q.iter().all(|v| v.is_finite()));
        assert_eq!(q[3].abs(), 0.0);
    }
}
