from django.urls import path

from accounts import views

urlpatterns = [
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('profile/', views.profile_view, name='profile'),
    path(
        'forgot-password/',
        views.AccountPasswordResetView.as_view(),
        name='forgot_password',
    ),
    path(
        'forgot-password/done/',
        views.AccountPasswordResetDoneView.as_view(),
        name='password_reset_done',
    ),
    path(
        'reset/<uidb64>/<token>/',
        views.AccountPasswordResetConfirmView.as_view(),
        name='password_reset_confirm',
    ),
    path(
        'reset/done/',
        views.AccountPasswordResetCompleteView.as_view(),
        name='password_reset_complete',
    ),
    path(
        'password-change/',
        views.AccountPasswordChangeView.as_view(),
        name='password_change',
    ),
    path(
        'password-change/done/',
        views.AccountPasswordChangeDoneView.as_view(),
        name='password_change_done',
    ),
]