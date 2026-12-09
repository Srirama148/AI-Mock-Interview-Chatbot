from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q
from django.db.models.functions import TruncDate
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.models import UserProfile
from adminpanel.forms import CodingAssessmentConfigForm, CodingQuestionForm, QuestionForm
from interview.models import (
	Answer,
	CodingAssessmentConfig,
	CodingQuestion,
	CodingSubmission,
	Evaluation,
	Interview,
	InterviewQuestion,
	Question,
)
from interview.services import CODE_EXECUTION_AVAILABLE

User = get_user_model()
PAGE_SIZE = 25


def staff_required(view):
	@wraps(view)
	@login_required
	def wrapped(request, *args, **kwargs):
		if not request.user.is_staff:
			return HttpResponseForbidden('Staff access is required.')
		return view(request, *args, **kwargs)
	return wrapped


@staff_required
@require_GET
def admin_dashboard(request):
	interviews = Interview.objects.aggregate(
		total=Count('pk'),
		completed=Count('pk', filter=Q(status=Interview.Status.COMPLETED)),
		in_progress=Count('pk', filter=Q(status=Interview.Status.IN_PROGRESS)),
	)
	context = {
		'total_users': User.objects.count(),
		'total_interviews': interviews['total'],
		'completed_interviews': interviews['completed'],
		'in_progress_interviews': interviews['in_progress'],
		'total_questions': Question.objects.count(),
		'active_questions': Question.objects.filter(is_active=True).count(),
		'total_answers': Answer.objects.count(),
		'total_evaluations': Evaluation.objects.count(),
		'average_score': Evaluation.objects.aggregate(score=Avg('overall_score'))['score'],
		'failed_interviews': Interview.objects.filter(result_status=Interview.ResultStatus.FAILED).count(),
		'locked_accounts': UserProfile.objects.filter(unlock_at__gt=timezone.now()).count(),
		'coding_submissions': CodingSubmission.objects.count(),
	}
	return render(request, 'adminpanel/dashboard.html', context)


@staff_required
@require_GET
def user_list(request):
	query = request.GET.get('q', '').strip()
	users = User.objects.annotate(
		interview_count=Count('interviews', distinct=True),
		completed_interview_count=Count(
			'interviews',
			filter=Q(interviews__status=Interview.Status.COMPLETED),
			distinct=True,
		),
	).order_by('-date_joined')
	if query:
		users = users.filter(
			Q(username__icontains=query)
			| Q(first_name__icontains=query)
			| Q(last_name__icontains=query)
			| Q(email__icontains=query)
		)
	page = Paginator(users, PAGE_SIZE).get_page(request.GET.get('page'))
	return render(request, 'adminpanel/users.html', {'page_obj': page, 'search_query': query})


@staff_required
@require_GET
def user_detail(request, user_id):
	user = get_object_or_404(
		User.objects.annotate(
			interview_count=Count('interviews', distinct=True),
			completed_interview_count=Count(
				'interviews',
				filter=Q(interviews__status=Interview.Status.COMPLETED),
				distinct=True,
			),
		),
		pk=user_id,
	)
	interviews = Interview.objects.filter(user=user).order_by('-created_at')[:10]
	return render(request, 'adminpanel/user_detail.html', {'managed_user': user, 'interviews': interviews})


@staff_required
@require_POST
def toggle_user_active(request, user_id):
	user = get_object_or_404(User, pk=user_id)
	if user.pk == request.user.pk or user.is_staff or user.is_superuser:
		messages.error(request, 'Your account and staff accounts cannot be changed here.')
	else:
		user.is_active = not user.is_active
		user.save(update_fields=['is_active'])
		messages.success(request, f'User {user.username} is now {"active" if user.is_active else "inactive"}.')
	return redirect('adminpanel:user_detail', user_id=user.pk)


@staff_required
@require_GET
def interview_list(request):
	interviews = Interview.objects.select_related('user', 'user__profile').annotate(
		asked_question_score=Avg('assigned_questions__answers__evaluation__overall_score'),
		coding_assessment_score=Avg('coding_submissions__coding_score'),
	).order_by('-created_at')
	query = request.GET.get('q', '').strip()
	status = request.GET.get('status', '')
	if query:
		interviews = interviews.filter(
			Q(user__username__icontains=query)
			| Q(job_role__icontains=query)
			| Q(domain__icontains=query)
		)
	if status in Interview.Status.values:
		interviews = interviews.filter(status=status)
	page = Paginator(interviews, PAGE_SIZE).get_page(request.GET.get('page'))
	return render(request, 'adminpanel/interviews.html', {
		'page_obj': page,
		'search_query': query,
		'status_filter': status,
		'status_choices': Interview.Status.choices,
	})


@staff_required
@require_GET
def interview_detail(request, interview_id):
	interview = get_object_or_404(
		Interview.objects.select_related('user').prefetch_related(
			'assigned_questions__question',
			'assigned_questions__answers__evaluation',
		),
		pk=interview_id,
	)
	return render(request, 'adminpanel/interview_detail.html', {'interview': interview})


@staff_required
@require_GET
def question_list(request):
	questions = Question.objects.all().order_by('id')
	query = request.GET.get('q', '').strip()
	filters = {
		'category': request.GET.get('category', ''),
		'domain': request.GET.get('domain', ''),
		'difficulty': request.GET.get('difficulty', ''),
		'job_role': request.GET.get('job_role', ''),
	}
	if query:
		questions = questions.filter(question_text__icontains=query)
	choice_fields = {
		'category': Question.Category,
		'domain': Question.Domain,
		'difficulty': Question.Difficulty,
		'job_role': Question.JobRole,
	}
	for field, choices in choice_fields.items():
		if filters[field] in choices.values:
			questions = questions.filter(**{field: filters[field]})
	active_filter = request.GET.get('active', '')
	if active_filter in ('active', 'inactive'):
		questions = questions.filter(is_active=(active_filter == 'active'))
	page = Paginator(questions, PAGE_SIZE).get_page(request.GET.get('page'))
	return render(request, 'adminpanel/questions.html', {
		'page_obj': page,
		'search_query': query,
		'filters': filters,
		'active_filter': active_filter,
		'category_choices': Question.Category.choices,
		'domain_choices': Question.Domain.choices,
		'difficulty_choices': Question.Difficulty.choices,
		'job_role_choices': Question.JobRole.choices,
		'question_stats': {
			'total': Question.objects.count(),
			'active': Question.objects.filter(is_active=True).count(),
			'inactive': Question.objects.filter(is_active=False).count(),
		},
		'question_category_data': _label_value_data(
			list(Question.objects.values('category').annotate(value=Count('pk')).order_by('category')),
			'category',
		),
		'question_difficulty_data': _label_value_data(
			list(Question.objects.values('difficulty').annotate(value=Count('pk')).order_by('difficulty')),
			'difficulty',
		),
		'question_domain_data': _label_value_data(
			list(Question.objects.values('domain').annotate(value=Count('pk')).order_by('domain')),
			'domain',
		),
	})


@staff_required
@require_http_methods(['GET', 'POST'])
def question_add(request):
	form = QuestionForm(request.POST or None)
	if form.is_valid():
		if request.method == 'POST':
			form.save()
			messages.success(request, 'Question added to the question bank.')
			return redirect('adminpanel:questions')
	return _question_form(request, form)


@staff_required
@require_http_methods(['GET', 'POST'])
def question_edit(request, question_id):
	question = get_object_or_404(Question, pk=question_id)
	form = QuestionForm(request.POST or None, instance=question)
	if form.is_valid():
		if request.method == 'POST':
			form.save()
			messages.success(request, 'Question updated.')
			return redirect('adminpanel:questions')
	return _question_form(request, form, question=question)


def _question_form(request, form, question=None):
	return render(request, 'adminpanel/question_form.html', {'form': form, 'question': question})


@staff_required
@require_POST
def toggle_question_active(request, question_id):
	question = get_object_or_404(Question, pk=question_id)
	question.is_active = not question.is_active
	question.save(update_fields=['is_active', 'updated_at'])
	messages.success(request, f'Question {"activated" if question.is_active else "deactivated"}.')
	return redirect('adminpanel:questions')


@staff_required
@require_http_methods(['GET', 'POST'])
def coding_question_list(request):
	config = CodingAssessmentConfig.load()
	config_form = CodingAssessmentConfigForm(request.POST or None, instance=config)
	if request.method == 'POST' and config_form.is_valid():
		config_form.save()
		messages.success(request, 'Coding assessment settings updated. Candidate execution remains disabled until a sandbox is available.')
		return redirect('adminpanel:coding_questions')
	questions = CodingQuestion.objects.all().order_by('title')
	return render(request, 'adminpanel/coding_questions.html', {
		'questions': questions,
		'config_form': config_form,
		'execution_available': CODE_EXECUTION_AVAILABLE,
	})


@staff_required
@require_http_methods(['GET', 'POST'])
def coding_question_add(request):
	form = CodingQuestionForm(request.POST or None)
	if request.method == 'POST' and form.is_valid():
		form.save()
		messages.success(request, 'Coding question added.')
		return redirect('adminpanel:coding_questions')
	return render(request, 'adminpanel/coding_question_form.html', {'form': form})


@staff_required
@require_http_methods(['GET', 'POST'])
def coding_question_edit(request, question_id):
	question = get_object_or_404(CodingQuestion, pk=question_id)
	form = CodingQuestionForm(request.POST or None, instance=question)
	if request.method == 'POST' and form.is_valid():
		form.save()
		messages.success(request, 'Coding question updated.')
		return redirect('adminpanel:coding_questions')
	return render(request, 'adminpanel/coding_question_form.html', {'form': form, 'question': question})


@staff_required
@require_POST
def toggle_coding_question_active(request, question_id):
	question = get_object_or_404(CodingQuestion, pk=question_id)
	question.is_active = not question.is_active
	question.save(update_fields=('is_active', 'updated_at'))
	messages.success(request, f'Coding question {"activated" if question.is_active else "deactivated"}.')
	return redirect('adminpanel:coding_questions')


@staff_required
@require_GET
def coding_submission_list(request):
	submissions = CodingSubmission.objects.select_related(
		'user', 'interview', 'coding_question',
	).order_by('-submitted_at')
	page = Paginator(submissions, PAGE_SIZE).get_page(request.GET.get('page'))
	return render(request, 'adminpanel/coding_submissions.html', {'page_obj': page})


@staff_required
@require_GET
def evaluation_list(request):
	evaluations = Evaluation.objects.select_related(
		'answer__user',
		'answer__interview_question__interview',
		'answer__interview_question__question',
	).order_by('-created_at')
	query = request.GET.get('q', '').strip()
	if query:
		evaluations = evaluations.filter(
			Q(answer__user__username__icontains=query)
			| Q(answer__interview_question__question__question_text__icontains=query)
			| Q(answer__interview_question__interview__job_role__icontains=query)
		)
	page = Paginator(evaluations, PAGE_SIZE).get_page(request.GET.get('page'))
	return render(request, 'adminpanel/evaluations.html', {'page_obj': page, 'search_query': query})


@staff_required
@require_GET
def evaluation_detail(request, evaluation_id):
	evaluation = get_object_or_404(
		Evaluation.objects.select_related(
			'answer__user',
			'answer__interview_question__interview',
			'answer__interview_question__question',
		),
		pk=evaluation_id,
	)
	return render(request, 'adminpanel/evaluation_detail.html', {'evaluation': evaluation})


@staff_required
@require_GET
def analytics(request):
	interview_counts = Interview.objects.aggregate(
		total=Count('pk'),
		completed=Count('pk', filter=Q(status=Interview.Status.COMPLETED)),
		in_progress=Count('pk', filter=Q(status=Interview.Status.IN_PROGRESS)),
	)
	score_averages = Evaluation.objects.aggregate(
		overall=Avg('overall_score'),
		relevance=Avg('relevance_score'),
		clarity=Avg('clarity_score'),
		completeness=Avg('completeness_score'),
		communication=Avg('communication_score'),
	)
	status_counts = dict(Interview.objects.values_list('status').annotate(count=Count('pk')))
	status_data = [
		{'label': label, 'value': status_counts.get(value, 0)}
		for value, label in Interview.Status.choices
	]
	role_data = list(
		Interview.objects.values('job_role').annotate(value=Count('pk')).order_by('job_role')
	)
	difficulty_data = list(
		Interview.objects.values('difficulty').annotate(value=Count('pk')).order_by('difficulty')
	)
	activity_rows = list(
		Interview.objects.annotate(day=TruncDate('created_at'))
		.values('day').annotate(value=Count('pk')).order_by('-day')[:30]
	)
	activity_data = [
		{'label': row['day'].isoformat(), 'value': row['value']}
		for row in reversed(activity_rows)
	]
	question_category_data = list(
		Question.objects.values('category').annotate(value=Count('pk')).order_by('category')
	)
	question_difficulty_data = list(
		Question.objects.values('difficulty').annotate(value=Count('pk')).order_by('difficulty')
	)
	question_domain_data = list(
		Question.objects.values('domain').annotate(value=Count('pk')).order_by('domain')
	)
	category_score_data = [
		{'label': label, 'value': float(score) if score is not None else None}
		for label, score in (
			('Relevance', score_averages['relevance']),
			('Clarity', score_averages['clarity']),
			('Completeness', score_averages['completeness']),
			('Communication', score_averages['communication']),
		)
	]
	return render(request, 'adminpanel/analytics.html', {
		'interview_counts': interview_counts,
		'score_averages': score_averages,
		'status_data': status_data,
		'role_data': _label_value_data(role_data, 'job_role'),
		'difficulty_data': _label_value_data(difficulty_data, 'difficulty'),
		'activity_data': activity_data,
		'category_score_data': category_score_data,
		'question_category_data': _label_value_data(question_category_data, 'category'),
		'question_difficulty_data': _label_value_data(question_difficulty_data, 'difficulty'),
		'question_domain_data': _label_value_data(question_domain_data, 'domain'),
	})


def _label_value_data(rows, label_field):
	return [{'label': row[label_field], 'value': row['value']} for row in rows]
