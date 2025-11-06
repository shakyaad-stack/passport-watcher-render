# Playwright image with Chromium & deps preinstalled
FROM mcr.microsoft.com/playwright/python:v1.48.0-jammy

WORKDIR /app

# Install Python deps
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt && playwright install

# Copy the watcher
COPY watch_nepal_epassport.py /app/

# Reasonable defaults for cloud
ENV HEADLESS=true
ENV SLOW_MO_MS=0
ENV CHECK_SECONDS=60
# Example default; we’ll override in Render
ENV LOCATIONS="NE, Canberra"

# Run it
CMD ["python", "-u", "watch_nepal_epassport.py"]
