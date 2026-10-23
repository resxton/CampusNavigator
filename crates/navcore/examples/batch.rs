//! Пакетный запуск для сверки с эталоном: `batch <exports.json> <queries.json>` печатает JSON-массив ответов
//! (`{"ok": <route>}` или `{"error": "<code>"}`) в порядке запросов.

use navcore::{Engine, NavError};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: batch <exports.json> <queries.json>");
        std::process::exit(2);
    }
    let engine = Engine::from_json(&std::fs::read_to_string(&args[1]).expect("exports")).expect("exports json");
    let queries: Vec<serde_json::Value> = serde_json::from_str(&std::fs::read_to_string(&args[2]).expect("queries")).expect("queries json");
    let out: Vec<serde_json::Value> = queries
        .iter()
        .map(|q| match engine.route_json(&q.to_string()) {
            Ok(r) => serde_json::json!({"ok": serde_json::from_str::<serde_json::Value>(&r).unwrap()}),
            Err(NavError::Route(e)) => serde_json::json!({"error": e.code()}),
            Err(e) => serde_json::json!({"error": format!("{e}")}),
        })
        .collect();
    println!("{}", serde_json::to_string(&out).unwrap());
}
