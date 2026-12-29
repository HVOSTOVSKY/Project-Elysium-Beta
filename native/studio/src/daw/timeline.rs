//! Timeline — DAW.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(super) struct Span {
    pub start: f64,
    pub end: f64,
}

impl Span {
    pub fn between(a: f64, b: f64) -> Option<Self> {
        if !a.is_finite() || !b.is_finite() {
            return None;
        }
        let start = a.min(b).max(0.0);
        let end = a.max(b);
        (end - start >= 1.0 / 16.0).then_some(Self { start, end })
    }

    pub fn contains(self, beat: f64) -> bool {
        self.start <= beat && beat < self.end
    }

    pub fn pair(self) -> (f64, f64) {
        (self.start, self.end)
    }
}

#[derive(Default)]
pub(super) struct Selection {
    pub span: Option<Span>,
    pub loop_on: bool,
    anchor: Option<f64>,
    drag: Option<f64>,
}

impl Selection {
    pub fn begin(&mut self, beat: f64) {
        self.anchor = Some(beat);
        self.drag = Some(beat);
    }

    pub fn drag(&mut self, beat: f64) {
        if self.anchor.is_some() {
            self.drag = Some(beat);
        }
    }

    pub fn finish(&mut self, beat: f64) -> Option<Span> {
        let start = self.anchor.take();
        self.drag = None;
        let span = Span::between(start?, beat)?;
        self.span = Some(span);
        self.loop_on = true;
        Some(span)
    }

    pub fn cancel_drag(&mut self) {
        self.anchor = None;
        self.drag = None;
    }

    pub fn display(&self) -> Option<Span> {
        if let Some((a, b)) = self.anchor.zip(self.drag) {
            Span::between(a, b)
        } else {
            self.span
        }
    }

    pub fn cycle(&self) -> Option<Span> {
        self.loop_on.then_some(self.span).flatten()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reverse_drag_sets_a_half_open_range_and_clicks_keep_the_old_one() {
        let mut selection = Selection::default();
        selection.begin(16.0);
        selection.drag(8.0);
        assert_eq!(selection.display().unwrap().pair(), (8.0, 16.0));
        assert!(selection.cycle().is_none());
        let span = selection.finish(8.0).unwrap();
        assert!(span.contains(8.0) && !span.contains(16.0));
        selection.begin(9.0);
        assert!(selection.finish(9.0).is_none());
        assert_eq!(selection.cycle(), Some(span));
        selection.begin(0.0);
        selection.cancel_drag();
        assert_eq!(selection.display(), Some(span));
    }
}

pub(super) const MARKER_LIMIT: usize = 128;
pub(super) const MARKER_MAX_BEAT: f64 = 16_384.0;

pub(super) fn markers(piece: &serde_json::Value) -> impl Iterator<Item = (usize, f64, &str)> {
    piece["playlist"]["markers"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
        .take(MARKER_LIMIT)
        .filter_map(|(i, row)| {
            let at = row["beat"].as_f64()?;
            let name = row["name"].as_str()?.trim();
            ((0.0..=MARKER_MAX_BEAT).contains(&at) && !name.is_empty()).then_some((i, at, name))
        })
}

pub(super) fn marker_at(piece: &serde_json::Value, at: f64) -> Option<usize> {
    markers(piece)
        .find(|(_, beat, _)| (at - beat).abs() < 1e-5)
        .map(|(i, _, _)| i)
}

#[cfg(test)]
mod marker_tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn marker_positions_keep_their_saved_index_and_reject_bad_data() {
        let piece = json!({"playlist": {"markers": [
            {"beat": -1, "name": "bad"}, {"beat": 16, "name": "Дроп"},
            {"beat": 0, "name": "Вступление"}, {"beat": 12, "name": " "}
        ]}});
        assert_eq!(
            markers(&piece).collect::<Vec<_>>(),
            vec![(1, 16.0, "Дроп"), (2, 0.0, "Вступление")]
        );
        assert_eq!(marker_at(&piece, 16.0 + f64::EPSILON), Some(1));
        assert_eq!(marker_at(&piece, -1.0), None);
        assert!(markers(&json!({})).next().is_none());
    }
}
