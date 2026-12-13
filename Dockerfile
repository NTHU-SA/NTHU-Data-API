FROM python:3.15-slim@sha256:65a65fc7b30b06cb6df4930fd4650697cb23f4c2698ab81fc87e4b031bc36928 AS project-builder

COPY --from=ghcr.io/astral-sh/uv:0.12.22@sha256:f513a91fc62fe7c17567eee97230dd198e43edb8a9fbecca843714a4358fe1bc /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN uv build --wheel --no-build --out-dir /wheels

FROM python:3.15-slim@sha256:65a65fc7b30b06cb6df4930fd4650697cb23f4c2698ab81fc87e4b031bc36928

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.12.22@sha256:f513a91fc62fe7c17567eee97230dd198e43edb8a9fbecca843714a4358fe1bc /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
# Install only hash-locked runtime wheels; the local project wheel is installed separately below.
RUN uv sync --locked --no-dev --no-build --no-install-project
COPY --from=project-builder /wheels /wheels
RUN uv pip install --python /opt/venv/bin/python --no-deps --no-build /wheels/*.whl && \
    rm -rf /wheels

# Set timezone to Taipei
ENV TZ=Asia/Taipei
RUN ln -snf /usr/share/zoneinfo/"$TZ" /etc/localtime && \
    echo "$TZ" > /etc/timezone && \
    groupadd -g 1000 appuser && \
    useradd -r -u 1000 -g appuser appuser

# Copy the application source; the package wheel already supplied its distribution metadata.
COPY --chown=appuser:appuser . .

USER appuser

EXPOSE 5000
CMD ["python", "main.py"]