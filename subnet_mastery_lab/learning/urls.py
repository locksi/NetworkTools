from django.urls import path

from . import views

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
    path("challenge/", views.upcoming, {"feature": "challenge"}, name="challenge"),
    path("mastery/", views.upcoming, {"feature": "mastery"}, name="mastery"),
]
