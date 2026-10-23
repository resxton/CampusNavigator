# navcore

Ядро маршрутизации навигатора МГТУ на Rust: граф, Дейкстра, шаги маршрута с русскими текстами, сегменты по планам.
Граница ядра — JSON: на входе экспорты структур (формат `/mobile/offline/export`) и запрос, на выходе маршрут.

    cargo test                      # 160 кейсов общего корпуса + свойства (порядок входа, avoid_stairs, оракул Дейкстры)
    cargo run --release --example batch -- exports.json queries.json

Корпус `crates/navcore/tests/golden/cases` — копия корпуса VKRB (эталон — Python `routing.py`). Менять поведение маршрутов
можно только вместе с корпусом. Привязки (PyO3 для сервера, UniFFI для iOS/Android, wasm для веба) — отдельными крейтами.
