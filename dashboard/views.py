from django.contrib.auth.decorators import login_required
from django.db.models import Avg
from django.shortcuts import render
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP
import uuid

from accounts.models import UserProfile
from interview.models import Evaluation, Interview
from interview.services import get_interview_score_map


@login_required
def dashboard_view(request):
	profile, _ = UserProfile.objects.get_or_create(
		user=request.user,
		defaults={'full_name': request.user.get_full_name() or request.user.get_username()},
	)
	if profile.unlock_at and profile.unlock_at <= timezone.now():
		profile.attempt_count = 0
		profile.attempt_cycle_id = uuid.uuid4()
		profile.locked_at = None
		profile.unlock_at = None
		profile.save(update_fields=('attempt_count', 'attempt_cycle_id', 'locked_at', 'unlock_at', 'updated_at'))
	owned_interviews = Interview.objects.filter(user=request.user)
	interviews = list(owned_interviews.order_by('-created_at')[:10])
	for interview in interviews:
		interview.result_score = None

	completed_interviews = list(owned_interviews.filter(status=Interview.Status.COMPLETED))
	score_map = get_interview_score_map([item.pk for item in completed_interviews], request.user)
	for interview in completed_interviews:
		row = score_map.get(interview.pk)
		interview.result_score = row['overall_score'] if row else None
		interview.evaluated_count = row['evaluated_count'] if row else 0

	completed_with_scores = sorted(
		(item for item in completed_interviews if item.result_score is not None),
		key=lambda item: item.completed_at or item.created_at,
		reverse=True,
	)
	for interview in interviews:
		if interview.status == Interview.Status.COMPLETED:
			row = score_map.get(interview.pk)
			interview.result_score = row['overall_score'] if row else None

	score_values = [item.result_score for item in completed_with_scores]
	category_averages = Evaluation.objects.filter(
		answer__user=request.user,
		answer__interview_question__interview__user=request.user,
	).aggregate(
		relevance_score=Avg('relevance_score'),
		clarity_score=Avg('clarity_score'),
		completeness_score=Avg('completeness_score'),
		communication_score=Avg('communication_score'),
	)
	category_chart_data = [
		{'label': label, 'score': _chart_score(category_averages[field])}
		for field, label in (
			('relevance_score', 'Relevance'),
			('clarity_score', 'Clarity'),
			('completeness_score', 'Completeness'),
			('communication_score', 'Communication'),
		)
	]
	has_category_scores = any(value is not None for value in category_averages.values())
	performance = sorted(
		completed_with_scores[:10],
		key=lambda item: item.completed_at or item.created_at,
	)
	performance_chart_data = [
		{
			'label': (item.completed_at or item.created_at).strftime('%b %d, %Y'),
			'score': _chart_score(item.result_score),
		}
		for item in performance
	]
	average_score = sum(score_values, start=score_values[0] * 0) / len(score_values) if score_values else None
	return render(
		request,
		'dashboard/index.html',
		{
			'interviews': interviews,
			'attempt_count': profile.attempt_count,
			'attempt_limit': 3,
			'account_locked': bool(profile.unlock_at and profile.unlock_at > timezone.now()),
			'unlock_at': profile.unlock_at,
			'total_interviews': owned_interviews.count(),
			'completed_interviews_count': owned_interviews.filter(status=Interview.Status.COMPLETED).count(),
			'in_progress_interviews_count': owned_interviews.filter(status=Interview.Status.IN_PROGRESS).count(),
			'average_score': _chart_score(average_score),
			'best_score': _chart_score(max(score_values)) if score_values else None,
			'latest_score': _chart_score(completed_with_scores[0].result_score) if completed_with_scores else None,
			'category_averages': category_averages,
			'has_category_scores': has_category_scores,
			'category_chart_data': category_chart_data,
			'performance_chart_data': performance_chart_data,
		},
	)


def _chart_score(value):
	return float(value.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)) if value is not None else None
