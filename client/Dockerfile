FROM python:3.13-slim AS base

RUN useradd --create-home --uid 10001 client
USER client
WORKDIR /client
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY handlers handlers

FROM base AS runtime
CMD ["python", "main.py"]
