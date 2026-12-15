FROM python:3.12-alpine
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
WORKDIR /app
COPY release_queue.py schema.sql ./
COPY data/demo.json ./data/demo.json
USER 10001:10001
ENTRYPOINT ["python", "release_queue.py"]
CMD ["--input", "data/demo.json"]
