FROM python:3.12-slim

# Node.js + Claude Code CLI + Docker CLI + ffmpeg (Whisper)
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates ffmpeg && \
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && \
    apt-get install -y --no-install-recommends nodejs && \
    npm install -g @anthropic-ai/claude-code && \
    curl -fsSL https://download.docker.com/linux/static/stable/x86_64/docker-27.5.1.tgz | \
      tar xz --strip-components=1 -C /usr/local/bin docker/docker && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# Usuário não-root (claude CLI recusa --dangerously-skip-permissions como root)
# GID 984 = grupo docker do host para acesso ao socket
RUN groupadd -g 984 docker && useradd -m -u 1000 -s /bin/bash -G docker botuser

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py .
RUN chown -R botuser:botuser /app

USER botuser

CMD ["python", "-u", "bot.py"]
