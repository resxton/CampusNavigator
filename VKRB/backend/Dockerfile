# Этап 1: Rust-ядро маршрутизации (репозиторий navcore, передаётся как дополнительный контекст сборки compose)
FROM python:3.12-slim AS navcore-build
RUN apt-get update && apt-get install -y --no-install-recommends curl build-essential ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
ENV PATH="/root/.cargo/bin:${PATH}"
RUN pip install --no-cache-dir "maturin>=1.5,<2"
COPY --from=navcore . /navcore
RUN cd /navcore/crates/navcore-py && maturin build --release -o /wheels

# Этап 2: сервер
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --from=navcore-build /wheels /wheels
RUN pip install --no-cache-dir /wheels/navcore-*.whl && rm -rf /wheels

COPY app /app/app
COPY alembic.ini /app/alembic.ini
COPY alembic /app/alembic
COPY run.py /app/run.py

EXPOSE 8000

CMD ["python", "run.py"]
