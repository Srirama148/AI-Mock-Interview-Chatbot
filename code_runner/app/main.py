import hmac
import io
import os
import tarfile
import docker
from docker.errors import DockerException, ImageNotFound
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from requests.exceptions import ReadTimeout


TOKEN = os.getenv('CODE_EXECUTION_SERVICE_TOKEN', '')
EXECUTION_IMAGE = os.getenv('CODE_RUNNER_EXECUTION_IMAGE', 'local-code-runner-execution:latest')
MAX_SOURCE_BYTES = 100_000
MAX_OUTPUT_BYTES = 10_000
MAX_TIMEOUT_SECONDS = 5
SUPPORTED = ('Python', 'Java', 'C', 'C++')

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class TestCase(BaseModel):
	model_config = ConfigDict(extra='forbid')
	input: str = Field(max_length=100_000)
	expected_output: str | None = Field(default=None, max_length=100_000)
	visible: bool = True


class ExecuteRequest(BaseModel):
	model_config = ConfigDict(extra='forbid')
	programming_language: str
	source_code: str
	stdin: str | None = Field(default=None, max_length=100_000)
	test_cases: list[TestCase] | None = Field(default=None, min_length=1, max_length=20)
	timeout_seconds: int = Field(default=5, ge=1, le=MAX_TIMEOUT_SECONDS)


def require_token(authorization: str | None = Header(default=None)):
	if not TOKEN:
		raise HTTPException(status_code=503, detail='Execution service is not configured.')
	expected = f'Bearer {TOKEN}'
	if not authorization or not hmac.compare_digest(authorization, expected):
		raise HTTPException(status_code=401, detail='Authentication required.')


def _docker_client():
	try:
		client = docker.from_env(timeout=8)
		client.ping()
		client.images.get(EXECUTION_IMAGE)
		return client
	except (DockerException, ImageNotFound, OSError) as error:
		raise RuntimeError('Execution service unavailable.') from error


def _container_limits():
	return {
		'network_disabled': True,
		'mem_limit': '256m',
		'nano_cpus': 500_000_000,
		'pids_limit': 64,
		'read_only': True,
		'tmpfs': {
			'/workspace': 'rw,nosuid,nodev,exec,size=32m,uid=10001,gid=10001',
			'/tmp': 'rw,nosuid,nodev,size=16m,uid=10001,gid=10001',
		},
		'user': '10001:10001',
		'cap_drop': ['ALL'],
		'security_opt': ['no-new-privileges:true'],
		'ulimits': [
			{'name': 'cpu', 'soft': 6, 'hard': 6},
			{'name': 'fsize', 'soft': 10_485_760, 'hard': 10_485_760},
			{'name': 'nofile', 'soft': 64, 'hard': 64},
			{'name': 'core', 'soft': 0, 'hard': 0},
		],
	}


def _available_languages():
	client = _docker_client()
	try:
		result = client.containers.run(
			EXECUTION_IMAGE,
			command=['/bin/sh', '-c', (
				'command -v python3 >/dev/null 2>&1 && echo Python; '
				'command -v javac >/dev/null 2>&1 && echo Java; '
				'command -v gcc >/dev/null 2>&1 && echo C; '
				'command -v g++ >/dev/null 2>&1 && echo C++'
			)],
			network_disabled=True,
			mem_limit='32m',
			nano_cpus=250_000_000,
			pids_limit=8,
			read_only=True,
			user='10001:10001',
			cap_drop=['ALL'],
			security_opt=['no-new-privileges:true'],
			remove=True,
		)
		return [language for language in SUPPORTED if language.encode() in result.splitlines()]
	finally:
		client.close()


def _archive(source_code: str, language: str, test_input: str) -> bytes:
	filename = {'Python': 'main.py', 'Java': 'Main.java', 'C': 'main.c', 'C++': 'main.cpp'}[language]
	files = {filename: source_code.encode('utf-8'), 'input.txt': test_input.encode('utf-8')}
	archive = io.BytesIO()
	with tarfile.open(fileobj=archive, mode='w') as tar:
		for name, content in files.items():
			entry = tarfile.TarInfo(name)
			entry.size = len(content)
			entry.mode = 0o444
			tar.addfile(entry, io.BytesIO(content))
	return archive.getvalue()


def _execution_command(language: str) -> str:
	if language == 'Python':
		program = 'python3 /workspace/main.py'
	elif language == 'Java':
		return (
			'javac /workspace/Main.java >/dev/null 2>&1 || { printf "__COMPILATION_ERROR__"; exit 42; }; '
			'java -cp /workspace Main < /workspace/input.txt > /workspace/output.txt 2>/dev/null; '
			'status=$?; head -c 10000 /workspace/output.txt 2>/dev/null; exit "$status"'
		)
	elif language == 'C':
		return (
			'gcc -std=c17 -O2 -o /workspace/program /workspace/main.c >/dev/null 2>&1 || { printf "__COMPILATION_ERROR__"; exit 42; }; '
			'/workspace/program < /workspace/input.txt > /workspace/output.txt 2>/dev/null; '
			'status=$?; head -c 10000 /workspace/output.txt 2>/dev/null; exit "$status"'
		)
	else:
		return (
			'g++ -std=c++17 -O2 -o /workspace/program /workspace/main.cpp >/dev/null 2>&1 || { printf "__COMPILATION_ERROR__"; exit 42; }; '
			'/workspace/program < /workspace/input.txt > /workspace/output.txt 2>/dev/null; '
			'status=$?; head -c 10000 /workspace/output.txt 2>/dev/null; exit "$status"'
		)
	return (
		f'{program} < /workspace/input.txt > /workspace/output.txt 2>/dev/null; '
		'status=$?; head -c 10000 /workspace/output.txt 2>/dev/null; exit "$status"'
	)


def _run_case(source_code: str, language: str, test_input: str, timeout_seconds: int):
	client = _docker_client()
	container = None
	timed_out = False
	return_code = 1
	output = ''
	try:
		container = client.containers.create(
			EXECUTION_IMAGE,
			command=['/bin/sh', '-c', _execution_command(language)],
			working_dir='/workspace',
			**_container_limits(),
		)
		if not container.put_archive('/workspace', _archive(source_code, language, test_input)):
			raise RuntimeError('Execution setup failed.')
		container.start()
		try:
			result = container.wait(timeout=timeout_seconds)
			return_code = int(result.get('StatusCode', 1))
		except (DockerException, ReadTimeout, TimeoutError):
			timed_out = True
			try:
				container.kill()
			except DockerException:
				pass
		try:
			output = container.logs(stdout=True, stderr=False)[:MAX_OUTPUT_BYTES].decode('utf-8', errors='replace')
		except DockerException:
			output = ''
		compilation_error = return_code == 42 and output == '__COMPILATION_ERROR__'
		return {
			'return_code': return_code,
			'output': '' if compilation_error else output,
			'timed_out': timed_out,
			'compilation_error': compilation_error,
		}
	except DockerException as error:
		raise RuntimeError('Execution service unavailable.') from error
	finally:
		if container is not None:
			try:
				container.remove(force=True)
			except DockerException:
				pass
		client.close()


@app.get('/v1/capabilities', dependencies=[Depends(require_token)])
def capabilities():
	try:
		languages = _available_languages()
	except RuntimeError:
		raise HTTPException(status_code=503, detail='Execution service unavailable.')
	return {'isolated': True, 'languages': languages, 'timeout_seconds': MAX_TIMEOUT_SECONDS}


@app.post('/v1/execute', dependencies=[Depends(require_token)])
def execute(payload: ExecuteRequest):
	language_lookup = {language.casefold(): language for language in SUPPORTED}
	language = language_lookup.get(payload.programming_language.casefold())
	if language is None:
		raise HTTPException(status_code=400, detail='Unsupported language.')
	if len(payload.source_code.encode('utf-8')) > MAX_SOURCE_BYTES:
		raise HTTPException(status_code=413, detail='Source code exceeds the allowed size.')
	if payload.test_cases is None:
		cases = [TestCase(input=payload.stdin or '', visible=True)]
	else:
		cases = payload.test_cases
	if not cases:
		raise HTTPException(status_code=400, detail='At least one test case is required.')
	try:
		results = []
		for index, case in enumerate(cases, start=1):
			run = _run_case(payload.source_code, language, case.input, payload.timeout_seconds)
			compile_error = run.get('compilation_error') is True
			runtime_error = run['return_code'] != 0 and not compile_error and not run['timed_out']
			passed = (
				not run['timed_out']
				and not compile_error
				and not runtime_error
				and case.expected_output is not None
				and run['output'].strip() == case.expected_output.strip()
			) if case.expected_output is not None else None
			item = {'case': index, 'visible': case.visible, 'passed': passed}
			if case.visible:
				item['output'] = run['output']
			results.append(item)
			if run['timed_out']:
				item['status'] = 'timeout'
			elif compile_error:
				item['status'] = 'compilation_error'
			elif runtime_error:
				item['status'] = 'runtime_error'
			else:
				item['status'] = 'success'
	except RuntimeError:
		raise HTTPException(status_code=503, detail='Execution service unavailable.')
	tests_total = sum(case.expected_output is not None for case in cases)
	tests_passed = sum(item['passed'] is True for item in results)
	first = next((item for item in results if item['visible']), results[0])
	statuses = {item['status'] for item in results}
	compilation_status = 'error' if 'compilation_error' in statuses else 'success' if language != 'Python' else 'not_required'
	runtime_status = 'error' if 'runtime_error' in statuses else 'success' if not statuses.intersection({'compilation_error', 'timeout'}) else 'not_run'
	return {
		'isolated': True,
		'compilation_status': compilation_status,
		'runtime_status': runtime_status,
		'timeout_status': 'timeout' in statuses,
		'output': first.get('output', ''),
		'stdout': first.get('output', ''),
		'return_code': 124 if 'timeout' in statuses else 42 if 'compilation_error' in statuses else 1 if 'runtime_error' in statuses else 0,
		'timed_out': 'timeout' in statuses,
		'error_type': 'compilation' if 'compilation_error' in statuses else 'runtime' if 'runtime_error' in statuses else '',
		'test_results': results,
		'tests_passed': tests_passed,
		'tests_total': tests_total,
		'score': round(tests_passed * 100 / tests_total, 2) if tests_total else 0.0,
	}