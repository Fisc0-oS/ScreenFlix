# ScreenFlix

A private "Netflix for screen recordings" — FastAPI + MediaMTX server, static
web UI, and a cross-platform PyQt6 recorder client.

Status: work in progress, built milestone by milestone per
`PROMPT_FOR_CLAUDE_CODE.md`. Full setup docs land in the final polish
milestone; for now:

```bash
cp .env.example .env   # edit API_KEY / RTMP_PUBLISH_PASS
docker compose up --build
```

Server is then at http://localhost:8000, MediaMTX RTMP at
`rtmp://localhost:1935/live/{stream_key}`.

For local development without Docker (requires `ffmpeg`/`ffprobe` on PATH):

```bash
scripts/dev.sh
```
