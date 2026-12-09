FROM python:3.12-slim
WORKDIR /app
COPY server.py server_store.py rules.py /app/
ENV PYTHONUNBUFFERED=1 CHESS_DB=/data/chess_server.db
VOLUME /data
EXPOSE 5555
CMD ["python", "server.py"]
