# Official Astral uv + Python 3.13 slim image for fast deterministic dependency installs.
# [Part: Containerized Django, Celery Worker & Celery Beat Image]
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

# Prevent Python from writing .pyc bytecode files inside the container filesystem.
ENV PYTHONDONTWRITEBYTECODE=1

# Disable stdout/stderr buffering so Django, Celery, and Beat logs stream immediately to Docker logs.
ENV PYTHONUNBUFFERED=1

# Set the container working directory where manage.py and config/ live.
WORKDIR /app

# Copy uv dependency manifests first so Docker caches installed packages across code-only edits.
COPY pyproject.toml uv.lock ./

# Install exact locked production dependencies into /app/.venv without dev packages.
RUN uv sync --frozen --no-dev --no-install-project

# Copy the Django backend source code into /app.
COPY . .

# Expose HTTP port 8000 for Django REST Framework, Swagger UI, and /r/<token>/ redirects.
EXPOSE 8000

# Default command runs Django API server listening on all container network interfaces.
CMD ["uv", "run", "--no-sync", "python", "manage.py", "runserver", "0.0.0.0:8000"]
