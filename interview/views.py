import logging
import json
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import uuid

from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Avg, Prefetch, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from interview.ai_service import evaluate_interview_answer
from interview.forms import AnswerForm, InterviewSetupForm
from accounts.models import UserProfile
from interview.models import (
	Answer,
	CodingAssessmentConfig,
	CodingSubmission,
	Evaluation,
	Interview,
	InterviewQuestion,
)
from interview.services import (
	CODE_EXECUTION_AVAILABLE,
	SCORE_FIELDS,
	assign_questions_to_interview,
	execute_coding_test_cases,
	get_coding_question_for_interview,
	get_execution_capabilities,
	generate_question_for_assignment,
	get_interview_evaluation_summary,
	SUPPORTED_CODE_LANGUAGES,
)

logger = logging.getLogger(__name__)


@login_required
def setup_interview(request):
	form = InterviewSetupForm(request.POST or None)
	config = CodingAssessmentConfig.load()
	if request.method == 'POST' and form.is_valid():
		with transaction.atomic():
			profile, _ = UserProfile.objects.get_or_create(
				user=request.user,
				defaults={'full_name': request.user.get_full_name() or request.user.get_username()},
			)
			profile = UserProfile.objects.select_for_update().get(pk=profile.pk)
			now = timezone.now()
			if profile.unlock_at and profile.unlock_at > now:
				messages.error(request, 'Your account is temporarily locked for 24 hours after using all interview attempts.')
				return redirect('dashboard')
			if profile.unlock_at and profile.unlock_at <= now:
				profile.attempt_count = 0
				profile.attempt_cycle_id = uuid.uuid4()
				profile.locked_at = None
				profile.unlock_at = None
			if profile.attempt_count >= 3:
				profile.save(update_fields=('attempt_count', 'attempt_cycle_id', 'locked_at', 'unlock_at', 'updated_at'))
				messages.error(request, 'All 3 interview attempts in this cycle have been used.')
				return redirect('dashboard')
			profile.attempt_count += 1
			profile.save(update_fields=('attempt_count', 'attempt_cycle_id', 'locked_at', 'unlock_at', 'updated_at'))
			interview = form.save(commit=False)
			interview.user = request.user
			interview.status = Interview.Status.IN_PROGRESS
			interview.attempt_number = profile.attempt_count
			interview.attempt_cycle_id = profile.attempt_cycle_id
			interview.started_at = now
			interview.ends_at = now + timedelta(minutes=config.duration_minutes)
			interview.time_limit_minutes = config.duration_minutes
			assessment_is_configured = bool(
				config.coding_enabled
				and interview.interview_type == Interview.InterviewType.TECHNICAL
				and config.assessment_mode != CodingAssessmentConfig.AssessmentMode.ASKED_ONLY
			)
			coding_question = get_coding_question_for_interview(interview) if assessment_is_configured else None
			if not coding_question:
				assessment_is_configured = False
			interview.assessment_mode = config.assessment_mode if assessment_is_configured else Interview.AssessmentMode.ASKED_ONLY
			interview.coding_enabled = assessment_is_configured
			interview.coding_question = coding_question
			interview.save()
			assign_questions_to_interview(interview)
		messages.success(request, 'Interview started successfully.')
		if interview.coding_enabled and not CODE_EXECUTION_AVAILABLE:
			messages.warning(request, 'Your coding assessment is available, but code execution is disabled until an isolated execution service is configured.')
		return redirect('interview_detail', interview_id=interview.pk)

	return render(request, 'interview/setup.html', {
		'form': form,
		'coding_configured': config.coding_enabled,
		'assessment_mode': config.assessment_mode,
		'code_execution_available': CODE_EXECUTION_AVAILABLE,
	})


@login_required
@require_GET
def interview_history(request):
	interviews = list(Interview.objects.filter(user=request.user).order_by('-created_at'))
	profile, _ = UserProfile.objects.get_or_create(
		user=request.user,
		defaults={'full_name': request.user.get_full_name() or request.user.get_username()},
	)
	evaluation_summaries = _get_score_summaries(interviews, request.user)
	for interview in interviews:
		interview.result_score = (
			evaluation_summaries.get(interview.pk)
			if interview.status == Interview.Status.COMPLETED else None
		)
		interview.coding_score = interview.coding_submissions.filter(
			coding_score__isnull=False,
		).aggregate(score=Avg('coding_score'))['score']
		interview.time_taken_seconds = (
			int((interview.completed_at - interview.started_at).total_seconds())
			if interview.completed_at and interview.started_at else None
		)
	return render(request, 'interview/history.html', {
		'interviews': interviews,
		'attempt_count': profile.attempt_count,
		'attempt_limit': 3,
	})


@login_required
@require_GET
def interview_result(request, interview_id):
	interview = get_object_or_404(Interview, pk=interview_id, user=request.user)
	if _auto_submit_if_expired(interview):
		messages.info(request, 'Time is up. Your interview has been automatically submitted.')
		if _logout_if_cycle_locked(request, interview):
			return redirect('login')
	if interview.status != Interview.Status.COMPLETED:
		return render(request, 'interview/result.html', {'interview': interview, 'is_complete': False})
	interview.time_taken_seconds = (
		int((interview.completed_at - interview.started_at).total_seconds())
		if interview.completed_at and interview.started_at else None
	)

	summary = get_interview_evaluation_summary(interview)
	answer_queryset = Answer.objects.filter(user=request.user).select_related('evaluation')
	assignments = (
		InterviewQuestion.objects.filter(interview=interview)
		.select_related('question')
		.prefetch_related(Prefetch('answers', queryset=answer_queryset, to_attr='owner_answers'))
		.order_by('question_order')
	)
	result_items = []
	evaluations = []
	for assignment in assignments:
		answer = assignment.owner_answers[0] if assignment.owner_answers else None
		evaluation = getattr(answer, 'evaluation', None) if answer else None
		result_items.append({'assignment': assignment, 'answer': answer, 'evaluation': evaluation})
		if evaluation:
			evaluations.append(evaluation)

	feedback = {
		'strengths': _combine_feedback(evaluations, 'strengths'),
		'weaknesses': _combine_feedback(evaluations, 'weaknesses'),
		'suggestions': _combine_feedback(evaluations, 'suggestions'),
	}
	summary['overall_percentage'] = (
		int((summary['overall_score'] * 10).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
		if summary['overall_score'] is not None else None
	)
	chart_data = [
		{'label': label, 'score': _chart_score(summary[field])}
		for field, label in (
			('relevance_score', 'Relevance'),
			('clarity_score', 'Clarity'),
			('completeness_score', 'Completeness'),
			('communication_score', 'Communication'),
		)
	]
	return render(
		request,
		'interview/result.html',
		{
			'interview': interview,
			'is_complete': True,
			'score_summary': summary,
			'result_items': result_items,
			'feedback': feedback,
			'category_chart_data': chart_data,
			'asked_question_percentage': (
				(summary['overall_score'] * Decimal('10')).quantize(Decimal('0.01'))
				if summary['overall_score'] is not None else None
			),
			'coding_score': interview.coding_submissions.filter(
				coding_score__isnull=False,
			).aggregate(score=Avg('coding_score'))['score'],
			'result_status': interview.result_status,
			'attempt_limit': 3,
		},
	)


def _get_score_summaries(interviews, user):
	if not interviews:
		return {}
	rows = (
		Evaluation.objects.filter(
			answer__user=user,
			answer__interview_question__interview__user=user,
			answer__interview_question__interview_id__in=[item.pk for item in interviews],
		)
		.values('answer__interview_question__interview_id')
		.annotate(**{field: Avg(field) for field in SCORE_FIELDS})
	)
	return {
		row['answer__interview_question__interview_id']: row['overall_score']
		for row in rows
	}


def _combine_feedback(evaluations, field):
	items = []
	seen = set()
	for evaluation in evaluations:
		for item in getattr(evaluation, field) or []:
			if isinstance(item, str) and item.strip() and item not in seen:
				seen.add(item)
				items.append(item)
	return items


def _chart_score(value):
	return float(value.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)) if value is not None else None


@login_required
@require_GET
def interview_detail(request, interview_id):
	interview = get_object_or_404(
		Interview,
		pk=interview_id,
		user=request.user,
	)
	if _auto_submit_if_expired(interview):
		messages.info(request, 'Time is up. Your interview has been automatically submitted.')
		if _logout_if_cycle_locked(request, interview):
			return redirect('login')
	if interview.status == Interview.Status.COMPLETED:
		return redirect('interview_result', interview_id=interview.pk)
	assigned_questions = list(
		InterviewQuestion.objects.filter(interview=interview)
		.select_related('question')
		.order_by('question_order')
	)
	total_questions = len(assigned_questions)
	evaluated_assignment_ids = set(
		Evaluation.objects.filter(
			answer__user=request.user,
			answer__interview_question__interview=interview,
		).values_list('answer__interview_question_id', flat=True)
	)
	completed_questions = Answer.objects.filter(
		user=request.user,
		interview_question__interview=interview,
	).count()
	first_incomplete = next(
		(assignment for assignment in assigned_questions if assignment.pk not in evaluated_assignment_ids),
		None,
	)
	try:
		question_number = int(request.GET.get('question', '1'))
	except (TypeError, ValueError):
		question_number = 1
	if total_questions:
		question_number = max(1, min(question_number, total_questions))
		if 'question' not in request.GET and first_incomplete:
			question_number = first_incomplete.question_order
		current_assignment = assigned_questions[question_number - 1]
	else:
		question_number = 0
		current_assignment = None
	if first_incomplete and question_number > first_incomplete.question_order:
		return redirect(
			f"{reverse('interview_detail', kwargs={'interview_id': interview.pk})}"
			f'?question={first_incomplete.question_order}'
		)
	asked_questions_complete = (
		interview.assessment_mode == Interview.AssessmentMode.ASSESSMENT_ONLY
		or all(assignment.pk in evaluated_assignment_ids for assignment in assigned_questions)
	)
	if interview.coding_enabled and asked_questions_complete:
		coding_question = interview.coding_question
		execution_capabilities = get_execution_capabilities()
		available_languages = [
			language for language in (coding_question.allowed_languages if coding_question else [])
			if execution_capabilities['available'] and language in execution_capabilities['languages']
		]
		return render(request, 'interview/coding_assessment.html', {
			'interview': interview,
			'coding_question': coding_question,
			'available_languages': available_languages,
			'visible_test_cases': [
				{'number': index, **case}
				for index, case in enumerate(coding_question.test_cases, start=1)
				if case.get('visible')
			] if coding_question else [],
			'remaining_seconds': max(int((interview.ends_at - timezone.now()).total_seconds()), 0)
			if interview.ends_at else None,
		})
	if current_assignment:
		used_fallback = generate_question_for_assignment(current_assignment.pk)
		if used_fallback:
			messages.info(
				request,
				'AI question generation is temporarily unavailable. We have selected a suitable interview question from our question bank.',
			)
		current_assignment = (
			InterviewQuestion.objects.filter(pk=current_assignment.pk)
			.select_related('question')
			.get()
		)
		answer = Answer.objects.filter(
			interview_question=current_assignment,
			user=request.user,
		).select_related('evaluation').first()
	else:
		answer = None
	evaluation = getattr(answer, 'evaluation', None) if answer else None
	answer_form = AnswerForm() if answer is None and current_assignment else None
	conversation_answers = {
		item.interview_question_id: item
		for item in Answer.objects.filter(
			user=request.user,
			interview_question__interview=interview,
			interview_question__question_order__lt=question_number,
		).select_related('evaluation')
	}
	conversation = [
		{'assignment': item, 'answer': conversation_answers.get(item.pk)}
		for item in assigned_questions[:max(question_number - 1, 0)]
	]

	return render(
		request,
		'interview/interview.html',
		{
			'interview': interview,
			'current_assignment': current_assignment,
			'question_number': question_number,
			'total_questions': total_questions,
			'answer': answer,
			'evaluation': evaluation,
			'answer_form': answer_form,
			'completed_questions': completed_questions,
			'progress_percent': round(completed_questions / total_questions * 100) if total_questions else 0,
			'remaining_questions': max(total_questions - completed_questions, 0),
			'conversation': conversation,
			'remaining_seconds': max(int((interview.ends_at - timezone.now()).total_seconds()), 0)
			if interview.ends_at else None,
		},
	)


@login_required
@require_POST
def run_coding_code(request, interview_id):
	return _handle_coding_execution(request, interview_id, final_submission=False)


@login_required
@require_POST
def submit_coding_code(request, interview_id):
	return _handle_coding_execution(request, interview_id, final_submission=True)


def _handle_coding_execution(request, interview_id, final_submission):
	interview = get_object_or_404(Interview, pk=interview_id, user=request.user)
	if _auto_submit_if_expired(interview):
		return JsonResponse({'available': False, 'error': 'Interview time has expired.'}, status=410)
	if interview.status != Interview.Status.IN_PROGRESS:
		return JsonResponse({'available': False, 'error': 'This interview is already complete.'}, status=409)
	if (
		not interview.coding_enabled
		or interview.assessment_mode == Interview.AssessmentMode.ASKED_ONLY
		or not interview.coding_question_id
	):
		return JsonResponse({'available': False, 'error': 'No coding assessment is assigned.'}, status=404)

	if interview.assessment_mode != Interview.AssessmentMode.ASSESSMENT_ONLY:
		assignment_count = InterviewQuestion.objects.filter(interview=interview).count()
		evaluation_count = Evaluation.objects.filter(
			answer__user=request.user,
			answer__interview_question__interview=interview,
		).count()
		if not assignment_count or evaluation_count != assignment_count:
			return JsonResponse({'available': False, 'error': 'Complete the asked questions first.'}, status=409)

	if len(request.body) > 4200000:
		return JsonResponse({'available': False, 'error': 'Request exceeds the allowed size.'}, status=413)
	try:
		payload = json.loads(request.body.decode('utf-8'))
	except (UnicodeDecodeError, json.JSONDecodeError):
		return JsonResponse({'available': False, 'error': 'Invalid request data.'}, status=400)
	source_code = payload.get('source_code') if isinstance(payload, dict) else None
	programming_language = payload.get('programming_language') if isinstance(payload, dict) else None
	if not isinstance(source_code, str) or not source_code.strip():
		return JsonResponse({'available': False, 'error': 'Enter code before running it.'}, status=400)
	if len(source_code.encode('utf-8')) > 100000:
		return JsonResponse({'available': False, 'error': 'Code exceeds the 100 KB limit.'}, status=413)
	coding_question = interview.coding_question
	if programming_language not in coding_question.allowed_languages:
		return JsonResponse({'available': False, 'error': 'Unsupported language.'}, status=400)
	if not CODE_EXECUTION_AVAILABLE:
		return JsonResponse({
			'available': False,
			'error': 'Execution Service Unavailable. Configure an isolated execution backend to run code.',
		}, status=503)
	if programming_language not in SUPPORTED_CODE_LANGUAGES:
		return JsonResponse({'available': False, 'error': 'Unsupported language.'}, status=400)
	if not isinstance(coding_question.test_cases, list) or len(coding_question.test_cases) < 4:
		return JsonResponse({'available': False, 'error': 'The assessment is not configured with four test cases.'}, status=409)

	result = execute_coding_test_cases(
		source_code=source_code,
		programming_language=programming_language,
		test_cases=coding_question.test_cases,
	)
	if not result.get('available'):
		return JsonResponse({
			'available': False,
			'error': 'Execution Service Unavailable. Configure an isolated execution backend to run code.',
		}, status=503)
	tests_total = result['tests_total']
	tests_passed = result['tests_passed']
	coding_score = (
		Decimal(tests_passed * 100) / Decimal(tests_total)
	).quantize(Decimal('0.01')) if tests_total else Decimal('0.00')
	visible_results = [
		{
			'case': item['case'],
			'passed': item['passed'],
			**({
				'input': item.get('input'),
				'expected_output': item.get('expected_output'),
				'actual_output': item.get('actual_output'),
			} if item.get('visible') else {}),
		}
		for item in result['results']
	]
	response_data = {
		'available': True,
		'output': next((item.get('actual_output', '') for item in visible_results if item.get('actual_output')), ''),
		'tests_total': tests_total,
		'tests_passed': tests_passed,
		'coding_score': str(coding_score),
		'results': visible_results,
		'compilation_error': result.get('compilation_error', ''),
		'runtime_error': result.get('runtime_error', ''),
		'execution_timeout': result.get('execution_timeout', ''),
	}
	if final_submission:
		CodingSubmission.objects.create(
			interview=interview,
			coding_question=coding_question,
			user=request.user,
			programming_language=programming_language,
			source_code=source_code,
			tests_total=tests_total,
			tests_passed=tests_passed,
			tests_failed=tests_total - tests_passed,
			coding_score=coding_score,
			execution_status=CodingSubmission.ExecutionStatus.COMPLETED,
		)
		_finalize_interview(interview)
		response_data['completed'] = True
		response_data['redirect_url'] = reverse('interview_result', kwargs={'interview_id': interview.pk})
	else:
		response_data['completed'] = False
	return JsonResponse(response_data)


@login_required
@require_POST
def submit_answer_placeholder(request, interview_id):
	interview = get_object_or_404(Interview, pk=interview_id, user=request.user)
	if _auto_submit_if_expired(interview):
		messages.info(request, 'Time is up. Your interview has been automatically submitted.')
		if _logout_if_cycle_locked(request, interview):
			return redirect('login')
		return redirect('interview_result', interview_id=interview.pk)
	try:
		question_number = int(request.POST.get('question_number', ''))
	except (TypeError, ValueError):
		messages.error(request, 'The requested interview question is invalid.')
		return redirect('interview_detail', interview_id=interview.pk)

	assignment = get_object_or_404(
		InterviewQuestion.objects.select_related('question', 'interview'),
		interview=interview,
		question_order=question_number,
	)
	result_url = f"{reverse('interview_detail', kwargs={'interview_id': interview.pk})}?question={question_number}"
	if interview.status == Interview.Status.COMPLETED:
		messages.info(request, 'This interview has already been completed.')
		return redirect('interview_result', interview_id=interview.pk)

	answer = Answer.objects.filter(interview_question=assignment, user=request.user).first()
	if answer and Evaluation.objects.filter(answer=answer).exists():
		return redirect(result_url)

	ordered_assignments = list(
		InterviewQuestion.objects.filter(interview=interview).order_by('question_order')
	)
	evaluated_assignment_ids = set(
		Evaluation.objects.filter(
			answer__user=request.user,
			answer__interview_question__interview=interview,
		).values_list('answer__interview_question_id', flat=True)
	)
	first_incomplete = next(
		(item for item in ordered_assignments if item.pk not in evaluated_assignment_ids),
		None,
	)
	if first_incomplete is None:
		return redirect(result_url)
	if first_incomplete.pk != assignment.pk:
		messages.error(request, 'Complete the current question before moving to another question.')
		return redirect(
			f"{reverse('interview_detail', kwargs={'interview_id': interview.pk})}"
			f'?question={first_incomplete.question_order}'
		)

	if answer is None:
		form = AnswerForm(request.POST)
		if not form.is_valid():
			return render_answer_error(request, interview, assignment, question_number, form)
		try:
			with transaction.atomic():
				answer, created = Answer.objects.get_or_create(
					interview_question=assignment,
					user=request.user,
					defaults={'answer_text': form.cleaned_data['answer']},
				)
		except Exception as error:
			logger.exception('Could not save interview answer (%s).', type(error).__name__)
			messages.error(request, 'Your answer could not be saved. Please try again.')
			return render_answer_error(request, interview, assignment, question_number, form)
		if not created:
			messages.info(request, 'Your saved answer was kept. Use retry evaluation to evaluate it.')
	else:
		if request.POST.get('action') != 'retry_evaluation':
			messages.info(request, 'Your saved answer cannot be edited. Retry its evaluation instead.')
			return redirect(result_url)

	try:
		validated = evaluate_interview_answer(
			job_role=interview.job_role,
			domain=interview.domain,
			interview_type=interview.interview_type,
			difficulty=interview.difficulty,
			question_category=assignment.question.category,
			question_text=assignment.question.question_text,
			answer_text=answer.answer_text,
		)
		if validated is None:
			messages.error(
				request,
				'Your answer was saved, but AI evaluation is temporarily unavailable. Please try evaluation again.',
			)
			return redirect(result_url)
		with transaction.atomic():
			Evaluation.objects.get_or_create(answer=answer, defaults=validated)
			_complete_interview_if_ready(interview)
	except Exception as error:
		logger.exception('Could not save interview evaluation (%s).', type(error).__name__)
		messages.error(
			request,
			'Your answer was saved, but AI evaluation could not be stored. Please try evaluation again.',
		)
		return redirect(result_url)

	interview.refresh_from_db(fields=['status'])
	if interview.status == Interview.Status.COMPLETED:
		if _logout_if_cycle_locked(request, interview):
			return redirect('login')
		messages.success(request, 'Interview completed successfully. Your results are ready.')
		return redirect('interview_result', interview_id=interview.pk)
	messages.success(request, 'Answer submitted and evaluated successfully.')
	ordered_assignments = list(
		InterviewQuestion.objects.filter(interview=interview).order_by('question_order')
	)
	evaluated_assignment_ids = set(
		Evaluation.objects.filter(
			answer__user=request.user,
			answer__interview_question__interview=interview,
		).values_list('answer__interview_question_id', flat=True)
	)
	next_assignment = next(
		(item for item in ordered_assignments if item.pk not in evaluated_assignment_ids),
		None,
	)
	if next_assignment:
		return redirect(
			f"{reverse('interview_detail', kwargs={'interview_id': interview.pk})}"
			f'?question={next_assignment.question_order}'
		)
	return redirect(result_url)


def render_answer_error(request, interview, assignment, question_number, form):
	total_questions = InterviewQuestion.objects.filter(interview=interview).count()
	completed_questions = Answer.objects.filter(
		user=request.user,
		interview_question__interview=interview,
	).count()
	previous_assignments = list(
		InterviewQuestion.objects.filter(
			interview=interview,
			question_order__lt=question_number,
		).select_related('question').order_by('question_order')
	)
	previous_answers = {
		item.interview_question_id: item
		for item in Answer.objects.filter(
			user=request.user,
			interview_question__in=previous_assignments,
		).select_related('evaluation')
	}
	return render(
		request,
		'interview/interview.html',
		{
			'interview': interview,
			'current_assignment': assignment,
			'question_number': question_number,
			'total_questions': total_questions,
			'answer': None,
			'evaluation': None,
			'answer_form': form,
			'completed_questions': completed_questions,
			'progress_percent': round(completed_questions / total_questions * 100) if total_questions else 0,
			'remaining_questions': max(total_questions - completed_questions, 0),
			'conversation': [
				{'assignment': item, 'answer': previous_answers.get(item.pk)}
				for item in previous_assignments
			],
			'remaining_seconds': max(int((interview.ends_at - timezone.now()).total_seconds()), 0)
			if interview.ends_at else None,
		},
	)


def _complete_interview_if_ready(interview):
	assignments = InterviewQuestion.objects.filter(interview=interview)
	total_questions = assignments.count()
	if interview.coding_enabled:
		if not interview.coding_submissions.filter(coding_score__isnull=False).exists():
			return False
	elif not total_questions:
		return False
	evaluations = Evaluation.objects.filter(
		answer__user=interview.user,
		answer__interview_question__in=assignments,
	)
	if evaluations.count() != total_questions:
		return False
	return _finalize_interview(interview)


def _auto_submit_if_expired(interview):
	if (
		interview.status != Interview.Status.IN_PROGRESS
		or not interview.ends_at
		or timezone.now() < interview.ends_at
	):
		return False
	answers = Answer.objects.filter(
		user=interview.user,
		interview_question__interview=interview,
	).select_related('interview_question__question').prefetch_related('evaluation')
	for answer in answers:
		if hasattr(answer, 'evaluation'):
			continue
		try:
			validated = evaluate_interview_answer(
				job_role=interview.job_role,
				domain=interview.domain,
				interview_type=interview.interview_type,
				difficulty=interview.difficulty,
				question_category=answer.interview_question.question.category,
				question_text=answer.interview_question.question.question_text,
				answer_text=answer.answer_text,
			)
			if validated:
				Evaluation.objects.get_or_create(answer=answer, defaults=validated)
		except Exception as error:
			logger.warning('Timed interview evaluation failed (%s).', type(error).__name__)
	return _finalize_interview(interview, allow_partial=True)


def _finalize_interview(interview, allow_partial=False):
	with transaction.atomic():
		locked_interview = Interview.objects.select_for_update().get(pk=interview.pk)
		if locked_interview.status == Interview.Status.COMPLETED:
			return False
		assignments = InterviewQuestion.objects.filter(interview=locked_interview)
		evaluations = Evaluation.objects.filter(
			answer__user=locked_interview.user,
			answer__interview_question__in=assignments,
		)
		question_count = assignments.count()
		requires_asked_evaluations = locked_interview.assessment_mode != Interview.AssessmentMode.ASSESSMENT_ONLY
		if not allow_partial and requires_asked_evaluations and (
			not question_count or evaluations.count() != question_count
		):
			return False
		averages = evaluations.aggregate(asked_score=Avg('overall_score'), total=Sum('overall_score'))
		asked_percentage = Decimal(str(averages['asked_score'] or 0)) * Decimal('10')
		if locked_interview.coding_enabled:
			coding_scores = locked_interview.coding_submissions.filter(
				coding_score__isnull=False,
			).aggregate(score=Avg('coding_score'))['score']
			coding_percentage = Decimal(str(coding_scores or 0))
			if locked_interview.assessment_mode == Interview.AssessmentMode.ASSESSMENT_ONLY:
				overall_percentage = coding_percentage
			else:
				overall_percentage = asked_percentage * Decimal('0.60') + coding_percentage * Decimal('0.40')
		else:
			overall_percentage = asked_percentage
		locked_interview.status = Interview.Status.COMPLETED
		locked_interview.completed_at = timezone.now()
		locked_interview.auto_submitted = allow_partial
		locked_interview.total_score = int(
			Decimal(str(averages['total'] or 0))
			.quantize(Decimal('1'), rounding=ROUND_HALF_UP)
		)
		locked_interview.overall_score = overall_percentage.quantize(Decimal('0.01'))
		locked_interview.result_status = (
			Interview.ResultStatus.PASSED
			if overall_percentage >= Decimal('85') else Interview.ResultStatus.FAILED
		)
		locked_interview.save(update_fields=(
			'status', 'completed_at', 'auto_submitted', 'total_score', 'overall_score', 'result_status'
		))
		profile, _ = UserProfile.objects.get_or_create(
			user=locked_interview.user,
			defaults={'full_name': locked_interview.user.get_full_name() or locked_interview.user.get_username()},
		)
		profile = UserProfile.objects.select_for_update().get(pk=profile.pk)
		if locked_interview.attempt_number >= 3 and profile.attempt_count >= 3:
			profile.locked_at = locked_interview.completed_at
			profile.unlock_at = locked_interview.completed_at + timedelta(hours=24)
			profile.save(update_fields=('locked_at', 'unlock_at', 'updated_at'))
	interview.refresh_from_db()
	return True


def _logout_if_cycle_locked(request, interview):
	profile = UserProfile.objects.filter(user=interview.user).first()
	if profile and profile.unlock_at and profile.unlock_at > timezone.now():
		logout(request)
		messages.error(
			request,
			'You have used all 3 interview attempts. Your account is temporarily locked for 24 hours. You can try again after the lock period ends.',
		)
		return True
	return False
