from django.urls import path

from interview import views

urlpatterns = [
	path('setup/', views.setup_interview, name='interview_setup'),
	path('history/', views.interview_history, name='interview_history'),
	path('<int:interview_id>/result/', views.interview_result, name='interview_result'),
	path('<int:interview_id>/answer/', views.submit_answer_placeholder, name='submit_answer_placeholder'),
	path('<int:interview_id>/code/run/', views.run_coding_code, name='coding_run'),
	path('<int:interview_id>/code/submit/', views.submit_coding_code, name='coding_submit'),
	path('<int:interview_id>/', views.interview_detail, name='interview_detail'),
]