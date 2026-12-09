# Local Docker Code Runner

This is a separate local service. Django sends authenticated requests to it; candidate code is only started in short-lived Docker containers. The runner never mounts the Django project or host files into those containers.

## Start on Windows

1. Start Docker Desktop and wait until its engine is ready.
2. Add a generated token to the project `.env` without sharing it:

   ```env
   CODE_EXECUTION_SERVICE_URL=http://127.0.0.1:8765
   CODE_EXECUTION_SERVICE_TOKEN=<generated-high-entropy-token>
   ```

   Generate a token with `python -c "import secrets; print(secrets.token_urlsafe(48))"`, then use the same value in `.env` and the runner environment.
3. From the project root, start the runner and its isolated language image:

   ```powershell
   docker compose --env-file .env -f code_runner/docker-compose.yml up --build -d
   ```

4. Restart Django. The runner listens on `http://127.0.0.1:8765`; Django's authenticated capability check determines availability and enabled languages.

The runner API is bound to loopback. Both API routes require `Authorization: Bearer <token>`. Do not put this token in a template, JavaScript, or browser-visible setting.

## Isolation

Every test case runs in a new container based on `local-code-runner-execution:latest`. The container has no network, mounts, secrets, or writable host paths; it runs as an unprivileged UID with a read-only root filesystem, bounded tmpfs, 128 MiB memory, half a CPU, 64 processes, file/CPU limits, and a five-second wall timeout. The runner kills timed-out containers and removes every container in a `finally` block.

The runner service itself needs access to Docker Desktop's daemon socket in order to create containers. Keep its bearer token secret and its published port bound to loopback. Do not expose the runner or daemon socket on a network.

## API

- `GET /v1/capabilities` reports only runtimes that can be found in the execution image.
- `POST /v1/execute` accepts a language, source, timeout up to five seconds, and either `stdin` or test cases containing `input`, `expected_output`, and `visible`.
- Hidden case input and expected output are never returned. Django independently calculates and persists candidate scores from test results.

If Docker Desktop is unavailable or the execution image is missing, the capability endpoint returns an unavailable response and Django disables code execution. It never substitutes mock results.