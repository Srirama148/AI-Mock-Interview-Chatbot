import importlib.util
import logging
import re
from types import SimpleNamespace

from django.conf import settings
from django.core.management.base import BaseCommand

from interview.ai_service import diagnose_llm_configuration
from interview.models import Question

logger = logging.getLogger(__name__)


def _instrumented_diagnostic_call():
    """Capture the exception from the existing single probe request without retrying it."""
    captured_errors = []

    try:
        if importlib.util.find_spec('openai') is None:
            return diagnose_llm_configuration(), captured_errors
        import openai

        original_client_class = openai.OpenAI
    except (ImportError, AttributeError, ValueError):
        return diagnose_llm_configuration(), captured_errors

    class CompletionProxy:
        def __init__(self, completions):
            self._completions = completions

        def create(self, *args, **kwargs):
            try:
                return self._completions.create(*args, **kwargs)
            except Exception as error:
                captured_errors.append(error)
                raise

        def __getattr__(self, name):
            return getattr(self._completions, name)

    def instrumented_client(*args, **kwargs):
        try:
            client = original_client_class(*args, **kwargs)
        except Exception as error:
            captured_errors.append(error)
            raise
        return SimpleNamespace(
            chat=SimpleNamespace(
                completions=CompletionProxy(client.chat.completions),
            ),
        )

    try:
        openai.OpenAI = instrumented_client
        checks = diagnose_llm_configuration()
    except Exception as error:
        logger.warning('LLM diagnostic instrumentation failed (%s).', type(error).__name__)
        checks = diagnose_llm_configuration()
    finally:
        openai.OpenAI = original_client_class

    return checks, captured_errors


def _safe_value(value, api_key='', limit=160):
    if not isinstance(value, str):
        return ''
    text = value
    if api_key:
        text = text.replace(api_key, '[REDACTED]')

    secret_patterns = (
        r'(?i)(authorization\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+',
        r'(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*',
        r'(?i)(?:api[_ -]?key|x-api-key|token|secret)\s*[:=]\s*["\']?[^\s,;"\'}]+',
        r'\bsk-(?:proj-)?[A-Za-z0-9_-]{8,}\b',
        r'\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]+\b',
        r'\b[A-Za-z0-9_-]{40,}\b',
        r'(?i)(https?://[^\s?]+)\?[^\s]+',
    )
    for pattern in secret_patterns:
        text = re.sub(pattern, '[REDACTED]', text)
    text = ' '.join(text.split())
    return text[:limit]


def _error_details(error):
    """Extract safe provider metadata; do not print the raw exception or response body."""
    error_type = type(error).__name__
    response = getattr(error, 'response', None)
    status_code = getattr(error, 'status_code', None)
    if status_code is None and response is not None:
        status_code = getattr(response, 'status_code', None)
    if not isinstance(status_code, int) or not 100 <= status_code <= 599:
        status_code = None

    body = getattr(error, 'body', None)
    provider_error = body.get('error', body) if isinstance(body, dict) else {}
    if not isinstance(provider_error, dict):
        provider_error = {}
    code = getattr(error, 'code', None) or provider_error.get('code')
    if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', code):
        code = None

    request_id = getattr(error, 'request_id', None)
    headers = getattr(response, 'headers', {}) if response is not None else {}
    if not request_id and headers:
        request_id = headers.get('x-request-id') or headers.get('request-id')
    if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}', request_id):
        request_id = None

    raw_message = getattr(error, 'message', None) or provider_error.get('message')
    if not isinstance(raw_message, str) or not raw_message.strip():
        raw_message = str(error)
    api_key = getattr(settings, 'LLM_API_KEY', '').strip()
    message = _safe_value(raw_message, api_key=api_key) or 'No safe error message was provided.'

    searchable = f'{error_type} {code or ""} {message}'.casefold()
    if code in {'insufficient_quota', 'credit_balance_exhausted'} or 'insufficient_quota' in searchable or 'no credits remaining' in searchable:
        category = 'Quota or billing limit error'
    elif code in {
        'billing_not_active',
        'billing_hard_limit_reached',
        'project_budget_exceeded',
        'organization_budget_exceeded',
        'organization_usage_limit_reached',
    } or any(term in searchable for term in ('billing', 'spending limit', 'budget_exceeded', 'hard_limit')):
        category = 'Billing or project/organization spending limit error'
    elif code in {'model_not_found', 'model_not_available', 'unsupported_model'} or 'model access' in searchable:
        category = 'Model access error'
    elif 'authentication' in error_type.casefold() or status_code == 401 or code == 'invalid_api_key':
        category = 'Authentication error'
    elif code == 'rate_limit_exceeded' or 'ratelimit' in error_type.casefold() or 'rate limit' in searchable or status_code == 429:
        category = 'Rate limit error'
    elif 'timeout' in error_type.casefold() or 'timed out' in searchable:
        category = 'Timeout error'
    elif any(term in error_type.casefold() for term in ('connection', 'connecterror', 'network')):
        category = 'Network error'
    elif status_code is not None:
        category = 'Other provider API error'
    else:
        category = 'Other LLM request error'

    return {
        'type': _safe_value(error_type, api_key=api_key, limit=80),
        'status_code': status_code,
        'code': _safe_value(code, api_key=api_key, limit=80) if code else None,
        'category': category,
        'message': message,
        'request_id': _safe_value(request_id, api_key=api_key, limit=120) if request_id else None,
    }


class Command(BaseCommand):
    help = 'Safely diagnose the LLM setup and question-bank fallback.'

    def handle(self, *args, **options):
        self.stdout.write('## LLM Integration Diagnostic')

        try:
            checks, captured_errors = _instrumented_diagnostic_call()
        except Exception as error:
            logger.warning('LLM diagnostic could not complete (%s).', type(error).__name__)
            checks = [('ERROR', 'LLM diagnostic could not complete')]
            captured_errors = []

        for status, message in checks:
            self.stdout.write(f'[{status}] {message}')

        if captured_errors:
            details = _error_details(captured_errors[0])
            items = [
                f"type={details['type']}",
                f"category={details['category']}",
            ]
            if details['status_code'] is not None:
                items.append(f"HTTP status={details['status_code']}")
            if details['code']:
                items.append(f"code={details['code']}")
            items.append(f"message={details['message']}")
            if details['request_id']:
                items.append(f"request_id={details['request_id']}")
            self.stdout.write('[DETAIL] ' + ' | '.join(items))

        try:
            fallback_available = Question.objects.filter(is_active=True).exists()
        except Exception as error:
            logger.warning('Question-bank availability check failed (%s).', type(error).__name__)
            fallback_available = False
            self.stdout.write('[ERROR] Question-bank fallback could not be checked')
        else:
            status = 'OK' if fallback_available else 'ERROR'
            message = 'Question-bank fallback is available' if fallback_available else 'No active question-bank questions are available'
            self.stdout.write(f'[{status}] {message}')

        provider = getattr(settings, 'LLM_PROVIDER', 'openai').strip().casefold()
        required_checks = {
            'Django configuration loaded',
            '.env file loaded and parsed',
            'LLM_MODEL is configured',
            'OpenAI-compatible Python package is installed',
            'LLM client initialized',
            'LLM test request successful',
        }
        if provider == 'lm_studio':
            required_checks.update({
                'LLM provider: LM Studio',
                'LM Studio base URL configured',
                'LM Studio model configuration is valid',
                'Local LM Studio server reachable',
                'Qwen3 model available',
                'Response parsing successful',
                'Structured response validation successful',
            })
        else:
            required_checks.update({
                'LLM_API_KEY is configured',
                'OpenAI provider/model configuration is valid',
                'LLM response parsed successfully',
                'Structured response validated',
            })
        check_statuses = {message: status for status, message in checks}
        llm_available = all(check_statuses.get(message) == 'OK' for message in required_checks)

        if not llm_available and fallback_available:
            self.stdout.write('[WARNING] LLM generation unavailable; interview questions will use the question bank')
