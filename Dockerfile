FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATABASE_PATH=/app/data/calculator.db
WORKDIR /app
RUN groupadd --gid 10001 calculator && useradd --uid 10001 --gid calculator --no-create-home calculator && install -d -o calculator -g calculator /app/data
COPY server.py .
COPY static/ static/
USER calculator
EXPOSE 8080
CMD ["python", "server.py"]
