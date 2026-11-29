# Render / Railway / any Procfile host.
# Install first:  pip install -r requirements.txt
web: python -m uvicorn jarvis.service.app:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers
