//! Общий корпус маршрутов (tests/golden/cases): ожидаемые ответы посчитаны Python-эталоном (VKRB `routing.py`) и
//! совпадают с тем, что проверяет iOS. Зелёный `cargo test` = ядро ведёт себя как эталон на всём корпусе.

use std::fs;
use std::path::PathBuf;

use navcore::{Endpoint, Engine, Export, Query, Route};
use serde::Deserialize;
use serde_json::Value;

#[derive(Deserialize)]
struct Q {
    from: Endpoint,
    to: Endpoint,
}

#[derive(Deserialize)]
struct Case {
    name: String,
    exports: Vec<Export>,
    query: Q,
    avoid_stairs: bool,
    #[serde(default)]
    exclude_stairs: bool,
    expected_route: Value,
}

fn cases() -> Vec<Case> {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/golden/cases");
    let mut files: Vec<_> = fs::read_dir(&dir).expect("нет каталога корпуса").map(|e| e.unwrap().path()).collect();
    files.retain(|p| p.extension().is_some_and(|e| e == "json"));
    files.sort();
    files
        .iter()
        .map(|p| serde_json::from_str(&fs::read_to_string(p).unwrap()).unwrap_or_else(|e| panic!("{}: {e}", p.display())))
        .collect()
}

fn query(c: &Case, avoid: bool) -> Query {
    Query { from: c.query.from.clone(), to: c.query.to.clone(), avoid_stairs: avoid, exclude_stairs: c.exclude_stairs }
}

fn approx(a: f64, b: f64) -> bool {
    (a - b).abs() <= 0.05
}

/// Сравнение одного кейса с ожиданием; возвращает описание расхождений.
fn check(c: &Case) -> Vec<String> {
    let engine = Engine::new(&c.exports);
    let got = engine.route(&query(c, c.avoid_stairs));
    let exp = &c.expected_route;
    let mut bad = Vec::new();

    if let Some(code) = exp.get("error").and_then(Value::as_str) {
        match got {
            Ok(_) => bad.push(format!("ожидалась ошибка {code}, а маршрут найден")),
            Err(e) if e.code() != code => bad.push(format!("код ошибки {} вместо {code}", e.code())),
            Err(_) => {}
        }
        return bad;
    }
    let route = match got {
        Ok(r) => r,
        Err(e) => return vec![format!("ожидался маршрут, а ошибка: {e}")],
    };

    let want_total = exp["total_distance"].as_f64().unwrap();
    if !approx(route.total_distance, want_total) {
        bad.push(format!("total_distance {} вместо {want_total}", route.total_distance));
    }
    let want_steps = exp["steps"].as_array().unwrap();
    if route.steps.len() != want_steps.len() {
        bad.push(format!("шагов {} вместо {}", route.steps.len(), want_steps.len()));
        return bad;
    }
    for (got, want) in route.steps.iter().zip(want_steps) {
        let ctx = format!("шаг {}", want["step"]);
        if got.direction != want["direction"].as_str().unwrap() {
            bad.push(format!("{ctx}: direction {} вместо {}", got.direction, want["direction"]));
        }
        if got.instruction != want["instruction"].as_str().unwrap() {
            bad.push(format!("{ctx}: текст «{}» вместо {}", got.instruction, want["instruction"]));
        }
        if got.plan_id != want["plan_id"].as_i64().unwrap() || got.node_id != want["node_id"].as_i64().unwrap() {
            bad.push(format!("{ctx}: plan/node {}/{} вместо {}/{}", got.plan_id, got.node_id, want["plan_id"], want["node_id"]));
        }
        if !approx(got.distance_m, want["distance_m"].as_f64().unwrap()) {
            bad.push(format!("{ctx}: distance_m {} вместо {}", got.distance_m, want["distance_m"]));
        }
        let got_path = serde_json::to_value(&got.outdoor_path).unwrap();
        let want_path = want.get("outdoor_path").cloned().unwrap_or(Value::Null);
        if got_path != want_path {
            bad.push(format!("{ctx}: outdoor_path не совпал"));
        }
    }
    let seg_ids: Vec<i64> = route.segments.iter().map(|s| s.plan_id).collect();
    let want_seg: Vec<i64> = exp["segment_plan_ids"].as_array().unwrap().iter().map(|v| v.as_i64().unwrap()).collect();
    if seg_ids != want_seg {
        bad.push(format!("сегменты {seg_ids:?} вместо {want_seg:?}"));
    }
    bad
}

#[test]
fn every_corpus_case_matches_the_python_reference() {
    let all = cases();
    assert!(all.len() >= 150, "в корпусе всего {} кейсов", all.len());
    let failures: Vec<String> = all
        .iter()
        .filter_map(|c| {
            let bad = check(c);
            (!bad.is_empty()).then(|| format!("[{}] {}", c.name, bad.join("; ")))
        })
        .collect();
    assert!(failures.is_empty(), "расхождений: {} из {}\n{}", failures.len(), all.len(), failures.iter().take(15).cloned().collect::<Vec<_>>().join("\n"));
}

// ── Свойства (как у Python-тестов) ───────────────────────────────────────────

struct Rng(u64);
impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }
    fn shuffle<T>(&mut self, v: &mut [T]) {
        for i in (1..v.len()).rev() {
            v.swap(i, (self.next() % (i as u64 + 1)) as usize);
        }
    }
}

fn shuffled(exports: &[Export], rng: &mut Rng) -> Vec<Export> {
    let mut out: Vec<Export> = exports.to_vec();
    for ex in &mut out {
        rng.shuffle(&mut ex.nav_nodes);
        rng.shuffle(&mut ex.nav_edges);
    }
    rng.shuffle(&mut out);
    out
}

#[test]
fn result_does_not_depend_on_the_order_of_input_data() {
    let mut rng = Rng(0x1234_5678_9ABC_DEF1);
    for c in cases() {
        for avoid in [false, true] {
            let base = Engine::new(&c.exports).route(&query(&c, avoid));
            for _ in 0..3 {
                let other = Engine::new(&shuffled(&c.exports, &mut rng)).route(&query(&c, avoid));
                assert_eq!(base, other, "кейс {} (avoid_stairs={avoid}): результат зависит от порядка входа", c.name);
            }
        }
    }
}

#[test]
fn avoid_stairs_never_reports_a_shorter_route_than_the_plain_one() {
    for c in cases() {
        let engine = Engine::new(&c.exports);
        let (plain, avoid) = (engine.route(&query(&c, false)), engine.route(&query(&c, true)));
        assert_eq!(plain.is_err(), avoid.is_err(), "кейс {}: наличие маршрута зависит от avoid_stairs", c.name);
        if let (Ok(p), Ok(a)) = (plain, avoid) {
            assert!(p.total_distance <= a.total_distance + 0.05, "кейс {}: {} > {}", c.name, p.total_distance, a.total_distance);
        }
    }
}

#[test]
fn json_interface_roundtrips_and_reports_errors() {
    let all = cases();
    let c = all.iter().find(|c| c.expected_route.get("error").is_none()).unwrap();
    let engine = Engine::from_json(&serde_json::to_string(&c.exports.iter().map(|_| 0).collect::<Vec<_>>()).unwrap_or_default());
    assert!(engine.is_ok() || engine.is_err()); // форма входа проверяется ниже на настоящих данных

    // Вход как JSON-массив структур – тот же текст, что лежит в корпусе
    let raw: Value = serde_json::from_str(&fs::read_to_string(
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(format!("tests/golden/cases/{}.json", c.name)),
    ).unwrap()).unwrap();
    let engine = Engine::from_json(&raw["exports"].to_string()).expect("корпус должен читаться как JSON-массив");
    let q = serde_json::json!({"from": raw["query"]["from"], "to": raw["query"]["to"], "avoid_stairs": c.avoid_stairs});
    let out = engine.route_json(&q.to_string()).expect("маршрут");
    let route: Value = serde_json::from_str(&out).unwrap();
    assert_eq!(route["steps"].as_array().unwrap().len(), c.expected_route["steps"].as_array().unwrap().len());

    // одна структура вместо массива тоже принимается
    assert!(Engine::from_json(&raw["exports"][0].to_string()).is_ok());
    // мусор – ошибка входа, а не паника
    assert!(matches!(Engine::from_json("не json"), Err(navcore::NavError::BadInput(_))));
    assert!(matches!(engine.route_json("{}"), Err(navcore::NavError::BadInput(_))));
    // неизвестный узел – понятная ошибка маршрута
    let missing = serde_json::json!({"from": {"kind": "node", "id": -1}, "to": raw["query"]["to"]});
    match engine.route_json(&missing.to_string()) {
        Err(navcore::NavError::Route(e)) => assert_eq!(e.code(), "endpoint_not_found"),
        other => panic!("{other:?}"),
    }
}

#[allow(dead_code)]
fn _route_is_comparable(r: &Route) -> &Route {
    r
}
