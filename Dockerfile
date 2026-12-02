# NammaPrayana: the public app in one container (Google Cloud Run, or any Docker host).
#   docker build -t nammaprayana .
#   docker run -p 8080:8080 -e NAMMA_ACCESS_PASSWORD=choose-one nammaprayana
# The container runs in production mode (python run.py --prod) unless NAMMA_PROD=0. See DEPLOY.md.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 NAMMA_PROD=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# run as a normal user, not root
RUN useradd --create-home np && chown -R np /app/data
USER np

EXPOSE 8080
# NAMMA_PROD=0 (set on Render) runs the full demo instead: 3D simulation, demo login, staff tools.
CMD ["sh", "-c", "if [ \"$NAMMA_PROD\" = 0 ]; then exec python run.py --no-browser --port ${PORT}; else exec python run.py --prod --no-browser --port ${PORT}; fi"]
