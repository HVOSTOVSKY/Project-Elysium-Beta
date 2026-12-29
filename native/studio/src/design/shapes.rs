//! Shapes — design.
pub const SHAPES: [(&str, &str, &str, bool); 18] = [
    ("triangle", "Треугольник", "M50 4 L96 92 L4 92 Z", false),
    (
        "right",
        "Прямоугольный треугольник",
        "M4 4 L96 96 L4 96 Z",
        false,
    ),
    ("diamond", "Ромб", "M50 2 L98 50 L50 98 L2 50 Z", false),
    (
        "pentagon",
        "Пятиугольник",
        "M50 3 L97 37 L79 95 L21 95 L3 37 Z",
        false,
    ),
    (
        "hexagon",
        "Шестиугольник",
        "M25 5 L75 5 L98 50 L75 95 L25 95 L2 50 Z",
        false,
    ),
    (
        "arrow",
        "Стрелка",
        "M2 35 L58 35 L58 12 L98 50 L58 88 L58 65 L2 65 Z",
        false,
    ),
    (
        "arrow2",
        "Двойная стрелка",
        "M2 50 L28 18 L28 36 L72 36 L72 18 L98 50 L72 82 L72 64 L28 64 L28 82 Z",
        false,
    ),
    (
        "chevron",
        "Шеврон",
        "M4 8 L60 8 L96 50 L60 92 L4 92 L40 50 Z",
        false,
    ),
    (
        "plus",
        "Крест",
        "M36 4 L64 4 L64 36 L96 36 L96 64 L64 64 L64 96 L36 96 L36 64 L4 64 L4 36 L36 36 Z",
        false,
    ),
    (
        "heart",
        "Сердце",
        "M50 92 C20 70 2 52 2 30 C2 14 14 4 28 4 C38 4 46 10 50 18 C54 10 62 4 72 4 C86 4 98 14 98 30 C98 52 80 70 50 92 Z",
        false,
    ),
    (
        "bubble",
        "Облачко речи",
        "M14 6 L86 6 C93 6 98 11 98 18 L98 62 C98 69 93 74 86 74 L42 74 L20 96 L24 74 L14 74 C7 74 2 69 2 62 L2 18 C2 11 7 6 14 6 Z",
        false,
    ),
    (
        "ring",
        "Кольцо",
        "M50 2 A48 48 0 1 1 49.99 2 Z M50 26 A24 24 0 1 0 50.01 26 Z",
        true,
    ),
    (
        "drop",
        "Капля",
        "M50 2 C50 2 86 44 86 64 C86 84 70 98 50 98 C30 98 14 84 14 64 C14 44 50 2 50 2 Z",
        false,
    ),
    (
        "moon",
        "Полумесяц",
        "M62 2 A48 48 0 1 0 98 70 A38 38 0 1 1 62 2 Z",
        false,
    ),
    (
        "cloud",
        "Облако",
        "M26 86 C12 86 2 76 2 63 C2 51 11 42 23 41 C24 24 37 12 53 12 C67 12 78 21 82 34 C92 36 98 45 98 56 C98 73 86 86 70 86 Z",
        false,
    ),
    (
        "burst",
        "Вспышка",
        "M50 0 L59 30 L85 15 L70 41 L100 50 L70 59 L85 85 L59 70 L50 100 L41 70 L15 85 L30 59 L0 50 L30 41 L15 15 L41 30 Z",
        false,
    ),
    (
        "frame",
        "Рамка",
        "M2 2 L98 2 L98 98 L2 98 Z M16 16 L16 84 L84 84 L84 16 Z",
        true,
    ),
    (
        "tag",
        "Ярлык",
        "M2 20 L66 20 L98 50 L66 80 L2 80 Z M70 44 A6 6 0 1 0 70.01 44 Z",
        true,
    ),
];

pub fn get(key: &str) -> Option<(&'static str, &'static str, bool)> {
    SHAPES.iter().find(|s| s.0 == key).map(|s| (s.1, s.2, s.3))
}

#[cfg(test)]
mod tests {
    use super::*;
    use kurbo::Shape;

    #[test]
    fn every_shape_parses_inside_its_box() {
        for (key, _, d, _) in SHAPES {
            let p = kurbo::BezPath::from_svg(d).unwrap_or_else(|e| panic!("{key}: {e:?}"));
            let b = p.bounding_box();
            assert!(
                b.x0 >= -0.5 && b.y0 >= -0.5 && b.x1 <= 100.5 && b.y1 <= 100.5,
                "{key}: {b:?}"
            );
            assert!(
                b.width() > 50.0 && b.height() > 40.0,
                "{key} слишком мал: {b:?}"
            );
        }
        assert!(get("heart").is_some() && get("нет").is_none());
    }
}
