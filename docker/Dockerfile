FROM python:3.13-slim-bookworm

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    cron \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies from youtube_uploader/
COPY youtube_uploader/requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Install yt-dlp (latest via pip)
RUN pip install --no-cache-dir -U yt-dlp

# Copy application
WORKDIR /app
COPY . .

# Make script executable
RUN chmod +x /app/docker/run_daily.py

# Set timezone
ENV TZ=America/Sao_Paulo

# Use Python to start scheduler
CMD ["python3", "/app/docker/run_daily.py"]
