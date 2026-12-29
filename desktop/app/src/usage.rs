
use serde_json::Value;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Memory {
    pub used: f64,
    pub total: f64,
}

impl Memory {
    fn read(total: &Value, free: &Value) -> Option<Self> {
        let (total, free) = (total.as_f64()?, free.as_f64()?);
        (total > 0.0 && (0.0..=total).contains(&free)).then_some(Self {
            used: total - free,
            total,
        })
    }

    pub fn video(runtime: &Value) -> Option<Self> {
        Self::read(&runtime["vram_total_mb"], &runtime["vram_free_mb"])
    }

    pub fn ram(pulse: &Value) -> Option<Self> {
        let ram = &pulse["ram"];
        Self::read(&ram["total_mb"], &ram["free_mb"])
    }

    pub fn fraction(self) -> f64 {
        self.used / self.total
    }

    pub fn label(self) -> String {
        format!("{} / {} ГБ", gb(self.used), gb(self.total))
    }
}

pub fn gb(mb: f64) -> String {
    let text = format!("{:.1}", mb / 1024.0);
    text.trim_end_matches(".0").replace('.', ",")
}

pub fn disk(runtime: &Value) -> Option<(f64, String)> {
    let disk = &runtime["disk"];
    let pct = disk["used_percent"].as_f64()?;
    let free = disk["free_gb"].as_f64()?;
    ((0.0..=100.0).contains(&pct) && free >= 0.0)
        .then(|| (pct / 100.0, format!("свободно {} ГБ", gb(free * 1024.0))))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn missing_or_invalid_is_unavailable() {
        for (total, free) in [(1024, None), (0, Some(0)), (2, Some(3)), (12, Some(-1))] {
            assert_eq!(
                Memory::video(&json!({"vram_total_mb":total,"vram_free_mb":free})),
                None
            );
            assert_eq!(
                Memory::ram(&json!({"ram":{"total_mb":total,"free_mb":free}})),
                None
            );
        }
        assert_eq!(disk(&json!({"disk":{"used_percent":50}})), None);
        assert_eq!(
            disk(&json!({"disk":{"used_percent":101,"free_gb":2}})),
            None
        );
    }

    #[test]
    fn valid_zero_and_full_are_not_missing() {
        let rt = json!({"vram_total_mb":8192,"vram_free_mb":8192,"disk":{"used_percent":100,"free_gb":0}});
        assert_eq!(Memory::video(&rt).unwrap().fraction(), 0.0);
        let ram = Memory::ram(&json!({"ram":{"total_mb":1536,"free_mb":0}})).unwrap();
        assert_eq!(ram.fraction(), 1.0);
        assert_eq!(ram.label(), "1,5 / 1,5 ГБ");
        assert_eq!(disk(&rt), Some((1.0, "свободно 0 ГБ".to_owned())));
    }
}
