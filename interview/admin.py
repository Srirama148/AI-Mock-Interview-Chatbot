from django.contrib import admin

from interview.models import Answer, Evaluation, Interview, InterviewQuestion, Question


@admin.register(Interview)
class InterviewAdmin(admin.ModelAdmin):
	list_display = (
		'user',
		'job_role',
		'domain',
		'difficulty',
		'interview_type',
		'number_of_questions',
		'status',
		'total_score',
		'created_at',
		'completed_at',
	)
	list_filter = ('status', 'difficulty', 'interview_type', 'created_at')
	search_fields = ('user__username', 'job_role', 'domain')


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
	list_display = ('question_text', 'category', 'domain', 'difficulty', 'job_role', 'source', 'is_active', 'created_at')
	list_filter = ('category', 'domain', 'difficulty', 'job_role', 'source', 'is_active')
	search_fields = ('question_text',)


@admin.register(InterviewQuestion)
class InterviewQuestionAdmin(admin.ModelAdmin):
	list_display = ('interview', 'question', 'question_order', 'asked_at')
	list_filter = ('asked_at',)
	search_fields = ('interview__user__username', 'question__question_text')


@admin.register(Answer)
class AnswerAdmin(admin.ModelAdmin):
	list_display = ('id', 'user', 'interview_question', 'submitted_at', 'created_at')
	list_filter = ('submitted_at', 'created_at')
	search_fields = ('user__username', 'answer_text', 'interview_question__question__question_text')
	readonly_fields = ('user', 'interview_question', 'answer_text', 'submitted_at', 'created_at')


@admin.register(Evaluation)
class EvaluationAdmin(admin.ModelAdmin):
	list_display = ('id', 'answer', 'overall_score', 'created_at')
	list_filter = ('created_at',)
	search_fields = ('answer__user__username', 'answer__answer_text', 'improved_answer')
	readonly_fields = (
		'answer',
		'relevance_score',
		'clarity_score',
		'completeness_score',
		'communication_score',
		'overall_score',
		'strengths',
		'weaknesses',
		'suggestions',
		'improved_answer',
		'created_at',
	)
