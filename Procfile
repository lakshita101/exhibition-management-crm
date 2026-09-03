release: cd backend && alembic -c alembic.ini upgrade head
web: cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"
worker: cd backend && python -m app.background_worker
