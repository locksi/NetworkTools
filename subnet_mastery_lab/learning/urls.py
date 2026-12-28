from django.urls import path

from . import views, views_learning, views_study

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("start/", views.start_learning, name="start"),
    path("diagnostic/", views.diagnostic, name="diagnostic"),
    path("diagnostic/<int:pk>/result/", views.diagnostic_result, name="diagnostic_result"),
    path("practice/", views.practice, name="practice"),
    path("practice/<int:pk>/", views.practice_question, name="practice_question"),
    path("practice/<int:pk>/similar/", views.practice_similar, name="practice_similar"),
    path("recall/", views.recall, name="recall"),
    path("recall/<int:pk>/", views.recall_session, name="recall_session"),
    path("explorer/", views.explorer, name="explorer"),
    path("api/subnet/", views.subnet_api, name="subnet_api"),
    path("mistakes/", views.mistakes, name="mistakes"),
    path("mistakes/<int:pk>/retry/", views.mistake_retry, name="mistake_retry"),
    path("learn/", views_learning.curriculum, name="curriculum"),
    path("learn/continue/", views_learning.continue_learning, name="continue"),
    path("learn/<slug:slug>/", views_learning.lesson, name="lesson"),
    path("puzzles/", views_learning.puzzles, name="puzzles"),
    path("binary/", views_learning.binary_training, name="binary"),
    path("challenge/", views_learning.challenge_list, name="challenge"),
    path("challenge/<int:pk>/", views_learning.challenge_play, name="challenge_play"),
    path("study/", views_study.smart_study, name="study"),
    path("study/<int:pk>/", views_study.play, name="study_play"),
    path("review/", views_study.review, name="review"),
    path("mastery/", views.upcoming, {"feature": "mastery"}, name="mastery"),
]
