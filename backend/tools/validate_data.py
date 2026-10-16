"""
Проверка данных графа без UI: читаемый отчёт серверной валидации (app/services/validation.py).

    python -m tools.validate_data [--database-url URL] [--severity error,warning] [--json]

Без --database-url берётся DATABASE_URL из окружения (как у приложения). Только чтение.
Код возврата: 1, если есть проблемы уровня error, иначе 0.
"""
import argparse
import json
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.services import validation

_LABEL = {"error": "ОШИБКА", "warning": "ПРЕДУПРЕЖДЕНИЕ", "info": "ИНФО"}


def build_report(database_url: str | None, severities: list[str] | None) -> tuple[list[validation.Issue], dict]:
    if database_url:
        engine = create_engine(database_url)
    else:
        from app.db.session import engine
    with sessionmaker(bind=engine)() as db:
        snapshot = validation.load_snapshot(db)
    issues = validation.filter_issues(validation.validate(snapshot), severities=severities)
    return issues, validation.summarize(issues)


def _issue_dict(i: validation.Issue) -> dict:
    d = {k: getattr(i, k) for k in (
        "code", "severity", "message", "hint", "structure_id", "structure_name", "building_name", "plan_id",
        "floor_id", "floor_name", "node_ids", "object_ids", "x", "y")}
    return d


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Серверная валидация данных графа")
    ap.add_argument("--database-url", help="по умолчанию DATABASE_URL приложения")
    ap.add_argument("--severity", help="через запятую: error,warning,info (по умолчанию все)")
    ap.add_argument("--json", action="store_true", help="вывести отчёт в формате API")
    args = ap.parse_args(argv)

    severities = [s.strip() for s in args.severity.split(",") if s.strip()] if args.severity else None
    bad = [s for s in severities or [] if s not in validation.SEVERITY_ORDER]
    if bad:
        ap.error(f"неизвестный уровень: {', '.join(bad)}")
    issues, summary = build_report(args.database_url, severities)

    if args.json:
        print(json.dumps({"generated_at": validation.now_utc().isoformat(), "summary": summary,
                          "issues": [_issue_dict(i) for i in issues]}, ensure_ascii=False, indent=2))
    else:
        for i in issues:
            where = " / ".join(x for x in (i.building_name, i.structure_name, i.floor_name) if x)
            print(f"[{_LABEL[i.severity]}] {i.code}" + (f"  ({where})" if where else ""))
            print(f"    {i.message}")
            if i.hint:
                print(f"    Как исправить: {i.hint}")
            if i.node_ids or i.object_ids:
                print(f"    узлы: {i.node_ids}  помещения: {i.object_ids}")
        print(f"\nИтого: ошибок {summary['error']}, предупреждений {summary['warning']}, информации {summary['info']}")
    return 1 if summary["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
