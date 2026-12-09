from django.urls import path

from adminpanel import views

app_name = 'adminpanel'

urlpatterns = [
	path('dashboard/', views.admin_dashboard, name='dashboard'),
	path('users/', views.user_list, name='users'),
	path('users/<int:user_id>/', views.user_detail, name='user_detail'),
	path('users/<int:user_id>/toggle-active/', views.toggle_user_active, name='toggle_user_active'),
	path('interviews/', views.interview_list, name='interviews'),
	path('interviews/<int:interview_id>/', views.interview_detail, name='interview_detail'),
	path('questions/', views.question_list, name='questions'),
	path('questions/add/', views.question_add, name='question_add'),
	path('questions/<int:question_id>/edit/', views.question_edit, name='question_edit'),
	path('questions/<int:question_id>/toggle/', views.toggle_question_active, name='toggle_question_active'),
	path('coding-questions/', views.coding_question_list, name='coding_questions'),
	path('coding-questions/add/', views.coding_question_add, name='coding_question_add'),
	path('coding-questions/<int:question_id>/edit/', views.coding_question_edit, name='coding_question_edit'),
	path('coding-questions/<int:question_id>/toggle/', views.toggle_coding_question_active, name='toggle_coding_question_active'),
	path('coding-submissions/', views.coding_submission_list, name='coding_submissions'),
	path('evaluations/', views.evaluation_list, name='evaluations'),
	path('evaluations/<int:evaluation_id>/', views.evaluation_detail, name='evaluation_detail'),
	path('analytics/', views.analytics, name='analytics'),
]