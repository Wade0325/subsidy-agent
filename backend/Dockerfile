# context 是 repo 根目錄：後端要讀 reference/ 的語料。送進 context 的檔案見 Dockerfile.dockerignore
FROM python:3.12-slim

WORKDIR /srv/backend

# 先只複製依賴清單，讓依賴安裝層被 Docker 快取
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/docker-entrypoint.sh ./
COPY backend/app ./app
COPY backend/ingest ./ingest
COPY backend/eval ./eval
COPY reference /srv/reference

EXPOSE 8000

ENTRYPOINT ["sh", "./docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
