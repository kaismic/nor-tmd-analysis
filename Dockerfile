FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY nor_tmd_analysis ./nor_tmd_analysis
RUN pip install --no-cache-dir .

ENTRYPOINT ["nor-tmd-analysis"]

