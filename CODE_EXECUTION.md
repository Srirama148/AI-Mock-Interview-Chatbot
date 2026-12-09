# Local Docker Code Execution

Django never launches candidate code. It sends authenticated requests to the separate service in `code_runner/`; that service runs each case in a disposable Docker container. Without a valid runner token and healthy Docker daemon, coding Run and Submit remain unavailable and no score is recorded.

## Windows setup

1. Install and start Docker Desktop with Linux containers enabled. Verify `docker version`, `docker info`, and `docker run hello-world`.
2. Generate a high-entropy local token with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
3. Add these values to the project `.env`, using the generated token as the value (do not commit or expose it):

   ```env
   CODE_EXECUTION_SERVICE_URL=http://127.0.0.1:8765
   CODE_EXECUTION_SERVICE_TOKEN=<generated-token>
   ```

4. From the project root, build and start the runner:

   ```powershell
   docker compose --env-file .env -f code_runner/docker-compose.yml up --build -d
   ```

5. Restart Django. The runner's authenticated `GET /v1/capabilities` check determines if execution is available and which languages are enabled.

The runner listens on loopback only. Its bearer token is sent server-to-server and must never be included in HTML or browser JavaScript. Do not expose the runner port or Docker daemon socket to a network.

## Execution contract and isolation

`GET /v1/capabilities` and `POST /v1/execute` require `Authorization: Bearer <token>`. The capability endpoint advertises runtimes present in the isolated execution image. The execute endpoint accepts one stdin or a bounded batch of input/expected-output cases and reports actual output, execution status, and test results. Hidden inputs and expected outputs are not returned.

Each case runs in its own container with networking disabled, no host/project mounts, non-root UID, dropped capabilities, read-only root filesystem, bounded temporary files, CPU/memory/process/file limits, a five-second timeout, and automatic cleanup. Python, Java, C, and C++ runtimes are included in the image; Django additionally intersects available runtimes with the question's allowed languages. Django remains authoritative for ownership, interview expiration, hidden-case redaction, score calculation, and `CodingSubmission` persistence.

The execution image is built from `code_runner/Dockerfile.execution`; the authenticated API and setup steps are documented in `code_runner/README.md`. If Docker or the image is unavailable, the runner reports unavailable rather than substituting mock results.