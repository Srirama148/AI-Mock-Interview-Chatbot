import logging
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import transaction
from django.db.models import Avg, Count, Q

from interview.ai_service import generate_interview_question
from interview.models import CodingQuestion, Evaluation, Interview, InterviewQuestion, Question


SCORE_FIELDS = (
	'relevance_score',
	'clarity_score',
	'completeness_score',
	'communication_score',
	'overall_score',
)

CODE_EXECUTION_AVAILABLE = bool(
	getattr(settings, 'CODE_EXECUTION_SERVICE_URL', '')
	and getattr(settings, 'CODE_EXECUTION_SERVICE_TOKEN', '')
)
SUPPORTED_CODE_LANGUAGES = ('Python', 'Java', 'C', 'C++')
CODE_EXECUTION_TIMEOUT_SECONDS = 5


def _execution_service_request(path, payload=None, timeout=3):
	base_url = getattr(settings, 'CODE_EXECUTION_SERVICE_URL', '').rstrip('/')
	token = getattr(settings, 'CODE_EXECUTION_SERVICE_TOKEN', '')
	if not base_url or not token:
		return None
	parsed_url = urlsplit(base_url)
	local_hosts = {'localhost', '127.0.0.1', '::1'}
	if parsed_url.scheme != 'https' and parsed_url.hostname not in local_hosts:
		return None
	body = json.dumps(payload).encode('utf-8') if payload is not None else None
	request = Request(
		f'{base_url}{path}',
		data=body,
		headers={
			'Authorization': f'Bearer {token}',
			'Content-Type': 'application/json',
			'Accept': 'application/json',
		},
		method='POST' if payload is not None else 'GET',
	)
	try:
		with urlopen(request, timeout=timeout) as response:
			if response.status != 200:
				return None
			return json.loads(response.read(200_001))
	except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, OSError):
		return None


def get_execution_capabilities():
	if not CODE_EXECUTION_AVAILABLE:
		return {'available': False, 'languages': []}
	capabilities = _execution_service_request('/v1/capabilities')
	if not isinstance(capabilities, dict) or capabilities.get('isolated') is not True:
		return {'available': False, 'languages': []}
	languages = capabilities.get('languages')
	if not isinstance(languages, list):
		return {'available': False, 'languages': []}
	return {
		'available': True,
		'languages': [language for language in languages if language in SUPPORTED_CODE_LANGUAGES],
	}


def execute_candidate_code(*, source_code, programming_language, stdin, timeout_seconds=CODE_EXECUTION_TIMEOUT_SECONDS):
	"""Delegate execution to the configured isolated service; never run code in Django."""
	if not CODE_EXECUTION_AVAILABLE:
		return {'available': False, 'message': 'Code execution environment is not available.'}
	response = _execution_service_request('/v1/execute', {
		'source_code': source_code,
		'programming_language': programming_language,
		'stdin': stdin,
		'timeout_seconds': min(max(int(timeout_seconds), 1), CODE_EXECUTION_TIMEOUT_SECONDS),
	}, timeout=CODE_EXECUTION_TIMEOUT_SECONDS + 2)
	if not isinstance(response, dict) or response.get('isolated') is not True:
		return {'available': False, 'message': 'Code execution environment is not available.'}
	stdout = response.get('stdout', '')
	return_code = response.get('return_code')
	if not isinstance(stdout, str) or not isinstance(return_code, int):
		return {'available': False, 'message': 'Code execution environment is not available.'}
	return {
		'available': True,
		'stdout': stdout[:10000],
		'return_code': return_code,
		'timed_out': response.get('timed_out') is True,
		'error_type': response.get('error_type') if response.get('error_type') in {'compilation', 'runtime'} else '',
	}


def get_coding_question_for_interview(interview):
	"""Select one active, role/domain/difficulty-compatible coding question."""
	return (
		CodingQuestion.objects.filter(is_active=True, difficulty=interview.difficulty)
		.filter(Q(job_role='') | Q(job_role=interview.job_role))
		.filter(Q(domain='') | Q(domain=interview.domain))
		.order_by('id')
		.first()
	)


def execute_coding_test_cases(*, source_code, programming_language, test_cases):
	"""Run stored cases through the isolated service and redact hidden case data."""
	capabilities = get_execution_capabilities()
	if not capabilities['available']:
		return {
			'available': False,
			'message': 'Code execution environment is not available.',
		}
	if programming_language not in capabilities['languages']:
		return {'available': False, 'message': 'Execution Service Unavailable: unsupported language.'}

	results = []
	diagnostics = {'compilation_error': '', 'runtime_error': '', 'execution_timeout': ''}
	for index, case in enumerate(test_cases, start=1):
		execution = execute_candidate_code(
			source_code=source_code,
			programming_language=programming_language,
			stdin=case['input'],
			timeout_seconds=CODE_EXECUTION_TIMEOUT_SECONDS,
		)
		if not execution.get('available'):
			return execution
		passed = (
			not execution.get('timed_out')
			and execution.get('return_code') == 0
			and execution.get('stdout', '').strip() == case['output'].strip()
		)
		if execution.get('timed_out'):
			diagnostics['execution_timeout'] = 'Execution timed out.'
		elif execution.get('error_type') == 'compilation':
			diagnostics['compilation_error'] = 'Compilation failed. Review the code and try again.'
		elif execution.get('return_code') not in (None, 0):
			diagnostics['runtime_error'] = 'The program exited with an error.'
		result = {'case': index, 'passed': passed, 'visible': case['visible']}
		if case['visible']:
			result['input'] = case['input']
			result['expected_output'] = case['output']
			result['actual_output'] = execution.get('stdout', '')
			result['error'] = execution.get('error', '')
		results.append(result)
	return {
		'available': True,
		'results': results,
		'tests_total': len(results),
		'tests_passed': sum(result['passed'] for result in results),
		**diagnostics,
	}


def get_interview_evaluation_summary(interview):
	"""Average this owner's saved evaluations without treating missing rows as zero."""
	evaluations = Evaluation.objects.filter(
		answer__user=interview.user,
		answer__interview_question__interview=interview,
	)
	averages = evaluations.aggregate(
		evaluated_count=Count('pk'),
		**{field: Avg(field) for field in SCORE_FIELDS},
	)
	averages['question_count'] = InterviewQuestion.objects.filter(interview=interview).count()
	averages['missing_evaluations'] = averages['evaluated_count'] < averages['question_count']
	return averages


def get_interview_score_map(interview_ids, user):
	"""Return per-interview average overall scores for a set of owned interviews."""
	rows = (
		Evaluation.objects.filter(
			answer__user=user,
			answer__interview_question__interview__user=user,
			answer__interview_question__interview_id__in=interview_ids,
		)
		.values('answer__interview_question__interview_id')
		.annotate(evaluated_count=Count('pk'), overall_score=Avg('overall_score'))
	)
	return {
		row['answer__interview_question__interview_id']: row
		for row in rows
	}

logger = logging.getLogger(__name__)


def categories_for_interview(interview):
	if interview.interview_type == 'Mixed':
		return [
			Question.Category.TECHNICAL,
			Question.Category.HR,
			Question.Category.BEHAVIORAL,
			Question.Category.SITUATIONAL,
		]

	return [interview.interview_type]


def _questions_for_category(interview, category, excluded_question_ids=None):
	base = Question.objects.filter(category=category, is_active=True)
	if excluded_question_ids:
		base = base.exclude(pk__in=excluded_question_ids)
	general = Q(domain=Question.Domain.GENERAL) | Q(job_role=Question.JobRole.GENERAL)
	tiers = [
		base.filter(
			domain=interview.domain,
			difficulty=interview.difficulty,
			job_role=interview.job_role,
		),
		base.filter(domain=interview.domain, difficulty=interview.difficulty),
		base.filter(difficulty=interview.difficulty),
		base.exclude(general),
		base.filter(general),
	]

	questions = []
	seen_ids = set()
	for tier in tiers:
		for question in tier:
			if question.pk not in seen_ids:
				questions.append(question)
				seen_ids.add(question.pk)
	return questions


def get_fallback_question(interview, category, excluded_question_ids=None):
	"""Return the best available active bank question without reusing an assignment."""
	return next(
		iter(_questions_for_category(interview, category, excluded_question_ids)),
		None,
	)


def select_questions(interview, excluded_question_ids=None):
	"""Return up to the requested number of active questions in category-balanced order."""
	if interview.assessment_mode == Interview.AssessmentMode.ASSESSMENT_ONLY:
		return []
	categories = categories_for_interview(interview)
	question_pools = {
		category: _questions_for_category(interview, category, excluded_question_ids)
		for category in categories
	}
	positions = {category: 0 for category in categories}
	selected = []
	limit = interview.number_of_questions

	while len(selected) < limit:
		added_in_round = False
		for category in categories:
			position = positions[category]
			if position < len(question_pools[category]):
				selected.append(question_pools[category][position])
				positions[category] += 1
				added_in_round = True
				if len(selected) == limit:
					break
		if not added_in_round:
			break

	return selected



@transaction.atomic
def assign_questions_to_interview(interview):
    """Assign bank questions first, then generate AI questions if needed."""
    locked_interview = type(interview).objects.select_for_update().get(
        pk=interview.pk
    )

    existing = list(
        InterviewQuestion.objects.filter(interview=locked_interview)
        .select_related('question')
        .order_by('question_order')
    )
    if existing:
        return existing

    questions = select_questions(locked_interview)

    # Assessment-only interviews do not use interview questions.
    if locked_interview.assessment_mode == Interview.AssessmentMode.ASSESSMENT_ONLY:
        return []

    categories = categories_for_interview(locked_interview)
    previous_questions = [q.question_text for q in questions]

    # Generate AI questions to fill any remaining slots.
    while len(questions) < locked_interview.number_of_questions:
        generated = None

        for category in categories:
            generated = generate_interview_question(
                job_role=locked_interview.job_role,
                domain=locked_interview.domain,
                difficulty=locked_interview.difficulty,
                interview_type=locked_interview.interview_type,
                previous_questions=previous_questions,
                expected_category=category,
            )
            if generated:
                break

        if not generated:
            logger.warning(
                "AI question generation returned no question for interview %s",
                locked_interview.pk,
            )
            break

        job_role = (
            locked_interview.job_role
            if locked_interview.job_role in Question.JobRole.values
            else Question.JobRole.GENERAL
        )

        try:
            question = Question.objects.create(
                question_text=generated['question'],
                category=generated['category'],
                domain=generated['domain'],
                difficulty=generated['difficulty'],
                job_role=job_role,
                source=Question.Source.AI_GENERATED,
                is_active=True,
            )
        except Exception:
            logger.exception("Could not save an AI-generated question.")
            break

        questions.append(question)
        previous_questions.append(question.question_text)

    InterviewQuestion.objects.bulk_create([
        InterviewQuestion(
            interview=locked_interview,
            question=question,
            question_order=order,
        )
        for order, question in enumerate(questions, start=1)
    ])

    return list(
        InterviewQuestion.objects.filter(interview=locked_interview)
        .select_related('question')
        .order_by('question_order')
    )


def generate_question_for_assignment(assignment_id):
	"""Try once to replace this slot's bank question with a validated AI question.

	Return True when the bank question remains as the fallback.
	"""
	with transaction.atomic():
		assignment = (
			InterviewQuestion.objects.select_for_update()
			.select_related('interview', 'question')
			.get(pk=assignment_id)
		)
		if assignment.generation_attempted or assignment.question.source == Question.Source.AI_GENERATED:
			return False

		assignment.generation_attempted = True
		assignment.save(update_fields=['generation_attempted'])
		interview = assignment.interview
		previous_questions = list(
			InterviewQuestion.objects.filter(interview=interview)
			.exclude(pk=assignment.pk)
			.order_by('question_order')
			.values_list('question__question_text', flat=True)
		)
		used_question_ids = list(
			InterviewQuestion.objects.filter(interview=interview)
			.exclude(pk=assignment.pk)
			.values_list('question_id', flat=True)
		)

	generated = generate_interview_question(
		job_role=interview.job_role,
		domain=interview.domain,
		difficulty=interview.difficulty,
		interview_type=interview.interview_type,
		previous_questions=previous_questions,
		expected_category=assignment.question.category,
	)
	if not generated:
		fallback_question = get_fallback_question(
			interview,
			assignment.question.category,
			excluded_question_ids=used_question_ids,
		)
		if fallback_question and fallback_question.pk != assignment.question_id:
			InterviewQuestion.objects.filter(pk=assignment.pk).update(question=fallback_question)
		return True

	try:
		with transaction.atomic():
			locked_assignment = InterviewQuestion.objects.select_for_update().get(pk=assignment.pk)
			if locked_assignment.question.source == Question.Source.AI_GENERATED:
				return False
			question = Question.objects.create(
				question_text=generated['question'],
				category=generated['category'],
				domain=generated['domain'],
				difficulty=generated['difficulty'],
				job_role=interview.job_role,
				source=Question.Source.AI_GENERATED,
				is_active=True,
			)
			locked_assignment.question = question
			locked_assignment.save(update_fields=['question'])
	except Exception as error:
		logger.warning('Could not store an AI question (%s); keeping the bank question.', type(error).__name__)
		return True

	return False