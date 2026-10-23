//! Мелкие функции, повторяющие поведение Python-эталона (`round`, `math.*`, `re.search`).

/// Python `round(x, 1)`: ближайшая десятая ТОЧНОГО двоичного значения (а не `x * 10`), на точной «середине» к чётному.
/// Форматирование Rust с точностью `{:.1}` делает то же самое (точное десятичное разложение, ties-to-even).
pub fn round1(x: f64) -> f64 {
    if !x.is_finite() {
        return x;
    }
    format!("{x:.1}").parse().unwrap_or(x)
}

/// Python 3.12 `sum()` для float: суммирование с компенсацией (Нюмайер), результат иногда отличается от
/// простой суммы на последний бит, а после округления до 0.1 — на целую десятую.
pub fn py_sum(values: impl IntoIterator<Item = f64>) -> f64 {
    let (mut sum, mut comp) = (0.0f64, 0.0f64);
    for x in values {
        let t = sum + x;
        if t.is_finite() {
            if sum.abs() >= x.abs() {
                comp += (sum - t) + x;
            } else {
                comp += (x - t) + sum;
            }
        }
        sum = t;
    }
    if comp != 0.0 && (sum + comp).is_finite() { sum + comp } else { sum }
}

/// Python `round(x)` для целого результата: на середине к чётному (0.5 → 0, 1.5 → 2, 2.5 → 2).
pub fn round_int(x: f64) -> i64 {
    x.round_ties_even() as i64
}

/// Python `int(re.search(r"\d+", name).group())` или 0.
pub fn floor_number(name: &str) -> i64 {
    let digits: String = name
        .chars()
        .skip_while(|c| !c.is_ascii_digit())
        .take_while(|c| c.is_ascii_digit())
        .collect();
    digits.parse().unwrap_or(0)
}

/// Расстояние по большому кругу в метрах (как в Python: радиус 6 371 000 м).
pub fn haversine_m(lat1: f64, lon1: f64, lat2: f64, lon2: f64) -> f64 {
    let (lat1, lon1) = (lat1.to_radians(), lon1.to_radians());
    let (lat2, lon2) = (lat2.to_radians(), lon2.to_radians());
    let (dlat, dlon) = (lat2 - lat1, lon2 - lon1);
    let ha = (dlat / 2.0).sin().powi(2) + lat1.cos() * lat2.cos() * (dlon / 2.0).sin().powi(2);
    12_742_000.0 * ha.sqrt().asin()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round1_matches_python_round() {
        // значения, проверенные в CPython: round(0.15, 1) = 0.1 (0.15 в двоичном чуть меньше), round(0.25, 1) = 0.2 (середина → чётное),
        // round(2.675, 2) здесь не нужен, но 0.35 → 0.3 (0.35 в двоичном 0.34999…)
        assert_eq!(round1(0.15), 0.1);
        assert_eq!(round1(0.25), 0.2);
        assert_eq!(round1(0.35), 0.3);
        assert_eq!(round1(0.45), 0.5);
        assert_eq!(round1(13.95), 13.9); // 13.95 в двоичном чуть меньше: как в CPython
        assert_eq!(round1(155.84999), 155.8);
        assert_eq!(round1(0.0), 0.0);
        assert!(round1(f64::INFINITY).is_infinite());
    }

    #[test]
    fn py_sum_is_compensated_like_python() {
        // sum([0.1]*10) в Python 3.12 = 1.0 (простая сумма даёт 0.9999999999999999)
        assert_eq!(py_sum(std::iter::repeat(0.1).take(10)), 1.0);
        assert_eq!(py_sum([]), 0.0);
        assert_eq!(py_sum([1e100, 1.0, -1e100]), 1.0);
    }

    #[test]
    fn round_int_is_half_to_even() {
        assert_eq!(round_int(0.5), 0);
        assert_eq!(round_int(1.5), 2);
        assert_eq!(round_int(2.5), 2);
        assert_eq!(round_int(100.5), 100);
        assert_eq!(round_int(212.49), 212);
        assert_eq!(round_int(-0.5), 0);
    }

    #[test]
    fn floor_number_takes_the_first_digit_run() {
        assert_eq!(floor_number("9 этаж"), 9);
        assert_eq!(floor_number("Этаж 12"), 12);
        assert_eq!(floor_number("подвал"), 0);
        assert_eq!(floor_number("1 этаж (мезонин 2)"), 1);
        assert_eq!(floor_number(""), 0);
    }

    #[test]
    fn haversine_is_close_to_known_distance() {
        // 0.001° по широте ≈ 111.19 м
        let d = haversine_m(55.0, 37.0, 55.001, 37.0);
        assert!((d - 111.19).abs() < 0.05, "{d}");
        assert_eq!(haversine_m(55.0, 37.0, 55.0, 37.0), 0.0);
    }
}
